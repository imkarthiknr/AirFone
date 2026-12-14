"""Outbox for e-mail and SMS.

Every message is stored in the `notifications` table, so it can be inspected in the admin
console. When SMTP is configured, e-mails are also delivered for real; SMS messages are only
recorded (plug a provider into `_deliver_sms` to send them). Credentials come from settings,
never from code.

Delivery is at-least-once: an e-mail that fails stays in the outbox and `retry_failed` (run
by the scheduled jobs) tries it again after 2, 4, 8, ... minutes, up to
NOTIFICATION_MAX_ATTEMPTS attempts in all.
"""

import logging
import smtplib
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import observability
from app.core.config import get_settings
from app.models import Customer, Notification

log = logging.getLogger("airfone.notifications")


def _deliver_email(to: str, subject: str, body: str) -> bool:
    settings = get_settings()
    if not settings.smtp_host:
        return False
    msg = EmailMessage()
    msg["From"] = settings.smtp_from
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
            smtp.starttls()
            if settings.smtp_username:
                smtp.login(settings.smtp_username, settings.smtp_password)
            smtp.send_message(msg)
        return True
    except (OSError, smtplib.SMTPException):
        log.exception("E-mail delivery to %s failed", to)
        return False


def _deliver_sms(to: str, body: str) -> bool:
    return False  # No SMS provider configured; message stays in the outbox.


def notify(
    db: Session,
    *,
    subject: str,
    body: str,
    customer: Customer | None = None,
    email: str | None = None,
    sms: bool = False,
) -> None:
    """Record (and, if configured, send) an e-mail and optionally an SMS. Commits."""
    to_email = email or (customer.email if customer else None)
    if to_email:
        attempted = bool(get_settings().smtp_host)
        delivered = _deliver_email(to_email, subject, body)
        if attempted:
            _count_email(delivered, retry=False)
        db.add(
            Notification(
                customer_id=customer.id if customer else None,
                channel="email",
                recipient=to_email,
                subject=subject,
                body=body,
                delivered=delivered,
                attempts=1 if attempted else 0,
                last_attempt_at=_now() if attempted else None,
            )
        )
        log.info("email → %s | %s", to_email, subject)
    if sms and customer:
        delivered = _deliver_sms(customer.mobile_no, body)
        db.add(
            Notification(
                customer_id=customer.id,
                channel="sms",
                recipient=customer.mobile_no,
                subject=subject,
                body=body,
                delivered=delivered,
            )
        )
        log.info("sms → %s | %s", customer.mobile_no, subject)
    db.commit()


def _count_email(delivered: bool, *, retry: bool) -> None:
    observability.emails.add(1, {"outcome": "sent" if delivered else "failed", "retry": retry})


def _now() -> datetime:
    return datetime.now(UTC)


def _as_utc(moment: datetime) -> datetime:
    # SQLite hands back naive datetimes; treat them as the UTC they were written in.
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def retry_due(attempts: int, last_attempt_at: datetime | None, now: datetime) -> bool:
    """Exponential backoff: the n-th retry waits 2**n minutes after the previous attempt."""
    if last_attempt_at is None:
        return True
    return now - _as_utc(last_attempt_at) >= timedelta(minutes=2**attempts)


def retry_failed(db: Session, now: datetime | None = None) -> int:
    """Try again to deliver e-mails that failed. Returns how many went out this time.

    Does nothing without an e-mail provider: then nothing was attempted in the first place.
    """
    settings = get_settings()
    if not settings.smtp_host:
        return 0
    now = now or _now()
    pending = db.scalars(
        select(Notification)
        .where(
            Notification.channel == "email",
            Notification.delivered.is_(False),
            Notification.attempts < settings.notification_max_attempts,
        )
        .order_by(Notification.id)
        .limit(100)
    ).all()
    sent = 0
    for n in pending:
        if not retry_due(n.attempts, n.last_attempt_at, now):
            continue
        n.delivered = _deliver_email(n.recipient, n.subject, n.body)
        n.attempts += 1
        n.last_attempt_at = now
        _count_email(n.delivered, retry=True)
        sent += n.delivered
        db.commit()
    return sent
