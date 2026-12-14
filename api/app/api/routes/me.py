"""The signed-in customer's account."""

from typing import Annotated

from fastapi import APIRouter, Query, status
from sqlalchemy import select

from app.api.deps import ClientInfo, CurrentCustomer, CurrentPrincipal, DbSession
from app.api.errors import ApiError
from app.api.routes.plans import recommendation_read
from app.core import demo
from app.models import Notification, PlanCategory, UsageKind
from app.schemas import (
    AccountSummary,
    AddonPackRead,
    AddonPurchaseRead,
    AddonPurchaseRequest,
    AddonsRead,
    AutoRenewUpdate,
    BillRead,
    ChangePassword,
    CustomerProfileUpdate,
    CustomerRead,
    FamilyAnswer,
    FamilyInvite,
    FamilyRead,
    MeterRead,
    MyRecommendation,
    NotificationRead,
    RechargeRequest,
    TicketCreate,
    TicketRead,
    UsageCreate,
    UsageDay,
    UsageHistory,
    UsageRead,
    UsageRecorded,
)
from app.services import addons, billing, customers, family, payments, support, usage
from app.services.recommend import Need, metrics, recommend

router = APIRouter(prefix="/me", tags=["my account"])


@router.get("", response_model=AccountSummary)
def summary(customer: CurrentCustomer, db: DbSession) -> AccountSummary:
    return AccountSummary.model_validate(family.account_summary(db, customer), from_attributes=True)


@router.put("/profile", response_model=CustomerRead)
def update_profile(data: CustomerProfileUpdate, customer: CurrentCustomer, db: DbSession):
    return CustomerRead.model_validate(customers.update_profile(db, customer, data))


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    data: ChangePassword,
    customer: CurrentCustomer,
    principal: CurrentPrincipal,
    db: DbSession,
    client: ClientInfo,
) -> None:
    """Change the password. Every other signed-in device is signed out."""
    if demo.is_protected_customer(customer.mobile_no):
        raise ApiError(403, demo.LOCKED_MESSAGE)
    if not customers.change_password(
        db,
        customer,
        data.current_password,
        data.new_password,
        client,
        keep_session=principal.session_id,
    ):
        raise ApiError(400, "Current password is incorrect.", {"current_password": "Incorrect."})


@router.get("/bills", response_model=list[BillRead])
def my_bills(customer: CurrentCustomer, db: DbSession) -> list[BillRead]:
    return [BillRead.model_validate(b) for b in billing.bills_for(db, customer)]


@router.get("/bills/{bill_id}", response_model=BillRead)
def my_bill(bill_id: int, customer: CurrentCustomer, db: DbSession) -> BillRead:
    bill = billing.get_bill_for(db, customer, bill_id)
    if bill is None:
        raise ApiError(404, "Bill not found.")
    return BillRead.model_validate(bill)


@router.post("/recharges", response_model=BillRead, status_code=status.HTTP_201_CREATED)
def recharge(data: RechargeRequest, customer: CurrentCustomer, db: DbSession) -> BillRead:
    """Buy a plan: validates the plan type, takes a (mock) card payment and issues a bill."""
    owner = family.shared_owner(db, customer)
    if owner is not None:
        raise ApiError(
            409, f"You share {owner.name}'s family plan. Leave the family to recharge yourself."
        )
    try:
        bill = billing.recharge(db, customer, data.plan_id, data.card, auto_renew=data.auto_renew)
    except billing.PlanNotAvailableError as exc:
        raise ApiError(404, "Plan not found.") from exc
    except billing.WrongConnectionTypeError as exc:
        raise ApiError(
            409,
            f"Your connection is {exc.connection.value}; choose a {exc.connection.value} plan.",
        ) from exc
    except payments.PaymentError as exc:
        db.rollback()
        fields = {exc.field: exc.message} if exc.field else None
        raise ApiError(402, exc.message, fields) from exc
    return BillRead.model_validate(bill)


@router.get("/tickets", response_model=list[TicketRead])
def my_tickets(customer: CurrentCustomer, db: DbSession) -> list[TicketRead]:
    return [TicketRead.model_validate(t) for t in support.tickets_for(db, customer)]


