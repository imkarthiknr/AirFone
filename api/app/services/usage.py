"""Usage meters for the current pack, with alerts at 80% and 100% of each allowance."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Bill, Customer, UsageAlert, UsageEvent, UsageKind
from app.services.allowances import Allowance, from_benefits
from app.services.notifications import notify

THRESHOLDS = (80, 100)
UNIT = {UsageKind.DATA: "MB", UsageKind.CALLS: "min", UsageKind.SMS: "SMS"}
LABEL = {UsageKind.DATA: "Data", UsageKind.CALLS: "Calls", UsageKind.SMS: "SMS"}
# Largest single simulated burst a visitor can add from the dashboard.
MAX_SIMULATED = {UsageKind.DATA: 5 * 1024, UsageKind.CALLS: 300, UsageKind.SMS: 100}


class NotIncludedError(Exception):
    pass


@dataclass
class Meter:
    kind: UsageKind
    label: str
    unit: str
    period: str  # "today" or "pack"
    used: int
    limit: int | None  # None = unlimited
    percent: int | None
    pack_used: int


def _used(db: Session, bill: Bill, kind: UsageKind, on: date | None = None) -> int:
    stmt = select(func.coalesce(func.sum(UsageEvent.amount), 0)).where(
        UsageEvent.bill_id == bill.id, UsageEvent.kind == kind
    )
    if on is not None:
        stmt = stmt.where(UsageEvent.used_on == on)
    return int(db.scalar(stmt) or 0)


def _meter(db: Session, bill: Bill, kind: UsageKind, allowance: Allowance, today: date) -> Meter:
    pack_used = _used(db, bill, kind)
    used = _used(db, bill, kind, today) if allowance.per_day else pack_used
    percent = None
    if allowance.limit:
        percent = min(100, round(used * 100 / allowance.limit))
    return Meter(
        kind=kind,
        label=LABEL[kind],
        unit=UNIT[kind],
        period="today" if allowance.per_day else "pack",
        used=used,
        limit=allowance.limit,
        percent=percent,
        pack_used=pack_used,
    )


def meters(db: Session, bill: Bill, today: date | None = None) -> list[Meter]:
    today = today or date.today()
    return [
        _meter(db, bill, kind, allowance, today)
        for kind, allowance in from_benefits(bill.benefits).items()
        if allowance.included
    ]


def _alert_text(customer: Customer, bill: Bill, meter: Meter, threshold: int) -> tuple[str, str]:
    scope = "today's" if meter.period == "today" else "your pack's"
    what = f"{meter.label.lower()}" if meter.kind != UsageKind.SMS else "SMS"
    if threshold >= 100:
        subject = f"You've used all of {scope} {what}"
        tail = (
            "Data continues at 64 Kbps until midnight."
            if meter.kind == UsageKind.DATA and meter.period == "today"
            else "Recharge to top up."
        )
    else:
        subject = f"You've used {threshold}% of {scope} {what}"
        tail = "Recharge any time to top up."
    body = (
        f"Hi {customer.name}, you've used {meter.used} of {meter.limit} {meter.unit} "
        f"({meter.percent}%) on {customer.mobile_no} ({bill.plan_name}). {tail}"
    )
    return subject, body


def record(
    db: Session,
    customer: Customer,
    bill: Bill,
    kind: UsageKind,
    amount: int,
    today: date | None = None,
) -> list[str]:
    """Add usage to the pack and send any 80%/100% alerts it crosses. Returns their subjects."""
    today = today or date.today()
    allowance = from_benefits(bill.benefits)[kind]
    if not allowance.included:
        raise NotIncludedError
    db.add(UsageEvent(bill_id=bill.id, kind=kind, amount=amount, used_on=today))
    db.commit()
    if allowance.unlimited:
        return []
    meter = _meter(db, bill, kind, allowance, today)
    period = today.isoformat() if allowance.per_day else "pack"
    sent = []
    for threshold in THRESHOLDS:
        if meter.used * 100 < threshold * (meter.limit or 0):
            continue
        db.add(UsageAlert(bill_id=bill.id, kind=kind, period=period, threshold=threshold))
        try:
            db.commit()
        except IntegrityError:  # already alerted for this threshold
            db.rollback()
            continue
        subject, body = _alert_text(customer, bill, meter, threshold)
        notify(db, customer=customer, sms=True, subject=subject, body=body)
        sent.append(subject)
    return sent


def daily_averages(
    db: Session, customer: Customer, days: int = 30, today: date | None = None
) -> tuple[dict[UsageKind, float], int]:
    """Average use per day over the last `days` days, and how many days of history that is."""
    today = today or date.today()
    since = today - timedelta(days=days - 1)
    rows = db.execute(
        select(UsageEvent.kind, func.sum(UsageEvent.amount), func.min(UsageEvent.used_on))
        .join(Bill, Bill.id == UsageEvent.bill_id)
        .where(Bill.customer_id == customer.id, UsageEvent.used_on >= since)
        .group_by(UsageEvent.kind)
    ).all()
    if not rows:
        return {}, 0
    first = min(r[2] for r in rows)
    covered = (today - first).days + 1
    # MySQL returns SUM() as Decimal; keep the averages plain floats.
    return {kind: float(total) / covered for kind, total, _ in rows}, covered
