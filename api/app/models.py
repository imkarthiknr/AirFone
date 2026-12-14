"""ORM models (SQLAlchemy 2, typed). Portable across SQLite and MySQL."""

from __future__ import annotations

import enum
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class PlanCategory(enum.StrEnum):
    PREPAID = "prepaid"
    POSTPAID = "postpaid"
    BROADBAND = "broadband"


class TicketStatus(enum.StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"


class Satisfaction(enum.StrEnum):
    EXCELLENT = "excellent"
    GOOD = "good"
    AVERAGE = "average"
    BAD = "bad"


def _enum(e: type[enum.Enum], name: str) -> Enum:
    # Store the lowercase values (not member names) as VARCHAR for portability.
    return Enum(
        e, name=name, native_enum=False, length=20, values_callable=lambda x: [m.value for m in x]
    )


class Customer(Base):
    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(primary_key=True)
    mobile_no: Mapped[str] = mapped_column(String(10), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(80))
    dob: Mapped[date] = mapped_column(Date)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    occupation: Mapped[str] = mapped_column(String(80))
    # Only the last four digits are kept; the full number is validated and discarded.
    aadhaar_last4: Mapped[str] = mapped_column(String(4))
    house_no: Mapped[str] = mapped_column(String(20))
    street: Mapped[str] = mapped_column(String(80))
    city: Mapped[str] = mapped_column(String(60))
    state: Mapped[str] = mapped_column(String(60))
    pincode: Mapped[str] = mapped_column(String(6))
    connection_type: Mapped[PlanCategory] = mapped_column(_enum(PlanCategory, "plan_category"))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Auto-renew: a mock card mandate. Only the brand and last four digits are kept.
    auto_renew: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    autopay_card_brand: Mapped[str | None] = mapped_column(String(20))
    autopay_card_last4: Mapped[str | None] = mapped_column(String(4))
    # Brute-force protection: wrong passwords in a row, and when a lock-out ends.
    failed_logins: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    bills: Mapped[list[Bill]] = relationship(
        back_populates="customer", cascade="all, delete-orphan"
    )
    tickets: Mapped[list[Ticket]] = relationship(
        back_populates="customer", cascade="all, delete-orphan"
    )


class Admin(Base):
    __tablename__ = "admins"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    failed_logins: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Two-step sign-in with an authenticator app (TOTP, RFC 6238). The secret is set when
    # setup starts and only counts once a code from it is confirmed (totp_enabled).
    totp_secret: Mapped[str | None] = mapped_column(String(64))
    totp_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Last accepted 30-second step, so one code can't be used twice.
    totp_last_step: Mapped[int | None] = mapped_column(Integer)
    # SHA-256 hashes of unused one-time recovery codes, one per line.
    totp_recovery_hashes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    @property
    def recovery_codes_left(self) -> int:
        return len((self.totp_recovery_hashes or "").split())


class Plan(Base):
    __tablename__ = "plans"

    id: Mapped[int] = mapped_column(primary_key=True)
    category: Mapped[PlanCategory] = mapped_column(_enum(PlanCategory, "plan_category"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    price: Mapped[int] = mapped_column(Integer)  # whole rupees
    validity_days: Mapped[int] = mapped_column(Integer)
    data: Mapped[str] = mapped_column(String(40))  # "2GB/day", "125GB", "1000GB/month"
    calls: Mapped[str | None] = mapped_column(String(40))
    sms: Mapped[str | None] = mapped_column(String(40))
    speed: Mapped[str | None] = mapped_column(String(20))  # broadband only
    post_fup_speed: Mapped[str | None] = mapped_column(String(20))  # broadband only
    is_popular: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Family plans (postpaid): how many other AirFone numbers can share the pack. 0 = none.
    family_members: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class Payment(Base):
    """A mock card payment. Card numbers and CVVs are never stored."""

    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(primary_key=True)
    reference: Mapped[str] = mapped_column(String(24), unique=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"))
    amount: Mapped[int] = mapped_column(Integer)
    card_brand: Mapped[str] = mapped_column(String(20))
    card_last4: Mapped[str] = mapped_column(String(4))
    cardholder_name: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Bill(Base):
    """A recharge/bill. Plan details are snapshotted so later plan edits don't rewrite history."""

    __tablename__ = "bills"

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_no: Mapped[str] = mapped_column(String(24), unique=True)
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), index=True
    )
    plan_id: Mapped[int | None] = mapped_column(ForeignKey("plans.id", ondelete="SET NULL"))
    payment_id: Mapped[int | None] = mapped_column(ForeignKey("payments.id", ondelete="SET NULL"))
    category: Mapped[PlanCategory] = mapped_column(_enum(PlanCategory, "plan_category"), index=True)
    plan_name: Mapped[str] = mapped_column(String(60))
    benefits: Mapped[str] = mapped_column(String(255))
    amount: Mapped[int] = mapped_column(Integer)
    start_date: Mapped[date] = mapped_column(Date, index=True)
    end_date: Mapped[date] = mapped_column(Date)
    # True when the background job bought this pack (it then starts when the previous one ends).
    auto_renewed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Smallest "days left" an expiry reminder has been sent for, so each one goes out once.
    reminded_days_left: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    customer: Mapped[Customer] = relationship(back_populates="bills")
    payment: Mapped[Payment | None] = relationship()


class Ticket(Base):
    __tablename__ = "tickets"

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_no: Mapped[str] = mapped_column(String(12), unique=True)
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), index=True
    )
    description: Mapped[str] = mapped_column(Text)
    assigned_to: Mapped[str] = mapped_column(String(50))
    status: Mapped[TicketStatus] = mapped_column(
        _enum(TicketStatus, "ticket_status"), default=TicketStatus.OPEN, index=True
    )
    response: Mapped[str | None] = mapped_column(Text)
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    customer: Mapped[Customer] = relationship(back_populates="tickets")


