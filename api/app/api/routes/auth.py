"""Sign-up, sign-in, refresh, sign-out, signed-in devices and password reset.

Sign-in returns a short-lived access token in the body and sets a rotating refresh token in
an httpOnly, SameSite=Strict cookie scoped to /api/v1/auth. The cookie endpoints also need an
`X-Requested-With` header, which a cross-site form or image can't send, as a second guard
against cross-site request forgery.
"""

from typing import Annotated

from fastapi import APIRouter, Cookie, Header, Request, Response, status

from app.api.deps import ClientInfo, CurrentPrincipal, DbSession
from app.api.errors import ApiError
from app.core.config import get_settings
from app.core.ratelimit import RateLimiter
from app.models import Admin, Customer
from app.schemas import (
    AdminLogin,
    CustomerLogin,
    CustomerRead,
    CustomerRegister,
    ForgotPassword,
    RegisterResult,
    ResetPassword,
    SessionRead,
    SignedOut,
    Token,
)
from app.services import audit, customers, sessions, signin
from app.services.audit import Client

router = APIRouter(prefix="/auth", tags=["auth"])

RefreshCookie = Annotated[str | None, Cookie(alias=sessions.COOKIE_NAME)]
CsrfHeader = Annotated[str | None, Header(alias="X-Requested-With")]


# ---------- helpers ----------


def _limiter(request: Request) -> RateLimiter:
    return request.app.state.rate_limiter


def _window() -> int:
    return get_settings().rate_limit_window_minutes * 60


