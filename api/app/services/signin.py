"""Signing in: password checks, account lock-out and admin two-step codes.

Wrong passwords in a row lock an account for a while (LOCKOUT_THRESHOLD, LOCKOUT_MINUTES).
Unknown accounts take as long to answer as real ones and are never "locked", so the answer
doesn't help anyone guess which accounts exist beyond what a lock-out message implies.
In demo mode the shared demo accounts never lock, so one visitor can't shut everyone out.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.core import demo, totp
from app.core.config import get_settings
from app.core.security import verify_password
from app.models import Admin, Customer
from app.services import admin as admin_service
from app.services import audit, customers
from app.services.audit import Client

TWO_STEP_REQUIRED = "Enter the 6-digit code from your authenticator app."


class SignInError(Exception):
    def __init__(
        self,
        status_code: int,
        detail: str,
        fields: dict[str, str] | None = None,
        retry_after: int | None = None,
    ):
        self.status_code = status_code
        self.detail = detail
        self.fields = fields
        self.retry_after = retry_after


def _now() -> datetime:
    return datetime.now(UTC)


def _exempt(account: Customer | Admin) -> bool:
    if isinstance(account, Customer):
        return demo.is_protected_customer(account.mobile_no)
    return demo.demo_mode()  # the hosted demo's admin is shared too


def _actor(account: Customer | Admin) -> dict:
    if isinstance(account, Customer):
        return {"actor_type": "customer", "actor_id": account.id, "actor_label": account.mobile_no}
    return {"actor_type": "admin", "actor_id": account.id, "actor_label": account.username}


def lock_seconds_left(account: Customer | Admin) -> int:
    if account.locked_until is None or _exempt(account):
        return 0
    until = account.locked_until
    until = until if until.tzinfo else until.replace(tzinfo=UTC)
    return max(0, math.ceil((until - _now()).total_seconds()))


def _locked_error(seconds: int) -> SignInError:
    minutes = max(1, math.ceil(seconds / 60))
    unit = "minute" if minutes == 1 else "minutes"
    return SignInError(
        429,
        f"Too many wrong passwords, so this account is locked for {minutes} {unit}. "
        "You can reset your password meanwhile.",
        retry_after=seconds,
    )


def _refuse_if_locked(db: Session, account: Customer | Admin, client: Client) -> None:
    seconds = lock_seconds_left(account)
    if seconds:
        audit.record(db, "login_blocked", client, **_actor(account))
        raise _locked_error(seconds)


def _failed(db: Session, account: Customer | Admin, client: Client, action: str) -> bool:
    """Count a wrong password or code. True if this one locked the account."""
    settings = get_settings()
    audit.record(db, action, client, commit=False, **_actor(account))
    locked = False
    if settings.lockout_threshold > 0 and not _exempt(account):
        account.failed_logins = (account.failed_logins or 0) + 1
        if account.failed_logins >= settings.lockout_threshold:
            account.locked_until = _now() + timedelta(minutes=settings.lockout_minutes)
            account.failed_logins = 0
            audit.record(
                db,
                "account_locked",
                client,
                commit=False,
                detail=f"{settings.lockout_minutes} minutes",
                **_actor(account),
            )
            locked = True
    db.commit()
    return locked


def _succeeded(db: Session, account: Customer | Admin, client: Client) -> None:
    account.failed_logins = 0
    account.locked_until = None
    audit.record(db, "login_succeeded", client, **_actor(account))


def customer(db: Session, mobile_no: str, password: str, client: Client) -> Customer:
    account = customers.get_by_mobile(db, mobile_no)
    if account is None or not account.is_active:
        verify_password(password, customers._DUMMY_HASH)  # same timing as a real check
        audit.record(db, "login_failed", client)
        raise SignInError(401, "Incorrect mobile number or password.")
    _refuse_if_locked(db, account, client)
    if not verify_password(password, account.password_hash):
        if _failed(db, account, client, "login_failed"):
            raise _locked_error(get_settings().lockout_minutes * 60)
        raise SignInError(401, "Incorrect mobile number or password.")
    _succeeded(db, account, client)
    return account


def _check_second_step(db: Session, account: Admin, code: str, client: Client) -> None:
    if totp.looks_like_recovery_code(code):
        hashes = (account.totp_recovery_hashes or "").split()
        digest = totp.hash_recovery_code(code)
        if digest in hashes:
            hashes.remove(digest)
            account.totp_recovery_hashes = "\n".join(hashes)
            audit.record(
                db,
                "recovery_code_used",
                client,
                commit=False,
                detail=f"{len(hashes)} left",
                **_actor(account),
            )
            return
    elif account.totp_secret:
        step = totp.verify(account.totp_secret, code, account.totp_last_step)
        if step is not None:
            account.totp_last_step = step
            return
    if _failed(db, account, client, "two_step_failed"):
        raise _locked_error(get_settings().lockout_minutes * 60)
    raise SignInError(
        401, "That code didn't work. Check your authenticator app.", {"code": "Incorrect code."}
    )


def admin(db: Session, username: str, password: str, code: str | None, client: Client) -> Admin:
    account = admin_service.get_by_username(db, username)
    if account is None:
        verify_password(password, admin_service._DUMMY_HASH)
        audit.record(db, "login_failed", client)
        raise SignInError(401, "Incorrect username or password.")
    _refuse_if_locked(db, account, client)
    if not verify_password(password, account.password_hash):
        if _failed(db, account, client, "login_failed"):
            raise _locked_error(get_settings().lockout_minutes * 60)
        raise SignInError(401, "Incorrect username or password.")
    if account.totp_enabled:
        if not code or not code.strip():
            # The password was right; ask for the second step without counting a failure.
            raise SignInError(401, TWO_STEP_REQUIRED, {"code": "required"})
        _check_second_step(db, account, code.strip(), client)
    _succeeded(db, account, client)
    return account