@router.post("/tickets", response_model=TicketRead, status_code=status.HTTP_201_CREATED)
def raise_ticket(data: TicketCreate, customer: CurrentCustomer, db: DbSession) -> TicketRead:
    return TicketRead.model_validate(support.create_ticket(db, customer, data.description))


@router.get("/notifications", response_model=list[NotificationRead])
def my_notifications(customer: CurrentCustomer, db: DbSession) -> list[NotificationRead]:
    """E-mails and SMS sent to this customer (newest first)."""
    rows = db.scalars(
        select(Notification)
        .where(Notification.customer_id == customer.id)
        .order_by(Notification.id.desc())
        .limit(50)
    ).all()
    return [NotificationRead.model_validate(n) for n in rows]


@router.put("/auto-renew", response_model=CustomerRead)
def auto_renew(data: AutoRenewUpdate, customer: CurrentCustomer, db: DbSession) -> CustomerRead:
    """Turn auto-renew off, or back on if a card from an earlier recharge is on file."""
    if data.enabled and family.shared_owner(db, customer) is not None:
        raise ApiError(409, "Your family plan's owner renews the pack you share.")
    try:
        return CustomerRead.model_validate(billing.set_auto_renew(db, customer, data.enabled))
    except billing.NoMandateError as exc:
        raise ApiError(
            409, 'Recharge with "Renew automatically" ticked to set up auto-renew.'
        ) from exc


def _usage_read(db: DbSession, customer) -> UsageRead:
    bill = family.pack_for(db, customer).bill
    return UsageRead(
        bill=BillRead.model_validate(bill) if bill else None,
        meters=[MeterRead.model_validate(m) for m in usage.meters(db, bill)] if bill else [],
        can_simulate=demo.demo_mode(),
    )


@router.get("/usage", response_model=UsageRead)
def my_usage(customer: CurrentCustomer, db: DbSession) -> UsageRead:
    """Data, calls and SMS used against the current pack."""
    return _usage_read(db, customer)


@router.post("/usage", response_model=UsageRecorded, status_code=status.HTTP_201_CREATED)
def simulate_usage(data: UsageCreate, customer: CurrentCustomer, db: DbSession) -> UsageRecorded:
    """Demo only: add usage to the current pack (a real network feeds this from its records).

    Crossing 80% or 100% of an allowance sends an SMS and e-mail alert, once per threshold.
    """
    if not demo.demo_mode():
        raise ApiError(403, "Usage can only be simulated in the demo.")
    if data.amount > usage.MAX_SIMULATED[data.kind]:
        limit = usage.MAX_SIMULATED[data.kind]
        raise ApiError(422, f"At most {limit} at a time.", {"amount": f"At most {limit}."})
    bill = family.pack_for(db, customer).bill
    if bill is None:
        raise ApiError(409, "You don't have an active pack. Recharge first.")
    try:
        alerts = usage.record(db, customer, bill, data.kind, data.amount)
    except usage.NotIncludedError as exc:
        raise ApiError(409, f"Your pack doesn't include {data.kind.value}.") from exc
    return UsageRecorded(**_usage_read(db, customer).model_dump(), alerts=alerts)


@router.get("/usage/history", response_model=UsageHistory)
def my_usage_history(
    customer: CurrentCustomer,
    db: DbSession,
    days: Annotated[int, Query(ge=7, le=90)] = 30,
) -> UsageHistory:
    """Your own data, calls and SMS per day (oldest first, days without usage as zeros).

    On a family plan this is your usage only, not the whole family's.
    """
    return UsageHistory(days=[UsageDay(**d) for d in usage.history(db, customer, days)])


# ---------- add-ons ----------


@router.get("/addons", response_model=AddonsRead)
def my_addons(customer: CurrentCustomer, db: DbSession) -> AddonsRead:
    """Data add-ons you can buy for the pack in use, and the ones you've bought."""
    return AddonsRead(
        packs=[AddonPackRead.model_validate(p) for p in addons.list_packs(db)],
        can_top_up=addons.can_top_up(family.pack_for(db, customer).bill),
        purchases=[AddonPurchaseRead.model_validate(p) for p in addons.purchases_for(db, customer)],
    )


