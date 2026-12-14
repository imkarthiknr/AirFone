"""Data add-ons: one-off top-ups that add data to the pack in use until it ends.

Add-on data is used only once the pack's own data (today's, for a daily pack) runs out, so
a customer never pays for a top-up they didn't need that day. Usage events record how much
of each burst came from add-on data (see usage.record).
"""

from __future__ import annotations

import secrets
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import observability
from app.models import AddonPack, AddonPurchase, Bill, Customer, UsageKind
from app.schemas import CardDetails
from app.services import family, payments
from app.services.allowances import from_benefits
from app.services.notifications import notify


class AddonError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def list_packs(db: Session) -> list[AddonPack]:
    return list(
        db.scalars(
            select(AddonPack).where(AddonPack.is_active.is_(True)).order_by(AddonPack.price)
        ).all()
    )


def addon_total(db: Session, bill: Bill) -> int:
    """Add-on data (MB) bought for a pack."""
    stmt = select(func.coalesce(func.sum(AddonPurchase.data_mb), 0)).where(
        AddonPurchase.bill_id == bill.id
    )
    return int(db.scalar(stmt) or 0)


def purchase_count(db: Session, bill: Bill) -> int:
    return int(
        db.scalar(select(func.count(AddonPurchase.id)).where(AddonPurchase.bill_id == bill.id)) or 0
    )


def purchases_for(db: Session, customer: Customer) -> list[AddonPurchase]:
    return list(
        db.scalars(
            select(AddonPurchase)
            .where(AddonPurchase.customer_id == customer.id)
            .order_by(AddonPurchase.created_at.desc(), AddonPurchase.id.desc())
        ).all()
    )


def can_top_up(bill: Bill | None) -> bool:
    """Only packs with a set amount of data can take an add-on."""
    if bill is None:
        return False
    data = from_benefits(bill.benefits)[UsageKind.DATA]
    return data.included and not data.unlimited


def buy(db: Session, customer: Customer, addon_id: int, card: CardDetails) -> AddonPurchase:
    pack = db.get(AddonPack, addon_id)
    if pack is None or not pack.is_active:
        raise AddonError(404, "Add-on not found.")
    bill = family.pack_for(db, customer).bill
    if bill is None:
        raise AddonError(409, "You don't have an active pack. Recharge first.")
    if not can_top_up(bill):
        raise AddonError(409, "Your pack's data is unlimited, so it doesn't need an add-on.")
    try:
        payment = payments.charge(db, customer, pack.price, card)
    except payments.PaymentError as exc:
        reason = f"invalid_{exc.field}" if exc.field else "declined"
        observability.payment_failures.add(1, {"reason": reason})
        raise
    purchase = AddonPurchase(
        invoice_no="ADD" + date.today().strftime("%y%m") + secrets.token_hex(4).upper(),
        customer_id=customer.id,
        bill_id=bill.id,
        addon_id=pack.id,
        payment=payment,
        name=pack.name,
        data_mb=pack.data_mb,
        amount=pack.price,
    )
    db.add(purchase)
    db.commit()
    db.refresh(purchase)
    observability.recharge_revenue.add(
        pack.price, {"category": bill.category.value, "source": "addon"}
    )
    notify(
        db,
        customer=customer,
        sms=True,
        subject=f"Add-on added: {pack.name} on {customer.mobile_no}",
        body=(
            f"Hi {customer.name}, {pack.name} (₹{pack.price}) is added to your "
            f"{bill.plan_name} pack. It's used once the pack's own data runs out and lasts "
            f"until {bill.end_date:%d %b %Y}. Invoice {purchase.invoice_no}."
        ),
    )
    return purchase
