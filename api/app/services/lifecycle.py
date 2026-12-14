"""Daily pack lifecycle: auto-renewals and expiry reminders.

`run(db)` is idempotent, so it is safe to call as often as you like: the API runs it in the
background every JOBS_INTERVAL_MINUTES (and once at start-up, which matters on hosts that put
idle apps to sleep), and admins can trigger it from the console.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import observability
from app.core.config import get_settings
from app.models import Bill, Customer, Payment, Plan
from app.services import family
from app.services.billing import describe_benefits, latest_bill
from app.services.notifications import notify

RENEW_DAYS_AHEAD = 1  # renew when the pack has this many days (or fewer) left


@dataclass
class JobResult:
    renewed: int = 0
    renewal_failed: int = 0
    reminders: int = 0


def _renew(db: Session, customer: Customer, last: Bill, today: date) -> bool:
    plan = db.get(Plan, last.plan_id) if last.plan_id else None
    if plan is None or not plan.is_active or plan.category != customer.connection_type:
        customer.auto_renew = False
        db.commit()
        observability.renewals.add(1, {"outcome": "plan_unavailable"})
        notify(
            db,
            customer=customer,
            sms=True,
            subject="Auto-renew is off: your plan is no longer available",
            body=(
                f"Hi {customer.name}, we couldn't auto-renew {last.plan_name} on "
                f"{customer.mobile_no} because the plan was retired. Pick a new plan to "
                f"stay connected after {last.end_date:%d %b %Y}."
            ),
        )
        return False

    start = max(last.end_date + timedelta(days=1), today)
    payment = Payment(
        reference="PAY" + secrets.token_hex(6).upper(),
        customer_id=customer.id,
        amount=plan.price,
        card_brand=customer.autopay_card_brand or "Card",
        card_last4=customer.autopay_card_last4 or "0000",
        cardholder_name=customer.name,
    )
    bill = Bill(
        invoice_no="INV" + today.strftime("%y%m") + secrets.token_hex(4).upper(),
        customer_id=customer.id,
        plan_id=plan.id,
        payment=payment,
        category=plan.category,
        plan_name=plan.name,
        benefits=describe_benefits(plan),
        amount=plan.price,
        start_date=start,
        end_date=start + timedelta(days=plan.validity_days),
        auto_renewed=True,
    )
    db.add_all([payment, bill])
    db.commit()
    observability.renewals.add(1, {"outcome": "renewed"})
    observability.recharge_revenue.add(
        plan.price, {"category": plan.category.value, "source": "auto_renew"}
    )
    notify(
        db,
        customer=customer,
        sms=True,
        subject=f"Auto-renewed: {plan.name} on {customer.mobile_no}",
        body=(
            f"Hi {customer.name}, we renewed {plan.name} (₹{plan.price}) on "
            f"{customer.mobile_no} using your {payment.card_brand} card ending "
            f"{payment.card_last4}. It runs {bill.start_date:%d %b} to "
            f"{bill.end_date:%d %b %Y}. Invoice {bill.invoice_no}."
        ),
    )
    return True


def _remind(db: Session, customer: Customer, last: Bill, today: date) -> bool:
    days_left = (last.end_date - today).days
    stages = [d for d in get_settings().reminder_days if d >= days_left >= 0]
    if not stages:
        return False
    stage = min(stages)
    if last.reminded_days_left is not None and last.reminded_days_left <= stage:
        return False
    last.reminded_days_left = stage
    db.commit()
    when = "today" if days_left == 0 else ("tomorrow" if days_left == 1 else f"in {days_left} days")
    notify(
        db,
        customer=customer,
        sms=True,
        subject=f"Your AirFone pack expires {when}",
        body=(
            f"Hi {customer.name}, {last.plan_name} on {customer.mobile_no} expires {when} "
            f"({last.end_date:%d %b %Y}). Recharge to stay connected, or turn on auto-renew "
            "with your next recharge."
        ),
    )
    return True


def run(db: Session, today: date | None = None) -> JobResult:
    today = today or date.today()
    result = JobResult()
    # A family member's pack is the owner's, so their own renewals and reminders pause.
    sharing = family.sharing_members(db)
    for customer in db.scalars(select(Customer).where(Customer.is_active.is_(True))).all():
        if customer.id in sharing:
            continue
        last = latest_bill(db, customer)
        if last is None:
            continue
        days_left = (last.end_date - today).days
        if customer.auto_renew and days_left <= RENEW_DAYS_AHEAD:
            if _renew(db, customer, last, today):
                result.renewed += 1
                continue
            result.renewal_failed += 1
        if not customer.auto_renew and _remind(db, customer, last, today):
            result.reminders += 1
    return result