@router.post("/addons", response_model=AddonPurchaseRead, status_code=status.HTTP_201_CREATED)
def buy_addon(
    data: AddonPurchaseRequest, customer: CurrentCustomer, db: DbSession
) -> AddonPurchaseRead:
    """Buy a data add-on for the pack in use. It's used once the pack's own data runs out."""
    try:
        return AddonPurchaseRead.model_validate(addons.buy(db, customer, data.addon_id, data.card))
    except addons.AddonError as exc:
        raise ApiError(exc.status, exc.message) from exc
    except payments.PaymentError as exc:
        db.rollback()
        fields = {exc.field: exc.message} if exc.field else None
        raise ApiError(402, exc.message, fields) from exc


# ---------- family plans ----------


def _family_error(exc: family.FamilyError) -> ApiError:
    return ApiError(exc.status, exc.message, {exc.field: exc.message} if exc.field else None)


@router.get("/family", response_model=FamilyRead)
def my_family(customer: CurrentCustomer, db: DbSession) -> FamilyRead:
    """Your family plan: who shares your pack, or whose pack you share or are invited to."""
    return FamilyRead.model_validate(family.overview(db, customer))


@router.post("/family/invites", response_model=FamilyRead, status_code=status.HTTP_201_CREATED)
def invite_to_family(data: FamilyInvite, customer: CurrentCustomer, db: DbSession) -> FamilyRead:
    """Invite an AirFone postpaid number to share your Family plan."""
    try:
        family.invite(db, customer, data.mobile_no)
    except family.FamilyError as exc:
        raise _family_error(exc) from exc
    return FamilyRead.model_validate(family.overview(db, customer))


@router.post("/family/answer", response_model=FamilyRead)
def answer_family_invite(
    data: FamilyAnswer, customer: CurrentCustomer, db: DbSession
) -> FamilyRead:
    """Accept or decline a family invite. Accepting turns your own auto-renew off."""
    try:
        family.respond(db, customer, data.accept)
    except family.FamilyError as exc:
        raise _family_error(exc) from exc
    return FamilyRead.model_validate(family.overview(db, customer))


@router.delete("/family", response_model=FamilyRead)
def leave_family(customer: CurrentCustomer, db: DbSession) -> FamilyRead:
    """Stop sharing someone's family plan (or cancel an invite you haven't answered)."""
    try:
        family.leave(db, customer)
    except family.FamilyError as exc:
        raise _family_error(exc) from exc
    return FamilyRead.model_validate(family.overview(db, customer))


@router.delete("/family/members/{member_id}", response_model=FamilyRead)
def remove_family_member(member_id: int, customer: CurrentCustomer, db: DbSession) -> FamilyRead:
    """Remove someone from your family plan, or withdraw their invite."""
    try:
        family.remove(db, customer, member_id)
    except family.FamilyError as exc:
        raise _family_error(exc) from exc
    return FamilyRead.model_validate(family.overview(db, customer))


@router.get("/recommendation", response_model=MyRecommendation)
def my_recommendation(customer: CurrentCustomer, db: DbSession) -> MyRecommendation:
    """The cheapest plan that covers the last 30 days of usage, with 20% headroom."""
    averages, days = usage.daily_averages(db, customer)
    current = family.pack_for(db, customer).bill
    current_plan = billing.get_plan(db, current.plan_id) if current and current.plan_id else None
    result = MyRecommendation(
        days_of_history=days,
        recommendation=None,
        current_plan_name=current.plan_name if current else None,
        current_monthly_cost=round(metrics(current_plan).cost_per_day * 30)
        if current_plan
        else None,
    )
    if not days:
        return result
    need = Need(
        data_mb_per_day=averages.get(UsageKind.DATA, 0),
        call_min_per_day=averages.get(UsageKind.CALLS, 0),
        sms_per_day=averages.get(UsageKind.SMS, 0),
    )
    category = PlanCategory(customer.connection_type)
    rec = recommend(billing.list_plans(db, category), need)
    result.recommendation = recommendation_read(rec, need) if rec else None
    return result
