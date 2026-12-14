"""Signed-in sessions with rotating refresh tokens.

Signing in creates a session and hands the browser a random refresh token in an httpOnly
cookie (JavaScript can't read it). Each refresh swaps it for a new one and returns a fresh
15-minute access token. If a token that was already swapped turns up again, someone copied
it, so the whole session ends. Signing out, changing a password or "sign out everywhere"
revoke sessions, and since every access token names its session, they stop working at once.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, or_, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import Role, create_access_token, hash_token, new_refresh_token
from app.models import AuthSession
from app.services import audit

COOKIE_NAME = "airfone_refresh"
COOKIE_PATH = "/api/v1/auth"
# Two tabs refreshing at the same moment both send the old token. The second one inside this
# window is treated as that race, not as theft: it gets an access token, no new cookie.
REFRESH_GRACE = timedelta(seconds=30)


@dataclass
class Issued:
    session: AuthSession
    access_token: str
    refresh_token: str | None  # None when the cookie should stay as it is


class ReusedTokenError(Exception):
    """An already-rotated refresh token was presented; the session has been revoked."""

    def __init__(self, session: AuthSession):
        self.session = session


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(value: datetime) -> datetime:
    # SQLite hands back naive datetimes; they were stored in UTC.
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def lifetime(role: Role) -> timedelta:
    settings = get_settings()
    if role == "admin":
        return timedelta(hours=settings.admin_session_hours)
    return timedelta(days=settings.refresh_token_expire_days)


def _access(session: AuthSession) -> str:
    return create_access_token(str(session.subject_id), session.subject_type, session.id)  # type: ignore[arg-type]


def start(db: Session, role: Role, subject_id: int, client: audit.Client) -> Issued:
    token = new_refresh_token()
    now = _now()
    session = AuthSession(
        subject_type=role,
        subject_id=subject_id,
        token_hash=hash_token(token),
        user_agent=client.user_agent,
        ip=client.ip,
        created_at=now,
        last_used_at=now,
        expires_at=now + lifetime(role),
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return Issued(session, _access(session), token)


def is_active(session: AuthSession | None) -> bool:
    return (
        session is not None and session.revoked_at is None and _aware(session.expires_at) > _now()
    )


def get_active(db: Session, session_id: int) -> AuthSession | None:
    session = db.get(AuthSession, session_id)
    return session if is_active(session) else None


def refresh(db: Session, token: str, client: audit.Client) -> Issued | None:
    """Swap a refresh token for a new one. None if it is unknown or the session ended."""
    digest = hash_token(token)
    now = _now()
    session = db.scalar(select(AuthSession).where(AuthSession.token_hash == digest))
    if session is None:
        stale = db.scalar(select(AuthSession).where(AuthSession.previous_hash == digest))
        if stale is None or not is_active(stale):
            return None
        rotated = _aware(stale.rotated_at) if stale.rotated_at else None
        if rotated and now - rotated <= REFRESH_GRACE:
            stale.last_used_at = now
            db.commit()
            return Issued(stale, _access(stale), None)
        stale.revoked_at = now
        db.commit()
        raise ReusedTokenError(stale)
    if not is_active(session):
        return None
    new_token = new_refresh_token()
    session.previous_hash = digest
    session.token_hash = hash_token(new_token)
    session.rotated_at = now
    session.last_used_at = now
    if client.user_agent:
        session.user_agent = client.user_agent
    if client.ip:
        session.ip = client.ip
    db.commit()
    return Issued(session, _access(session), new_token)


def revoke(db: Session, session: AuthSession) -> None:
    if session.revoked_at is None:
        session.revoked_at = _now()
        db.commit()


def revoke_by_token(db: Session, token: str) -> AuthSession | None:
    digest = hash_token(token)
    session = db.scalar(
        select(AuthSession).where(
            or_(AuthSession.token_hash == digest, AuthSession.previous_hash == digest)
        )
    )
    if session is not None and session.revoked_at is None:
        revoke(db, session)
        return session
    return None


def revoke_all(
    db: Session, role: Role, subject_id: int, *, keep: int | None = None, commit: bool = True
) -> int:
    stmt = update(AuthSession).where(
        AuthSession.subject_type == role,
        AuthSession.subject_id == subject_id,
        AuthSession.revoked_at.is_(None),
    )
    if keep is not None:
        stmt = stmt.where(AuthSession.id != keep)
    result = db.execute(stmt.values(revoked_at=_now()))
    if commit:
        db.commit()
    return result.rowcount or 0


def list_active(db: Session, role: Role, subject_id: int) -> list[AuthSession]:
    rows = db.scalars(
        select(AuthSession)
        .where(
            AuthSession.subject_type == role,
            AuthSession.subject_id == subject_id,
            AuthSession.revoked_at.is_(None),
        )
        .order_by(AuthSession.last_used_at.desc())
    )
    return [s for s in rows if is_active(s)]


def purge(db: Session, days: int) -> int:
    """Delete sessions that ended (expired or revoked) more than `days` ago."""
    cutoff = _now() - timedelta(days=days)
    result = db.execute(
        delete(AuthSession).where(
            or_(AuthSession.expires_at < cutoff, AuthSession.revoked_at < cutoff)
        )
    )
    db.commit()
    return result.rowcount or 0


def describe_device(user_agent: str) -> str:
    """A short, human name for a browser, e.g. "Chrome on Android"."""
    ua = user_agent.lower()
    browser = next(
        (
            name
            for key, name in (
                ("edg/", "Edge"),
                ("opr/", "Opera"),
                ("firefox/", "Firefox"),
                ("chrome/", "Chrome"),
                ("safari/", "Safari"),
                ("python", "Script"),
                ("curl/", "curl"),
            )
            if key in ua
        ),
        "Browser",
    )
    system = next(
        (
            name
            for key, name in (
                ("android", "Android"),
                ("iphone", "iPhone"),
                ("ipad", "iPad"),
                ("windows", "Windows"),
                ("mac os", "macOS"),
                ("linux", "Linux"),
            )
            if key in ua
        ),
        "",
    )
    return f"{browser} on {system}" if system else browser
