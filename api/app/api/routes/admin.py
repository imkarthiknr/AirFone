"""Admin console endpoints (require an admin token)."""

import csv
import io
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query, status
from fastapi.responses import StreamingResponse

from app.api.deps import ClientInfo, CurrentAdmin, CurrentPrincipal, DbSession
from app.api.errors import ApiError
from app.core import demo
from app.models import Customer, PlanCategory, TicketStatus
from app.schemas import (
    AdminCustomerUpdate,
    AdminProfileUpdate,
    AdminRead,
    AdminStats,
    AdminTicketRead,
    AuditEventRead,
    BillingReport,
    BillingReportRow,
    BillRead,
    CustomerRead,
    FeedbackRead,
    JobRunResult,
    NotificationRead,
    Page,
    RecoveryCodes,
    TicketRespond,
    TwoStepCode,
    TwoStepDisable,
    TwoStepSetup,
)
from app.services import admin as svc
from app.services import audit, billing, customers, jobs, sessions, support, two_step

router = APIRouter(prefix="/admin", tags=["admin"])

PageNo = Annotated[int, Query(ge=1)]
PageSize = Annotated[int, Query(ge=1, le=100)]


def _ticket_read(t) -> AdminTicketRead:
    return AdminTicketRead.model_validate(
        {
            **{k: getattr(t, k) for k in AdminTicketRead.model_fields if hasattr(t, k)},
            "customer_name": t.customer.name,
            "customer_email": t.customer.email,
            "customer_mobile": t.customer.mobile_no,
        }
    )


def _customer_or_404(db: DbSession, customer_id: int) -> Customer:
    customer = db.get(Customer, customer_id)
    if customer is None:
        raise ApiError(404, "Customer not found.")
    return customer


# ---------- profile & stats ----------


@router.get("/me", response_model=AdminRead)
def me(admin: CurrentAdmin) -> AdminRead:
    return AdminRead.model_validate(admin)


@router.put("/me", response_model=AdminRead)
def update_me(
    data: AdminProfileUpdate,
    admin: CurrentAdmin,
    principal: CurrentPrincipal,
    db: DbSession,
    client: ClientInfo,
) -> AdminRead:
    if demo.demo_mode():
        raise ApiError(403, "The demo admin's login can't be changed.")
    try:
        updated = svc.update_profile(db, admin, data)
        if data.new_password:
            # A new password signs out every other device.
            sessions.revoke_all(db, "admin", admin.id, keep=principal.session_id)
            audit.record(
                db,
                "password_changed",
                client,
                actor_type="admin",
                actor_id=admin.id,
                actor_label=admin.username,
            )
        return AdminRead.model_validate(updated)
    except svc.WrongPasswordError as exc:
        raise ApiError(
            400, "Current password is incorrect.", {"current_password": "Incorrect."}
        ) from exc
    except svc.UsernameTakenError as exc:
        raise ApiError(409, "That username is taken.", {"username": "Already taken."}) from exc


# ---------- two-step sign-in ----------


def _no_demo_two_step() -> None:
    if demo.demo_mode():
        # Turning it on would lock every other visitor out of the shared demo admin.
        raise ApiError(403, "Two-step sign-in can't be turned on for the shared demo admin.")


def _two_step_error(exc: two_step.TwoStepError) -> ApiError:
    return ApiError(400, exc.detail, exc.fields)


@router.post("/me/two-step/setup", response_model=TwoStepSetup)
def two_step_setup(admin: CurrentAdmin, db: DbSession) -> TwoStepSetup:
    """Start setup: scan the QR code with an authenticator app, then confirm a code."""
    _no_demo_two_step()
    try:
        secret, uri, qr = two_step.start_setup(db, admin)
    except two_step.TwoStepError as exc:
        raise _two_step_error(exc) from exc
    return TwoStepSetup(secret=secret, otpauth_uri=uri, qr_code=qr)


@router.post("/me/two-step/confirm", response_model=RecoveryCodes)
def two_step_confirm(
    data: TwoStepCode,
    admin: CurrentAdmin,
    principal: CurrentPrincipal,
    db: DbSession,
    client: ClientInfo,
) -> RecoveryCodes:
    """Turn two-step sign-in on. The recovery codes are shown this once."""
    _no_demo_two_step()
    try:
        codes = two_step.confirm(db, admin, data.code, client, principal.session_id)
    except two_step.TwoStepError as exc:
        raise _two_step_error(exc) from exc
    return RecoveryCodes(recovery_codes=codes)


