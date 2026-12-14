"""The security audit log: who signed in, failed, got locked out or changed a password."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import Request
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models import AuditEvent

# Every action the log knows, with the words the admin console shows for it.
ACTIONS = {
    "login_succeeded": "Signed in",
    "login_failed": "Wrong password",
    "two_step_failed": "Wrong two-step code",
    "account_locked": "Account locked",
    "login_blocked": "Sign-in refused while locked",
    "rate_limited": "Too many attempts from one address",
    "logout": "Signed out",
    "session_revoked": "Signed out a device",
    "logout_everywhere": "Signed out everywhere else",
    "refresh_reuse_detected": "Old sign-in token reused; session ended",
    "password_changed": "Password changed",
    "password_reset_requested": "Password reset requested",
    "password_reset": "Password reset",
    "two_step_enabled": "Two-step sign-in turned on",
    "two_step_disabled": "Two-step sign-in turned off",
    "recovery_code_used": "Recovery code used",
}


@dataclass(frozen=True)
class Client:
    ip: str = ""
    user_agent: str = ""

    @classmethod
    def from_request(cls, request: Request) -> Client:
        ip = request.client.host if request.client else ""
        return cls(ip=ip[:45], user_agent=request.headers.get("user-agent", "")[:120])


def record(
    db: Session,
    action: str,
    client: Client,
    *,
    actor_type: str = "anonymous",
    actor_id: int | None = None,
    actor_label: str = "",
    detail: str = "",
    commit: bool = True,
) -> None:
    assert action in ACTIONS, action
    db.add(
        AuditEvent(
            action=action,
            actor_type=actor_type,
            actor_id=actor_id,
            actor_label=actor_label[:50],
            ip=client.ip,
            user_agent=client.user_agent,
            detail=detail[:200],
            created_at=datetime.now(UTC),
        )
    )
    if commit:
        db.commit()


def search(
    db: Session, action: str | None, actor: str, page: int, size: int
) -> tuple[list[AuditEvent], int, int]:
    stmt = select(AuditEvent)
    if action:
        stmt = stmt.where(AuditEvent.action == action)
    if actor.strip():
        stmt = stmt.where(AuditEvent.actor_label == actor.strip())
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    items = list(
        db.scalars(
            stmt.order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
    )
    return items, total, max(1, math.ceil(total / size))


def purge_older_than(db: Session, days: int) -> int:
    cutoff = datetime.now(UTC) - timedelta(days=days)
    result = db.execute(delete(AuditEvent).where(AuditEvent.created_at < cutoff))
    db.commit()
    return result.rowcount or 0
