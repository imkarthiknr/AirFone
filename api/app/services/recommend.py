"""Plan comparison maths and the "best plan for me" pick."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.models import Plan, UsageKind
from app.services.allowances import allowances

HEADROOM = 1.2  # recommend plans with 20% more data than the measured need


@dataclass(frozen=True)
class Need:
    data_mb_per_day: float = 0
    call_min_per_day: float = 0
    sms_per_day: float = 0


@dataclass
class PlanMetrics:
    cost_per_day: float
    data_mb_per_day: float | None  # None = unlimited
    data_mb_total: int | None
    call_min_per_day: float | None  # None = unlimited
    sms_per_day: float | None  # None = unlimited


@dataclass
class Recommendation:
    plan: Plan
    fits: bool
    reasons: list[str]
    monthly_cost: int
    alternatives: list[Plan] = field(default_factory=list)


def metrics(plan: Plan) -> PlanMetrics:
    a = allowances(plan.data, plan.calls, plan.sms)
    days = plan.validity_days
    return PlanMetrics(
        cost_per_day=plan.price / max(days, 1),
        data_mb_per_day=a[UsageKind.DATA].per_day_equivalent(days),
        data_mb_total=a[UsageKind.DATA].pack_total(days),
        call_min_per_day=a[UsageKind.CALLS].per_day_equivalent(days),
        sms_per_day=a[UsageKind.SMS].per_day_equivalent(days),
    )


def _covers(allowed: float | None, needed: float) -> bool:
    return allowed is None or allowed >= needed


def _gb(mb: float) -> str:
    return f"{mb / 1024:.1f} GB"


def recommend(plans: list[Plan], need: Need) -> Recommendation | None:
    if not plans:
        return None
    scored = [(p, metrics(p)) for p in plans]

    def fits(m: PlanMetrics) -> bool:
        return (
            _covers(m.data_mb_per_day, need.data_mb_per_day * HEADROOM)
            and _covers(m.call_min_per_day, need.call_min_per_day)
            and _covers(m.sms_per_day, need.sms_per_day)
        )

    fitting = sorted(
        (x for x in scored if fits(x[1])),
        key=lambda x: (x[1].cost_per_day, -(x[1].data_mb_per_day or float("inf"))),
    )
    if fitting:
        plan, m = fitting[0]
        reasons = [f"Lowest cost that covers you: ₹{m.cost_per_day:.1f} a day."]
        if need.data_mb_per_day:
            reasons.append(
                f"Gives {_gb(m.data_mb_per_day) if m.data_mb_per_day else 'unlimited'} a day "
                f"for your ~{_gb(need.data_mb_per_day)}, with room to spare."
            )
        if need.call_min_per_day and m.call_min_per_day is None:
            reasons.append("Unlimited calls.")
        alternatives = [p for p, _ in fitting[1:3]]
        return Recommendation(plan, True, reasons, round(m.cost_per_day * 30), alternatives)

    plan, m = max(scored, key=lambda x: (x[1].data_mb_per_day or float("inf"), -x[1].cost_per_day))
    return Recommendation(
        plan,
        False,
        [
            "No plan fully covers your usage; this one comes closest.",
            f"Gives {_gb(m.data_mb_per_day or 0)} a day for your ~{_gb(need.data_mb_per_day)}.",
        ],
        round(m.cost_per_day * 30),
    )