class Feedback(Base):
    __tablename__ = "feedback"

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id", ondelete="SET NULL"))
    name: Mapped[str] = mapped_column(String(80))
    email: Mapped[str] = mapped_column(String(255))
    satisfaction: Mapped[Satisfaction] = mapped_column(_enum(Satisfaction, "satisfaction"))
    comments: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Notification(Base):
    """Outbox for every e-mail/SMS the system sends (delivered via SMTP when configured)."""

    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int | None] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), index=True
    )
    channel: Mapped[str] = mapped_column(String(10))  # "email" | "sms"
    recipient: Mapped[str] = mapped_column(String(255))
    subject: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    delivered: Mapped[bool] = mapped_column(Boolean, default=False)
    # Delivery attempts so far (0 when no provider is configured) and when the last one ran.
    # Failed e-mails are retried by the jobs with exponential backoff.
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class UsageKind(enum.StrEnum):
    DATA = "data"  # megabytes
    CALLS = "calls"  # minutes
    SMS = "sms"  # messages


class UsageEvent(Base):
    """Usage recorded against a pack (data in MB, calls in minutes, SMS as a count).

    A real network would feed these from call-detail records. Here they are seeded for the
    demo customers, and visitors can add more from the dashboard in demo mode.
    """

    __tablename__ = "usage_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    bill_id: Mapped[int] = mapped_column(ForeignKey("bills.id", ondelete="CASCADE"), index=True)
    kind: Mapped[UsageKind] = mapped_column(_enum(UsageKind, "usage_kind"))
    amount: Mapped[int] = mapped_column(Integer)
    # Of `amount`, the part taken from add-on data once the pack's own allowance ran out (MB).
    addon_amount: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Who used it: the pack's owner or a family member sharing it (null on rows from before
    # family plans, which are the owner's).
    customer_id: Mapped[int | None] = mapped_column(
        ForeignKey("customers.id", ondelete="SET NULL"), index=True
    )
    used_on: Mapped[date] = mapped_column(Date, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AddonPack(Base):
    """A data top-up that can be bought on top of a mobile pack. Valid until that pack ends."""

    __tablename__ = "addon_packs"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(40), unique=True)
    data_mb: Mapped[int] = mapped_column(Integer)
    price: Mapped[int] = mapped_column(Integer)  # whole rupees
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class AddonPurchase(Base):
    """An add-on bought for one pack. Name, data and price are snapshotted like a bill's."""

    __tablename__ = "addon_purchases"

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_no: Mapped[str] = mapped_column(String(24), unique=True)
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), index=True
    )
    # The pack it tops up (the family owner's pack when a member buys it).
    bill_id: Mapped[int] = mapped_column(ForeignKey("bills.id", ondelete="CASCADE"), index=True)
    addon_id: Mapped[int | None] = mapped_column(ForeignKey("addon_packs.id", ondelete="SET NULL"))
    payment_id: Mapped[int | None] = mapped_column(ForeignKey("payments.id", ondelete="SET NULL"))
    name: Mapped[str] = mapped_column(String(40))
    data_mb: Mapped[int] = mapped_column(Integer)
    amount: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    bill: Mapped[Bill] = relationship()
    payment: Mapped[Payment | None] = relationship()