def _too_many(seconds: int) -> ApiError:
    minutes = max(1, -(-seconds // 60))
    unit = "minute" if minutes == 1 else "minutes"
    return ApiError(
        429,
        f"Too many attempts from your network. Try again in {minutes} {unit}.",
        headers={"Retry-After": str(seconds)},
    )


def _check_limit(request: Request, bucket: str, limit: int, client: Client) -> None:
    seconds = _limiter(request).retry_after(bucket, client.ip, limit, _window())
    if seconds:
        raise _too_many(seconds)


def _count(request: Request, bucket: str, limit: int, client: Client, db: DbSession) -> None:
    limiter = _limiter(request)
    limiter.hit(bucket, client.ip)
    # Log the moment an address crosses the limit (once per window, not every refused try).
    if limit > 0 and limiter.retry_after(bucket, client.ip, limit, _window()):
        audit.record(db, "rate_limited", client, detail=bucket)


def _require_csrf_header(value: str | None) -> None:
    if not value:
        raise ApiError(403, "Missing X-Requested-With header.")


def _set_cookie(response: Response, token: str, role: str) -> None:
    response.set_cookie(
        sessions.COOKIE_NAME,
        token,
        max_age=int(sessions.lifetime(role).total_seconds()),  # type: ignore[arg-type]
        path=sessions.COOKIE_PATH,
        httponly=True,
        secure=get_settings().cookie_secure,
        samesite="strict",
    )


def _clear_cookie(response: Response) -> None:
    response.delete_cookie(
        sessions.COOKIE_NAME,
        path=sessions.COOKIE_PATH,
        httponly=True,
        secure=get_settings().cookie_secure,
        samesite="strict",
    )


def _label(account: Customer | Admin) -> str:
    return account.mobile_no if isinstance(account, Customer) else account.username


def _token(issued: sessions.Issued, account: Customer | Admin) -> Token:
    return Token(
        access_token=issued.access_token,
        role=issued.session.subject_type,
        label=_label(account),
        expires_in=get_settings().access_token_expire_minutes * 60,
    )


def _sign_in_error(exc: signin.SignInError) -> ApiError:
    headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
    return ApiError(exc.status_code, exc.detail, exc.fields, headers)


# ---------- sign-up and sign-in ----------


@router.post("/register", response_model=RegisterResult, status_code=status.HTTP_201_CREATED)
def register(
    data: CustomerRegister, request: Request, db: DbSession, client: ClientInfo
) -> RegisterResult:
    """Open a new connection. A unique mobile number is allocated and e-mailed."""
    limit = get_settings().registrations_per_ip
    _check_limit(request, "register", limit, client)
    try:
        customer = customers.register(db, data)
    except customers.EmailTakenError as exc:
        raise ApiError(
            409, "This e-mail is already registered.", {"email": "Already registered."}
        ) from exc
    _count(request, "register", limit, client, db)
    return RegisterResult(
        customer=CustomerRead.model_validate(customer),
        message=f"Your new AirFone number is {customer.mobile_no}.",
    )


@router.post("/login", response_model=Token)
def login(
    data: CustomerLogin, request: Request, response: Response, db: DbSession, client: ClientInfo
) -> Token:
    limit = get_settings().login_failures_per_ip
    _check_limit(request, "login", limit, client)
    try:
        customer = signin.customer(db, data.mobile_no, data.password, client)
    except signin.SignInError as exc:
        if exc.status_code == 401:
            _count(request, "login", limit, client, db)
        raise _sign_in_error(exc) from exc
    issued = sessions.start(db, "customer", customer.id, client)
    _set_cookie(response, issued.refresh_token or "", "customer")
    return _token(issued, customer)


@router.post("/admin/login", response_model=Token)
def admin_login(
    data: AdminLogin, request: Request, response: Response, db: DbSession, client: ClientInfo
) -> Token:
    limit = get_settings().login_failures_per_ip
    _check_limit(request, "login", limit, client)
    try:
        account = signin.admin(db, data.username, data.password, data.code, client)
    except signin.SignInError as exc:
        if exc.status_code == 401 and exc.detail != signin.TWO_STEP_REQUIRED:
            _count(request, "login", limit, client, db)
        raise _sign_in_error(exc) from exc
    issued = sessions.start(db, "admin", account.id, client)
    _set_cookie(response, issued.refresh_token or "", "admin")
    return _token(issued, account)


# ---------- keeping a session going, and ending it ----------


@router.post("/refresh", response_model=Token)
def refresh(
    response: Response,
    db: DbSession,
    client: ClientInfo,
    x_requested_with: CsrfHeader = None,
    refresh_token: RefreshCookie = None,
) -> Token:
    """Swap the refresh cookie for a new one and a fresh access token."""
    _require_csrf_header(x_requested_with)
    if not refresh_token:
        raise ApiError(401, "Not signed in.")
    try:
        issued = sessions.refresh(db, refresh_token, client)
    except sessions.ReusedTokenError as exc:
        _clear_cookie(response)
        s = exc.session
        audit.record(
            db,
            "refresh_reuse_detected",
            client,
            actor_type=s.subject_type,
            actor_id=s.subject_id,
            actor_label=_label_for(db, s.subject_type, s.subject_id),
        )
        raise ApiError(401, "Your session ended. Please sign in again.") from exc
    account = (
        db.get(
            Customer if issued.session.subject_type == "customer" else Admin,
            issued.session.subject_id,
        )
        if issued
        else None
    )
    if (
        issued is None
        or account is None
        or (isinstance(account, Customer) and not account.is_active)
    ):
        if issued:
            sessions.revoke(db, issued.session)
        raise ApiError(401, "Your session ended. Please sign in again.")
    if issued.refresh_token:
        _set_cookie(response, issued.refresh_token, issued.session.subject_type)
    return _token(issued, account)


def _label_for(db: DbSession, role: str, subject_id: int) -> str:
    account = db.get(Customer if role == "customer" else Admin, subject_id)
    return _label(account) if account else ""


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    response: Response,
    db: DbSession,
    client: ClientInfo,
    x_requested_with: CsrfHeader = None,
    refresh_token: RefreshCookie = None,
) -> None:
    """End this device's session. Always succeeds, so signing out never gets stuck."""
    _require_csrf_header(x_requested_with)
    _clear_cookie(response)
    if refresh_token:
        session = sessions.revoke_by_token(db, refresh_token)
        if session:
            audit.record(
                db,
                "logout",
                client,
                actor_type=session.subject_type,
                actor_id=session.subject_id,
                actor_label=_label_for(db, session.subject_type, session.subject_id),
            )


@router.get("/sessions", response_model=list[SessionRead])
def my_sessions(principal: CurrentPrincipal, db: DbSession) -> list[SessionRead]:
    """Where this account is signed in, most recent first."""
    return [
        SessionRead(
            id=s.id,
            device=sessions.describe_device(s.user_agent),
            ip=s.ip,
            created_at=s.created_at,
            last_used_at=s.last_used_at,
            current=s.id == principal.session_id,
        )
        for s in sessions.list_active(db, principal.role, principal.account.id)
    ]


def _actor(principal) -> dict:
    return {
        "actor_type": principal.role,
        "actor_id": principal.account.id,
        "actor_label": _label(principal.account),
    }


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def end_session(
    session_id: int, principal: CurrentPrincipal, db: DbSession, client: ClientInfo
) -> None:
    session = sessions.get_active(db, session_id)
    if (
        session is None
        or session.subject_type != principal.role
        or session.subject_id != principal.account.id
    ):
        raise ApiError(404, "That session isn't active.")
    sessions.revoke(db, session)
    audit.record(
        db,
        "session_revoked",
        client,
        detail=sessions.describe_device(session.user_agent),
        **_actor(principal),
    )


@router.post("/logout-others", response_model=SignedOut)
def logout_others(principal: CurrentPrincipal, db: DbSession, client: ClientInfo) -> SignedOut:
    """Sign out every other device, keeping this one."""
    n = sessions.revoke_all(db, principal.role, principal.account.id, keep=principal.session_id)
    audit.record(db, "logout_everywhere", client, detail=f"{n} other sessions", **_actor(principal))
    return SignedOut(signed_out=n)


# ---------- password reset ----------


@router.post("/forgot-password", status_code=status.HTTP_202_ACCEPTED)
def forgot_password(
    data: ForgotPassword, request: Request, db: DbSession, client: ClientInfo
) -> dict[str, str]:
    """Always 202, whether or not the e-mail exists, so accounts can't be discovered."""
    limit = get_settings().reset_requests_per_ip
    _check_limit(request, "reset", limit, client)
    customers.request_password_reset(db, data.email, client)
    _count(request, "reset", limit, client, db)
    return {"detail": "If that e-mail is registered, a reset link is on its way."}


@router.post("/reset-password")
def reset_password(data: ResetPassword, db: DbSession, client: ClientInfo) -> dict[str, str]:
    try:
        customers.reset_password(db, data.token, data.new_password, client)
    except customers.InvalidResetTokenError as exc:
        raise ApiError(400, "This reset link is invalid, expired or already used.") from exc
    return {"detail": "Password updated. You can log in now."}
