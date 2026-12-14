"""Turning admin two-step sign-in (an authenticator app code) on and off."""

from __future__ import annotations

import segno
from sqlalchemy.orm import Session

from app.core import totp
from app.core.security import verify_password
from app.models import Admin
from app.services import audit, sessions
from app.services.audit import Client

BAD_CODE = "That code didn't work. Check your authenticator app."


class TwoStepError(Exception):
    def __init__(self, detail: str, fields: dict[str, str] | None = None):
        self.detail = detail
        self.fields = fields


def _actor(account: Admin) -> dict:
    return {"actor_type": "admin", "actor_id": account.id, "actor_label": account.username}


def start_setup(db: Session, account: Admin) -> tuple[str, str, str]:
    """Make a new secret (not active until confirmed). Returns secret, URI and QR code."""
    if account.totp_enabled:
        raise TwoStepError("Two-step sign-in is already on. Turn it off first to set it up again.")
    secret = totp.generate_secret()
    account.totp_secret = secret
    account.totp_last_step = None
    db.commit()
    uri = totp.otpauth_uri(secret, account.username)
    qr = segno.make(uri, error="m").png_data_uri(scale=5, border=2)
    return secret, uri, qr


def confirm(db: Session, account: Admin, code: str, client: Client, keep_session: int) -> list[str]:
    """Turn it on once a code from the new secret checks out. Returns the recovery codes."""
    if account.totp_enabled:
        raise TwoStepError("Two-step sign-in is already on.")
    if not account.totp_secret:
        raise TwoStepError("Start the setup first.")
    step = totp.verify(account.totp_secret, code, None)
    if step is None:
        raise TwoStepError(
            "That code didn't work. Check your authenticator app.", {"code": "Incorrect code."}
        )
    codes = totp.new_recovery_codes()
    account.totp_enabled = True
    account.totp_last_step = step
    account.totp_recovery_hashes = "\n".join(totp.hash_recovery_code(c) for c in codes)
    # Other devices signed in with the password alone now need the second step too.
    sessions.revoke_all(db, "admin", account.id, keep=keep_session, commit=False)
    audit.record(db, "two_step_enabled", client, commit=False, **_actor(account))
    db.commit()
    return codes


def disable(db: Session, account: Admin, password: str, code: str, client: Client) -> None:
    if not account.totp_enabled or not account.totp_secret:
        raise TwoStepError("Two-step sign-in is already off.")
    if not verify_password(password, account.password_hash):
        raise TwoStepError("Password is incorrect.", {"password": "Incorrect."})
    code = code.strip()
    if totp.looks_like_recovery_code(code):
        ok = totp.hash_recovery_code(code) in (account.totp_recovery_hashes or "").split()
    else:
        ok = totp.verify(account.totp_secret, code, account.totp_last_step) is not None
    if not ok:
        raise TwoStepError(
            "That code didn't work. Check your authenticator app.", {"code": "Incorrect code."}
        )
    account.totp_enabled = False
    account.totp_secret = None
    account.totp_last_step = None
    account.totp_recovery_hashes = None
    audit.record(db, "two_step_disabled", client, commit=False, **_actor(account))
    db.commit()