class FamilyStatus(enum.StrEnum):
    INVITED = "invited"
    ACTIVE = "active"


class FamilyMember(Base):
    """A number sharing a family plan owner's pack. Each number is in at most one family."""

    __tablename__ = "family_members"

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), index=True
    )
    member_id: Mapped[int] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), unique=True
    )
    status: Mapped[FamilyStatus] = mapped_column(_enum(FamilyStatus, "family_status"))
    invited_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    joined_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    owner: Mapped[Customer] = relationship(foreign_keys=[owner_id])
    member: Mapped[Customer] = relationship(foreign_keys=[member_id])


class UsageAlert(Base):
    """One row per (pack, meter, day, threshold) alert sent, so alerts are never repeated."""

    __tablename__ = "usage_alerts"
    __table_args__ = (UniqueConstraint("bill_id", "kind", "period", "threshold"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    bill_id: Mapped[int] = mapped_column(ForeignKey("bills.id", ondelete="CASCADE"), index=True)
    kind: Mapped[UsageKind] = mapped_column(_enum(UsageKind, "usage_kind"))
    # "pack" for whole-pack allowances, or the ISO date for daily ones.
    period: Mapped[str] = mapped_column(String(10))
    threshold: Mapped[int] = mapped_column(Integer)  # percent: 80 or 100
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AuthSession(Base):
    """One signed-in device. Its refresh token rotates on every use; only hashes are stored.

    `previous_hash` is the token it replaced. Seeing that one again means the token was copied
    and used elsewhere, so the session is revoked (refresh-token reuse detection).
    """

    __tablename__ = "auth_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    subject_type: Mapped[str] = mapped_column(String(10))  # "customer" or "admin"
    subject_id: Mapped[int] = mapped_column(Integer)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    previous_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    user_agent: Mapped[str] = mapped_column(String(120), default="")
    ip: Mapped[str] = mapped_column(String(45), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_used_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index("ix_auth_sessions_subject", "subject_type", "subject_id"),)


class AuditEvent(Base):
    """Security-relevant events: sign-ins, lock-outs, password and two-step changes."""

    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    action: Mapped[str] = mapped_column(String(40), index=True)
    actor_type: Mapped[str] = mapped_column(String(10))  # customer, admin or anonymous
    actor_id: Mapped[int | None] = mapped_column(Integer)
    # Who it was, as a person reads it: a mobile number or an admin username. Only set for
    # real accounts, so a mistyped password in the username box is never stored.
    actor_label: Mapped[str] = mapped_column(String(50), default="")
    ip: Mapped[str] = mapped_column(String(45), default="")
    user_agent: Mapped[str] = mapped_column(String(120), default="")
    detail: Mapped[str] = mapped_column(String(200), default="")
