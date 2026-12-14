"""Usage meters for the current pack, with alerts at 80% and 100% of each allowance."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Bill, Customer, UsageAlert, UsageEvent, UsageKind
from app.services import addons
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
    period: str  # "today", "pack" or "addon" (data bought as add-ons)
    used: int
    limit: int | None  # None = unlimited
    percent: int | None
    pack_used: int


def _used(
    db: Session, bill: Bill, kind: UsageKind, on: date | None = None, part: str = "all"
) -> int:
    """Usage on a pack. part: "all", "base" (the pack's own allowance) or "addon"."""
    column = {
        "all": UsageEvent.amount,
        "base": UsageEvent.amount - UsageEvent.addon_amount,
        "addon": UsageEvent.addon_amount,
    }[part]
    stmt = select(func.coalesce(func.sum(column), 0)).where(
        UsageEvent.bill_id == bill.id, UsageEvent.kind == kind
    )
    if on is not None:
        stmt = stmt.where(UsageEvent.used_on == on)
    return int(db.scalar(stmt) or 0)


def _percent(used: int, limit: int | None) -> int | None:
    return min(100, round(used * 100 / limit)) if limit else None


def _meter(db: Session, bill: Bill, kind: UsageKind, allowance: Allowance, today: date) -> Meter:
    pack_used = _used(db, bill, kind)
    on = today if allowance.per_day else None
    used = _used(db, bill, kind, on, "base")
    return Meter(
        kind=kind,
        label=LABEL[kind],
        unit=UNIT[kind],
        period="today" if allowance.per_day else "pack",
        used=used,
        limit=allowance.limit,
        percent=_percent(used, allowance.limit),
        pack_used=pack_used,
    )


def _addon_meter(db: Session, bill: Bill) -> Meter | None:
    total = addons.addon_total(db, bill)
    if not total:
        return None
    used = _used(db, bill, UsageKind.DATA, part="addon")
    return Meter(
        kind=UsageKind.DATA,
        label="Add-on data",
        unit="MB",
        period="addon",
        used=used,
        limit=total,
        percent=_percent(used, total),
        pack_used=used,
    )


def meters(db: Session, bill: Bill, today: date | None = None) -> list[Meter]:
    today = today or date.today()
    result = [
        _meter(db, bill, kind, allowance, today)
        for kind, allowance in from_benefits(bill.benefits).items()
        if allowance.included
    ]
    extra = _addon_meter(db, bill)
    return [*result, extra] if extra else result


def _alert_text(
    owner: Customer, bill: Bill, meter: Meter, threshold: int, addon_left: int = 0
) -> tuple[str, str]:
    if meter.period == "addon":
        scope, what = "your", "add-on data"
    else:
        scope = "today's" if meter.period == "today" else "your pack's"
        what = f"{meter.label.lower()}" if meter.kind != UsageKind.SMS else "SMS"
    if threshold >= 100:
        subject = f"You've used all of {scope} {what}"
        if meter.kind == UsageKind.DATA and meter.period != "addon" and addon_left:
            tail = f"Your add-on data ({addon_left} MB left) is in use now."
        elif meter.kind == UsageKind.DATA and meter.period == "today":
            tail = "Data continues at 64 Kbps until midnight, or add a data add-on."
        elif meter.kind == UsageKind.DATA:
            tail = "Add a data add-on or recharge to top up."
        else:
            tail = "Recharge to top up."
    else:
        subject = f"You've used {threshold}% of {scope} {what}"
        tail = "Recharge any time to top up."
    body = (
        f"Hi {owner.name}, you've used {meter.used} of {meter.limit} {meter.unit} "
        f"({meter.percent}%) on {owner.mobile_no} ({bill.plan_name}). {tail}"
    )
    return subject, body


def _split_data(db: Session, bill: Bill, allowance: Allowance, amount: int, today: date) -> int:
    """How much of a data burst comes from add-on data: what the pack's own data can't cover."""
    if allowance.unlimited:
        return 0
    on = today if allowance.per_day else None
    base_left = max(0, (allowance.limit or 0) - _used(db, bill, UsageKind.DATA, on, "base"))
    over = amount - min(amount, base_left)
    if not over:
        return 0
    addon_left = addons.addon_total(db, bill) - _used(db, bill, UsageKind.DATA, part="addon")
    return min(over, max(0, addon_left))


def _alert_once(
    db: Session, owner: Customer, bill: Bill, meter: Meter, period: str, addon_left: int = 0
) -> list[str]:
    sent = []
    for threshold in THRESHOLDS:
        if meter.used * 100 < threshold * (meter.limit or 0):
            continue
        db.add(UsageAlert(bill_id=bill.id, kind=meter.kind, period=period, threshold=threshold))
        try:
            db.commit()
        except IntegrityError:  # already alerted for this threshold
            db.rollback()
            continue
        subject, body = _alert_text(owner, bill, meter, threshold, addon_left)
        notify(db, customer=owner, sms=True, subject=subject, body=body)
        sent.append(subject)
    return sent


def record(
    db: Session,
    customer: Customer,
    bill: Bill,
    kind: UsageKind,
    amount: int,
    today: date | None = None,
) -> list[str]:
    """Add a customer's usage to a pack (theirs, or a family owner's they share) and send any
    80%/100% alerts it crosses to the pack's owner. Returns the alerts' subjects."""
    today = today or date.today()
    allowance = from_benefits(bill.benefits)[kind]
    if not allowance.included:
        raise NotIncludedError
    from_addon = _split_data(db, bill, allowance, amount, today) if kind == UsageKind.DATA else 0
    db.add(
        UsageEvent(
            bill_id=bill.id,
            customer_id=customer.id,
            kind=kind,
            amount=amount,
            addon_amount=from_addon,
            used_on=today,
        )
    )
    db.commit()
    if allowance.unlimited:
        return []
    owner = bill.customer
    addon_left = 0
    addon = _addon_meter(db, bill) if kind == UsageKind.DATA else None
    if addon is not None:
        addon_left = (addon.limit or 0) - addon.used
    meter = _meter(db, bill, kind, allowance, today)
    period = today.isoformat() if allowance.per_day else "pack"
    sent = _alert_once(db, owner, bill, meter, period, addon_left)
    if addon is not None:
        # Each purchase re-arms the add-on alerts, since it raises the add-on total.
        period = f"addon{addons.purchase_count(db, bill)}"
        sent += _alert_once(db, owner, bill, addon, period)
    return sent


def _mine(customer: Customer):
    """Usage events made by a customer: rows without a user belong to the pack's owner."""
    return func.coalesce(UsageEvent.customer_id, Bill.customer_id) == customer.id


def daily_averages(
    db: Session, customer: Customer, days: int = 30, today: date | None = None
) -> tuple[dict[UsageKind, float], int]:
    """Average use per day over the last `days` days, and how many days of history that is."""
    today = today or date.today()
    since = today - timedelta(days=days - 1)
    rows = db.execute(
        select(UsageEvent.kind, func.sum(UsageEvent.amount), func.min(UsageEvent.used_on))
        .join(Bill, Bill.id == UsageEvent.bill_id)
        .where(_mine(customer), UsageEvent.used_on >= since)
        .group_by(UsageEvent.kind)
    ).all()
    if not rows:
        return {}, 0
    first = min(r[2] for r in rows)
    covered = (today - first).days + 1
    # MySQL returns SUM() as Decimal; keep the averages plain floats.
    return {kind: float(total) / covered for kind, total, _ in rows}, covered


def history(
    db: Session, customer: Customer, days: int = 30, today: date | None = None
) -> list[dict]:
    """The customer's own data, calls and SMS per day for the last `days` days, oldest first.

    Days without usage are included as zeros, so a chart can plot them as they are.
    """
    today = today or date.today()
    since = today - timedelta(days=days - 1)
    rows = db.execute(
        select(UsageEvent.used_on, UsageEvent.kind, func.sum(UsageEvent.amount))
        .join(Bill, Bill.id == UsageEvent.bill_id)
        .where(_mine(customer), UsageEvent.used_on >= since, UsageEvent.used_on <= today)
        .group_by(UsageEvent.used_on, UsageEvent.kind)
    ).all()
    by_day: dict[date, dict[UsageKind, int]] = {}
    for used_on, kind, total in rows:
        by_day.setdefault(used_on, {})[kind] = int(total)
    out = []
    for i in range(days):
        day = since + timedelta(days=i)
        totals = by_day.get(day, {})
        out.append(
            {
                "day": day,
                "data_mb": totals.get(UsageKind.DATA, 0),
                "call_min": totals.get(UsageKind.CALLS, 0),
                "sms": totals.get(UsageKind.SMS, 0),
            }
        )
    return out