@router.post("/me/two-step/disable", status_code=status.HTTP_204_NO_CONTENT)
def two_step_disable(
    data: TwoStepDisable, admin: CurrentAdmin, db: DbSession, client: ClientInfo
) -> None:
    try:
        two_step.disable(db, admin, data.password, data.code, client)
    except two_step.TwoStepError as exc:
        raise _two_step_error(exc) from exc


# ---------- security log ----------


@router.get("/audit-events/actions")
def audit_actions(_: CurrentAdmin) -> dict[str, str]:
    """Every action the security log records, with its description."""
    return audit.ACTIONS


@router.get("/audit-events", response_model=Page[AuditEventRead])
def audit_events(
    _: CurrentAdmin,
    db: DbSession,
    action: str | None = None,
    actor: str = "",
    page: PageNo = 1,
    size: PageSize = 25,
) -> Page[AuditEventRead]:
    """Sign-ins, failures, lock-outs and password changes, newest first."""
    if action and action not in audit.ACTIONS:
        raise ApiError(422, "Unknown action.", {"action": "Unknown action."})
    items, total, pages = audit.search(db, action, actor, page, size)
    return Page(
        items=[
            AuditEventRead.model_validate(e).model_copy(
                update={
                    "device": sessions.describe_device(e.user_agent) if e.user_agent else "",
                    "description": audit.ACTIONS.get(e.action, e.action),
                }
            )
            for e in items
        ],
        total=total,
        page=page,
        size=size,
        pages=pages,
    )


@router.get("/stats", response_model=AdminStats)
def stats(_: CurrentAdmin, db: DbSession) -> AdminStats:
    return AdminStats.model_validate(svc.stats(db))


@router.post("/jobs/run", response_model=JobRunResult)
def run_jobs(_: CurrentAdmin, db: DbSession) -> JobRunResult:
    """Run renewals, expiry reminders and e-mail retries now (they also run on a schedule)."""
    r = jobs.run_all(db)
    return JobRunResult(
        ran=r.ran,
        renewed=r.renewed,
        renewal_failed=r.renewal_failed,
        reminders=r.reminders,
        emails_retried=r.emails_retried,
    )


def _guard_demo_customer(customer: Customer) -> None:
    if demo.is_protected_customer(customer.mobile_no):
        raise ApiError(403, demo.LOCKED_MESSAGE)


# ---------- customers ----------


@router.get("/customers", response_model=Page[CustomerRead])
def customers_list(
    _: CurrentAdmin,
    db: DbSession,
    q: Annotated[str, Query(max_length=80)] = "",
    connection_type: PlanCategory | None = None,
    page: PageNo = 1,
    size: PageSize = 20,
) -> Page[CustomerRead]:
    items, total, pages = svc.search_customers(db, q, connection_type, page, size)
    return Page[CustomerRead](
        items=[CustomerRead.model_validate(c) for c in items],
        total=total,
        page=page,
        size=size,
        pages=pages,
    )


@router.get("/customers/{customer_id}", response_model=CustomerRead)
def customer_detail(customer_id: int, _: CurrentAdmin, db: DbSession) -> CustomerRead:
    return CustomerRead.model_validate(_customer_or_404(db, customer_id))


@router.get("/customers/{customer_id}/bills", response_model=list[BillRead])
def customer_bills(customer_id: int, _: CurrentAdmin, db: DbSession) -> list[BillRead]:
    customer = _customer_or_404(db, customer_id)
    return [BillRead.model_validate(b) for b in billing.bills_for(db, customer)]


@router.put("/customers/{customer_id}", response_model=CustomerRead)
def customer_update(
    customer_id: int, data: AdminCustomerUpdate, _: CurrentAdmin, db: DbSession
) -> CustomerRead:
    customer = _customer_or_404(db, customer_id)
    if not data.is_active:
        _guard_demo_customer(customer)
    updated = svc.update_customer(db, customer, data)
    if not data.is_active:
        sessions.revoke_all(db, "customer", customer.id)  # a deactivated account signs out
    return CustomerRead.model_validate(updated)


@router.post("/customers/{customer_id}/password-reset", status_code=status.HTTP_202_ACCEPTED)
def customer_password_reset(customer_id: int, _: CurrentAdmin, db: DbSession) -> dict[str, str]:
    """E-mail the customer a reset link (admins never see or set passwords)."""
    customer = _customer_or_404(db, customer_id)
    _guard_demo_customer(customer)
    customers.request_password_reset(db, customer.email)
    return {"detail": f"Reset link sent to {customer.email}."}


