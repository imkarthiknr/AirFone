"""Shared dependencies: DB session, current customer, current admin, sign-in context."""

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.security import Role, decode_access_token
from app.db.session import get_db
from app.models import Admin, Customer
from app.services import sessions
from app.services.audit import Client

bearer = HTTPBearer(auto_error=False)
DbSession = Annotated[Session, Depends(get_db)]
Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]


@dataclass
class Principal:
    """Whoever the access token belongs to, and the signed-in session it came from."""

    role: Role
    account: Customer | Admin
    session_id: int


def _unauthorized() -> HTTPException:
    return HTTPException(
        status.HTTP_401_UNAUTHORIZED, "Not authenticated", headers={"WWW-Authenticate": "Bearer"}
    )


def optional_principal(db: DbSession, creds: Credentials) -> Principal | None:
    claims = decode_access_token(creds.credentials) if creds else None
    if not claims:
        return None
    subject, role, sid = claims
    session = sessions.get_active(db, sid)
    # The session must still be live (not signed out or revoked) and belong to this subject.
    if session is None or session.subject_type != role or str(session.subject_id) != subject:
        return None
    account = db.get(Customer if role == "customer" else Admin, int(subject))
    if account is None or (isinstance(account, Customer) and not account.is_active):
        return None
    return Principal(role, account, sid)


def current_principal(
    principal: Annotated[Principal | None, Depends(optional_principal)],
) -> Principal:
    if principal is None:
        raise _unauthorized()
    return principal


def optional_customer(
    principal: Annotated[Principal | None, Depends(optional_principal)],
) -> Customer | None:
    if principal is None or principal.role != "customer":
        return None
    return principal.account  # type: ignore[return-value]


def current_customer(customer: Annotated[Customer | None, Depends(optional_customer)]) -> Customer:
    if customer is None:
        raise _unauthorized()
    return customer


def current_admin(principal: Annotated[Principal, Depends(current_principal)]) -> Admin:
    if principal.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin access required")
    return principal.account  # type: ignore[return-value]


def client_info(request: Request) -> Client:
    return Client.from_request(request)


OptionalCustomer = Annotated[Customer | None, Depends(optional_customer)]
CurrentCustomer = Annotated[Customer, Depends(current_customer)]
CurrentAdmin = Annotated[Admin, Depends(current_admin)]
CurrentPrincipal = Annotated[Principal, Depends(current_principal)]
ClientInfo = Annotated[Client, Depends(client_info)]
