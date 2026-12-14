"""Family plans: a postpaid owner shares their pack's data, calls and SMS with other numbers.

The owner invites an existing AirFone postpaid number, the member accepts from their own
account, and from then on the member's usage counts against the owner's pack and the owner
pays. A member can leave and the owner can remove anyone at any time.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models import (
    Bill,
    Customer,
    FamilyMember,
    FamilyStatus,
    Plan,
    PlanCategory,
    UsageEvent,
    UsageKind,
)
from app.services import billing
from app.services.notifications import notify

CANT_ADD = (
    "We couldn't add that number. Only active AirFone postpaid numbers that aren't in another "
    "family can join."
)


class FamilyError(Exception):
    def __init__(self, status: int, message: str, field: str | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.field = field


@dataclass
class Pack:
    """The pack a customer uses today, and whose it is when it's a family member's."""

    bill: Bill | None
    owner: Customer | None = None  # set when the pack is shared from a family owner


def membership(db: Session, customer: Customer) -> FamilyMember | None:
    return db.scalar(select(FamilyMember).where(FamilyMember.member_id == customer.id))


def family_slots(db: Session, bill: Bill | None) -> int:
    """How many members the pack can share with (0 unless it's a family plan)."""
    if bill is None or bill.plan_id is None or bill.category is not PlanCategory.POSTPAID:
        return 0
    return int(db.scalar(select(Plan.family_members).where(Plan.id == bill.plan_id)) or 0)


def pack_for(db: Session, customer: Customer, today: date | None = None) -> Pack:
    """An active member uses the owner's pack while it's a family plan; anyone else their own."""
    row = membership(db, customer)
    if row is not None and row.status is FamilyStatus.ACTIVE:
        owner_bill = billing.active_bill(db, row.owner, today)
        if family_slots(db, owner_bill):
            return Pack(owner_bill, row.owner)
    return Pack(billing.active_bill(db, customer, today))


def shared_owner(db: Session, customer: Customer) -> Customer | None:
    return pack_for(db, customer).owner


def _members(db: Session, owner: Customer) -> list[FamilyMember]:
    return list(
        db.scalars(
            select(FamilyMember)
            .where(FamilyMember.owner_id == owner.id)
            .order_by(FamilyMember.invited_at, FamilyMember.id)
        ).all()
    )


def invite(db: Session, owner: Customer, mobile_no: str) -> FamilyMember:
    if membership(db, owner) is not None:
        raise FamilyError(409, "You're part of another family, so you can't start your own.")
    bill = billing.active_bill(db, owner)
    slots = family_slots(db, bill)
    if not slots:
        raise FamilyError(409, "Recharge with a Family plan to share your pack.")
    if len(_members(db, owner)) >= slots:
        raise FamilyError(409, f"Your plan has room for {slots} members, and it's full.")
    target = db.scalar(select(Customer).where(Customer.mobile_no == mobile_no.strip()))
    if target is not None and target.id == owner.id:
        raise FamilyError(422, "That's your own number.", "mobile_no")
    if (
        target is None
        or not target.is_active
        or target.connection_type is not PlanCategory.POSTPAID
        or membership(db, target) is not None
        or db.scalar(select(func.count()).where(FamilyMember.owner_id == target.id))
    ):
        raise FamilyError(422, CANT_ADD, "mobile_no")
    row = FamilyMember(owner_id=owner.id, member_id=target.id, status=FamilyStatus.INVITED)
    db.add(row)
    db.commit()
    db.refresh(row)
    notify(
        db,
        customer=target,
        sms=True,
        subject=f"{owner.name} invited you to their AirFone family plan",
        body=(
            f"Hi {target.name}, {owner.name} invited {target.mobile_no} to share their "
            f"{bill.plan_name} plan. Accept from your AirFone dashboard to use their pack; "
            f"{owner.name} pays for it, and you can leave at any time."
        ),
    )
    return row


def respond(db: Session, member: Customer, accept: bool) -> FamilyMember | None:
    row = membership(db, member)
    if row is None or row.status is not FamilyStatus.INVITED:
        raise FamilyError(404, "You don't have a family invite.")
    owner = row.owner
    if not accept:
        db.delete(row)
        db.commit()
        notify(
            db,
            customer=owner,
            subject=f"{member.name} declined your family invite",
            body=f"Hi {owner.name}, {member.name} ({member.mobile_no}) declined your invite.",
        )
        return None
    if not family_slots(db, billing.active_bill(db, owner)):
        raise FamilyError(409, f"{owner.name}'s family plan isn't active right now.")
    row.status = FamilyStatus.ACTIVE
    row.joined_at = datetime.now(UTC)
    # The owner pays from now on, so the member's own card mandate stops.
    member.auto_renew = False
    db.commit()
    db.refresh(row)
    notify(
        db,
        customer=owner,
        sms=True,
        subject=f"{member.name} joined your family plan",
        body=(
            f"Hi {owner.name}, {member.name} ({member.mobile_no}) now shares your pack. "
            "You can see their usage and remove them from Family in your account."
        ),
    )
    return row


def leave(db: Session, member: Customer) -> None:
    row = membership(db, member)
    if row is None:
        raise FamilyError(404, "You aren't in a family.")
    owner = row.owner
    db.delete(row)
    db.commit()
    notify(
        db,
        customer=owner,
        subject=f"{member.name} left your family plan",
        body=f"Hi {owner.name}, {member.name} ({member.mobile_no}) no longer shares your pack.",
    )


def remove(db: Session, owner: Customer, member_id: int) -> None:
    row = db.scalar(
        select(FamilyMember).where(
            FamilyMember.owner_id == owner.id, FamilyMember.member_id == member_id
        )
    )
    if row is None:
        raise FamilyError(404, "That number isn't in your family.")
    member, was_active = row.member, row.status is FamilyStatus.ACTIVE
    db.delete(row)
    db.commit()
    if was_active:
        notify(
            db,
            customer=member,
            sms=True,
            subject=f"You've left {owner.name}'s family plan",
            body=(
                f"Hi {member.name}, {owner.name} removed {member.mobile_no} from their family "
                "plan. Recharge to keep using AirFone."
            ),
        )


def remove_all_for(db: Session, customer: Customer) -> None:
    """Drop every family link of a customer (used when an admin deactivates them)."""
    db.execute(
        delete(FamilyMember).where(
            (FamilyMember.owner_id == customer.id) | (FamilyMember.member_id == customer.id)
        )
    )


def data_used_by(db: Session, bill: Bill) -> dict[int, int]:
    """Data (MB) used on a pack, per person. Rows without a user are the pack owner's."""
    who = func.coalesce(UsageEvent.customer_id, bill.customer_id)
    rows = db.execute(
        select(who, func.sum(UsageEvent.amount))
        .where(UsageEvent.bill_id == bill.id, UsageEvent.kind == UsageKind.DATA)
        .group_by(who)
    ).all()
    return {int(cid): int(total) for cid, total in rows}


def overview(db: Session, customer: Customer) -> dict:
    """What the Family page shows: the customer's role and, for an owner, everyone's usage."""
    row = membership(db, customer)
    if row is not None:
        owner = row.owner
        owner_bill = billing.active_bill(db, owner)
        return {
            "role": "member" if row.status is FamilyStatus.ACTIVE else "invited",
            "owner_name": owner.name,
            "plan_name": owner_bill.plan_name if owner_bill else None,
            "pack_active": bool(family_slots(db, owner_bill)),
            "slots": 0,
            "members": [],
        }
    bill = billing.active_bill(db, customer)
    slots = family_slots(db, bill)
    rows = _members(db, customer)
    if not slots and not rows:
        return {"role": "none", "slots": 0, "members": []}
    used = data_used_by(db, bill) if bill else {}
    members = [
        {
            "id": customer.id,
            "name": customer.name,
            "mobile_no": customer.mobile_no,
            "status": "owner",
            "joined_at": None,
            "data_used_mb": used.get(customer.id, 0),
        }
    ] + [
        {
            "id": r.member.id,
            "name": r.member.name,
            "mobile_no": r.member.mobile_no,
            "status": r.status.value,
            "joined_at": r.joined_at,
            "data_used_mb": used.get(r.member_id, 0),
        }
        for r in rows
    ]
    return {
        "role": "owner",
        "owner_name": customer.name,
        "plan_name": bill.plan_name if bill else None,
        "pack_active": bool(slots),
        "slots": slots,
        "members": members,
    }


def sharing_members(db: Session) -> set[int]:
    """Ids of customers sharing someone else's pack, whose own renewals and reminders pause."""
    rows = db.execute(
        select(FamilyMember.member_id, FamilyMember.owner_id).where(
            FamilyMember.status == FamilyStatus.ACTIVE
        )
    ).all()
    return {member for member, owner in rows if _owner_has_family_pack(db, owner)}


def _owner_has_family_pack(db: Session, owner_id: int) -> bool:
    owner = db.get(Customer, owner_id)
    return owner is not None and bool(family_slots(db, billing.active_bill(db, owner)))


def account_summary(db: Session, customer: Customer) -> dict:
    """billing.account_summary, with a family member seeing the shared pack they use."""
    result = billing.account_summary(db, customer)
    row = membership(db, customer)
    if row is not None:
        result["family_role"] = "member" if row.status is FamilyStatus.ACTIVE else "invited"
    elif db.scalar(select(func.count()).where(FamilyMember.owner_id == customer.id)) or (
        family_slots(db, result["active_bill"])
    ):
        result["family_role"] = "owner"
    pack = pack_for(db, customer)
    if pack.owner is not None:
        today = date.today()
        result["active_bill"] = pack.bill
        result["queued_bill"] = None
        result["days_left"] = (pack.bill.end_date - today).days
        result["shared_by"] = pack.owner.name
    return result