@router.delete("/customers/{customer_id}", status_code=status.HTTP_204_NO_CONTENT)
def customer_delete(customer_id: int, _: CurrentAdmin, db: DbSession) -> None:
    customer = _customer_or_404(db, customer_id)
    _guard_demo_customer(customer)
    sessions.revoke_all(db, "customer", customer.id, commit=False)
    svc.delete_customer(db, customer)


# ---------- tickets ----------


@router.get("/tickets", response_model=Page[AdminTicketRead])
def tickets(
    _: CurrentAdmin,
    db: DbSession,
    status_filter: Annotated[TicketStatus | None, Query(alias="status")] = None,
    page: PageNo = 1,
    size: PageSize = 20,
) -> Page[AdminTicketRead]:
    items, total, pages = svc.search_tickets(db, status_filter, page, size)
    return Page[AdminTicketRead](
        items=[_ticket_read(t) for t in items], total=total, page=page, size=size, pages=pages
    )


@router.get("/tickets/{ticket_id}", response_model=AdminTicketRead)
def ticket(ticket_id: int, _: CurrentAdmin, db: DbSession) -> AdminTicketRead:
    t = svc.get_ticket(db, ticket_id)
    if t is None:
        raise ApiError(404, "Ticket not found.")
    return _ticket_read(t)


@router.post("/tickets/{ticket_id}/respond", response_model=AdminTicketRead)
def respond(
    ticket_id: int, data: TicketRespond, admin: CurrentAdmin, db: DbSession
) -> AdminTicketRead:
    """Reply to the customer (e-mailed) and mark the ticket resolved."""
    t = svc.get_ticket(db, ticket_id)
    if t is None:
        raise ApiError(404, "Ticket not found.")
    return _ticket_read(support.respond(db, t, data.message, admin.username))


# ---------- billing report ----------


def _report(db: DbSession, start: date, end: date, category: PlanCategory | None):
    if end < start:
        raise ApiError(422, "End date must be on or after start date.", {"end": "Before start."})
    rows = svc.billing_report(db, start, end, category)
    return [
        BillingReportRow(
            invoice_no=b.invoice_no,
            mobile_no=c.mobile_no,
            customer_name=c.name,
            email=c.email,
            category=b.category,
            plan_name=b.plan_name,
            amount=b.amount,
            start_date=b.start_date,
        )
        for b, c in rows
    ]


@router.get("/billing-report", response_model=BillingReport)
def billing_report(
    _: CurrentAdmin, db: DbSession, start: date, end: date, category: PlanCategory | None = None
) -> BillingReport:
    rows = _report(db, start, end, category)
    return BillingReport(
        start=start,
        end=end,
        category=category,
        rows=rows,
        total_amount=sum(r.amount for r in rows),
        count=len(rows),
    )


@router.get("/billing-report.csv", response_class=StreamingResponse)
def billing_report_csv(
    _: CurrentAdmin, db: DbSession, start: date, end: date, category: PlanCategory | None = None
):
    rows = _report(db, start, end, category)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Invoice", "Mobile", "Customer", "Email", "Type", "Plan", "Amount", "Date"])
    for r in rows:
        writer.writerow(
            [
                r.invoice_no,
                r.mobile_no,
                r.customer_name,
                r.email,
                r.category.value,
                r.plan_name,
                r.amount,
                r.start_date.isoformat(),
            ]
        )
    filename = f"airfone-bills-{start}-{end}.csv"
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------- feedback & outbox ----------


@router.get("/feedback", response_model=Page[FeedbackRead])
def feedback(_: CurrentAdmin, db: DbSession, page: PageNo = 1, size: PageSize = 20):
    items, total, pages = svc.list_feedback(db, page, size)
    return Page[FeedbackRead](
        items=[FeedbackRead.model_validate(f) for f in items],
        total=total,
        page=page,
        size=size,
        pages=pages,
    )


@router.get("/notifications", response_model=Page[NotificationRead])
def notifications(_: CurrentAdmin, db: DbSession, page: PageNo = 1, size: PageSize = 20):
    """The outbox: every e-mail/SMS the system has sent."""
    items, total, pages = svc.list_notifications(db, page, size)
    return Page[NotificationRead](
        items=[NotificationRead.model_validate(n) for n in items],
        total=total,
        page=page,
        size=size,
        pages=pages,
    )
