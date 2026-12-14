"""Seed data: `python -m app.seed [--demo]`. Idempotent.

* Plans: the original AirFone 2020 catalogue (prepaid, postpaid, broadband), plus the
  postpaid Family plans added in 2.5.
* Add-ons: data top-ups customers can buy for the pack they're using.
* Admin: created from ADMIN_USERNAME / ADMIN_PASSWORD if no admin exists yet.
* --demo (or SEED_DEMO_DATA=true): fictional customers, bills, usage, tickets and feedback.
  All demo people are made up; no real personal data is used. Packs are dated relative to
  today so every feature has something to show: a pack about to expire (reminders), one on
  auto-renew that is due (renewal), usage near the daily limit (alerts), an add-on, and a
  family plan shared by two people.
"""

import random
import sys
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import delete, func, select

from app.core.config import get_settings
from app.core.demo import DEMO_EMAILS, DEMO_MOBILES, DEMO_PASSWORD
from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models import (
    AddonPack,
    AddonPurchase,
    Admin,
    AuthSession,
    Bill,
    Customer,
    FamilyMember,
    FamilyStatus,
    Feedback,
    Plan,
    PlanCategory,
    Satisfaction,
    Ticket,
    TicketStatus,
    UsageEvent,
    UsageKind,
)
from app.services.billing import describe_benefits

P, Q, B = PlanCategory.PREPAID, PlanCategory.POSTPAID, PlanCategory.BROADBAND

# (category, name, price, validity_days, data, calls, sms, speed, post_fup, popular)
PLANS = [
    (P, "Starter", 19, 2, "200MB", "Unlimited", None, None, None, False),
    (P, "Smart 99", 99, 18, "1GB/day", "Unlimited", "100/day", None, None, False),
    (P, "Smart 129", 129, 24, "1GB/day", "Unlimited", "300 total", None, None, False),
    (P, "Smart 149", 149, 28, "2GB/day", "Unlimited", "300 total", None, None, False),
    (P, "Smart 169", 169, 28, "2.5GB/day", "Unlimited", "500 total", None, None, False),
    (P, "Value 199", 199, 24, "1GB/day", "Unlimited", "100/day", None, None, False),
    (P, "Value 249", 249, 28, "1GB/day", "Unlimited", "100/day", None, None, False),
    (P, "Value 279", 279, 28, "1.5GB/day", "Unlimited", "100/day", None, None, False),
    (P, "Value 298", 298, 28, "2GB/day", "Unlimited", "100/day", None, None, True),
    (P, "Max 349", 349, 28, "2GB/day", "Unlimited", "100/day", None, None, False),
    (P, "Quarterly 379", 379, 84, "6GB total", "Unlimited", "900 total", None, None, False),
    (P, "Max 398", 398, 28, "3GB/day", "Unlimited", "100/day", None, None, False),
    (P, "Long 399", 399, 56, "1.5GB/day", "Unlimited", "100/day", None, None, True),
    (P, "Long 449", 449, 56, "2GB/day", "Unlimited", "100/day", None, None, False),
    (P, "Long 558", 558, 56, "3GB/day", "Unlimited", "100/day", None, None, False),
    (Q, "Postpaid 210", 210, 30, "50GB", "100 min", "Unlimited", None, None, False),
    (Q, "Postpaid 300", 300, 30, "75GB", "100 min", "Unlimited", None, None, False),
    (Q, "Postpaid 400", 400, 30, "120GB", "1000 min", "Unlimited", None, None, True),
    (Q, "Annual 749", 749, 365, "125GB", "Unlimited", "Unlimited", None, None, False),
    (Q, "Annual 999", 999, 365, "150GB", "Unlimited", "Unlimited", None, None, True),
    (Q, "Annual 1099", 1099, 365, "200GB", "Unlimited", "Unlimited", None, None, False),
    (B, "Fiber Basic", 777, 30, "500GB/month", None, None, "150 Mbps", "1 Mbps", False),
    (B, "Fiber Plus", 1055, 30, "1000GB/month", None, None, "350 Mbps", "2 Mbps", False),
    (B, "Fiber 150", 1075, 30, "1000GB/month", None, None, "150 Mbps", "1 Mbps", False),
    (B, "Fiber 350", 1999, 30, "2000GB/month", None, None, "350 Mbps", "2 Mbps", True),
    (B, "Fiber Giga", 2999, 30, "3000GB/month", None, None, "1 Gbps", "2 Mbps", False),
    (B, "Fiber Ultra", 3999, 30, "5000GB/month", None, None, "2 Gbps", "2 Mbps", False),
]

# Family plans: (name, price, validity_days, data, other people who can share the pack).
FAMILY_PLANS = [
    ("Family 699", 699, 30, "105GB", 2),
    ("Family 999", 999, 30, "190GB", 3),
]

# Data add-ons: (name, MB, price).
ADDONS = [
    ("1GB add-on", 1024, 19),
    ("6GB add-on", 6 * 1024, 61),
    ("12GB add-on", 12 * 1024, 121),
    ("50GB add-on", 50 * 1024, 301),
]

# Fictional customers: (mobile, name, email, type, city, occupation)
DEMO_CUSTOMERS = [
    ("9000000001", "Asha Verma", "asha@example.com", P, "Chennai", "Product Designer"),
    ("9000000002", "Rohan Mehta", "rohan@example.com", Q, "Bengaluru", "Data Analyst"),
    ("9000000003", "Leela Nair", "leela@example.com", B, "Kochi", "Architect"),
    ("9000000004", "Imran Shaikh", "imran@example.com", P, "Pune", "Teacher"),
    ("9000000005", "Kavya Iyer", "kavya@example.com", Q, "Hyderabad", "Doctor"),
    ("9000000006", "Arjun Iyer", "arjun@example.com", Q, "Hyderabad", "Software Engineer"),
]


# Per demo customer: days since the current pack started, auto-renew card, typical daily use
# (data MB, call minutes, SMS), and their plans from the current one back (each older pack
# ends the day the next one starts). Mobile numbers match app.core.demo.DEMO_MOBILES.
DEMO_STATE = {
    "9000000001": (5, None, (1750, 45, 6), ["Value 298", "Smart 149"]),  # near 2GB/day
    "9000000002": (29, ("Visa", "4242"), (2600, 30, 2), ["Postpaid 400"]),  # due → auto-renew
    "9000000003": (5, None, (42000, 0, 0), ["Fiber 350"]),  # broadband
    "9000000004": (26, None, (450, 15, 3), ["Value 298", "Smart 149"]),  # expires in 2 days
    "9000000005": (5, None, (3100, 60, 4), ["Family 999", "Postpaid 400"]),  # family owner
    "9000000006": (34, None, (1800, 25, 3), ["Postpaid 300"]),  # shares Kavya's pack
}
FAMILY_OWNER, FAMILY_MEMBER = "9000000005", "9000000006"
JOINED_DAYS_AGO = 4  # Arjun's own pack ended and he joined Kavya's family plan
HISTORY_DAYS = 30


def _usage_on(
    db, bill: Bill, user: Customer, day: date, daily: tuple[int, int, int], rng: random.Random
) -> None:
    part = 0.85 if day == date.today() else 1.0
    for kind, base in zip(UsageKind, daily, strict=True):
        if base:
            amount = round(base * part * rng.uniform(0.75, 1.15))
            db.add(
                UsageEvent(
                    bill_id=bill.id, customer_id=user.id, kind=kind, amount=amount, used_on=day
                )
            )


def _seed_usage(
    db, user: Customer, bills: list[Bill], daily: tuple[int, int, int], rng: random.Random
) -> None:
    """The last 30 days of use, each day on the pack in use that day (bills newest first)."""
    today = date.today()
    for back in range(HISTORY_DAYS - 1, -1, -1):
        day = today - timedelta(days=back)
        bill = next((b for b in bills if b.start_date <= day), None)
        if bill is not None:
            _usage_on(db, bill, user, day, daily, rng)


def seed_plans(db) -> int:
    """Add the catalogue to an empty database, and the Family plans to one from before 2.5."""
    added = 0
    if not db.scalar(select(func.count(Plan.id))):
        for cat, name, price, days, data, calls, sms, speed, fup, popular in PLANS:
            db.add(
                Plan(
                    category=cat,
                    name=name,
                    price=price,
                    validity_days=days,
                    data=data,
                    calls=calls,
                    sms=sms,
                    speed=speed,
                    post_fup_speed=fup,
                    is_popular=popular,
                )
            )
        added += len(PLANS)
    if not db.scalar(select(func.count(Plan.id)).where(Plan.family_members > 0)):
        for name, price, days, data, members in FAMILY_PLANS:
            db.add(
                Plan(
                    category=Q,
                    name=name,
                    price=price,
                    validity_days=days,
                    data=data,
                    calls="Unlimited",
                    sms="Unlimited",
                    family_members=members,
                    is_popular=False,
                )
            )
        added += len(FAMILY_PLANS)
    db.commit()
    return added


def seed_addons(db) -> int:
    if db.scalar(select(func.count(AddonPack.id))):
        return 0
    db.add_all(AddonPack(name=name, data_mb=mb, price=price) for name, mb, price in ADDONS)
    db.commit()
    return len(ADDONS)


def seed_admin(db) -> str | None:
    if db.scalar(select(func.count(Admin.id))):
        return None
    settings = get_settings()
    username, password = settings.admin_username, settings.admin_password
    db.add(Admin(username=username, password_hash=hash_password(password)))
    db.commit()
    return username


def seed_demo(db) -> int:
    # Keyed on the demo numbers, not "no customers yet": with a lasting database, real
    # sign-ups live alongside the demo accounts.
    present = db.scalar(select(func.count(Customer.id)).where(Customer.mobile_no.in_(DEMO_MOBILES)))
    if present == len(DEMO_MOBILES):
        return 0
    if present:  # an older release seeded fewer demo accounts: start them all afresh
        return reset_demo_data(db)
    plans = {p.name: p for p in db.scalars(select(Plan)).all()}
    today = date.today()
    pw = hash_password(DEMO_PASSWORD)
    people: dict[str, Customer] = {}
    current: dict[str, Bill] = {}
    for i, (mobile, name, email, cat, city, job) in enumerate(DEMO_CUSTOMERS):
        c = Customer(
            mobile_no=mobile,
            name=name,
            dob=date(1990 + i, 1 + i, 10 + i),
            email=email,
            password_hash=pw,
            occupation=job,
            aadhaar_last4=f"{1000 + i * 1111}"[-4:],
            house_no=f"{12 + i}",
            street="MG Road",
            city=city,
            state="Tamil Nadu" if city == "Chennai" else "Karnataka",
            pincode=f"6000{10 + i}",
            connection_type=cat,
        )
        db.add(c)
        db.flush()
        people[mobile] = c
        started, card, _daily, names = DEMO_STATE[mobile]
        if card:
            c.auto_renew = True
            c.autopay_card_brand, c.autopay_card_last4 = card
        start = today - timedelta(days=started)
        bills = []
        for j, plan_name in enumerate(names):
            plan = plans[plan_name]
            if j:  # older packs run back to back, each ending as the next one starts
                start = bills[-1].start_date - timedelta(days=plan.validity_days)
            bill = Bill(
                invoice_no=f"INV{start:%y%m}{c.id:03d}{j}",
                customer_id=c.id,
                plan_id=plan.id,
                category=cat,
                plan_name=plan.name,
                benefits=describe_benefits(plan),
                amount=plan.price,
                start_date=start,
                end_date=start + timedelta(days=plan.validity_days),
            )
            db.add(bill)
            bills.append(bill)
        db.flush()
        current[mobile] = bills[0]
        if mobile != FAMILY_MEMBER:  # the member's usage is seeded below
            _seed_usage(db, c, bills, DEMO_STATE[mobile][2], random.Random(c.id))

    # Arjun's own pack ran out and he now shares Kavya's Family 999.
    owner, member = people[FAMILY_OWNER], people[FAMILY_MEMBER]
    joined = today - timedelta(days=JOINED_DAYS_AGO)
    db.add(
        FamilyMember(
            owner_id=owner.id,
            member_id=member.id,
            status=FamilyStatus.ACTIVE,
            joined_at=datetime.combine(joined, time(9), UTC),
        )
    )
    shared, own = current[FAMILY_OWNER], current[FAMILY_MEMBER]
    rng = random.Random(member.id)
    for back in range(HISTORY_DAYS - 1, -1, -1):
        day = today - timedelta(days=back)
        bill = shared if day >= joined else own
        if bill.start_date <= day:
            _usage_on(db, bill, member, day, DEMO_STATE[FAMILY_MEMBER][2], rng)

    # Asha bought a 1GB add-on for this pack (used once her daily data runs out).
    pack = db.scalar(select(AddonPack).order_by(AddonPack.price).limit(1))
    if pack is not None:
        asha = people["9000000001"]
        db.add(
            AddonPurchase(
                invoice_no=f"ADD{today:%y%m}{asha.id:03d}0",
                customer_id=asha.id,
                bill_id=current["9000000001"].id,
                addon_id=pack.id,
                name=pack.name,
                data_mb=pack.data_mb,
                amount=pack.price,
            )
        )
    db.flush()
    customers = db.scalars(
        select(Customer).where(Customer.mobile_no.in_(DEMO_MOBILES)).order_by(Customer.mobile_no)
    ).all()
    db.add_all(
        [
            Ticket(
                ticket_no="TKT100201",
                customer_id=customers[0].id,
                assigned_to="Asha",
                description="Mobile data stops working every evening around 8 pm.",
            ),
            Ticket(
                ticket_no="TKT100202",
                customer_id=customers[2].id,
                assigned_to="Ravi",
                description="Fiber speed is far below 350 Mbps since the last outage.",
            ),
            Ticket(
                ticket_no="TKT100203",
                customer_id=customers[1].id,
                assigned_to="Meera",
                status=TicketStatus.RESOLVED,
                description="I was charged twice for my last postpaid bill.",
                response="We've refunded the duplicate charge; it reaches you in 3-5 days.",
            ),
            Feedback(
                customer_id=customers[0].id,
                name="Asha Verma",
                email="asha@example.com",
                satisfaction=Satisfaction.EXCELLENT,
                comments="Recharge took seconds!",
            ),
            Feedback(
                name="Visitor",
                email="visitor@example.com",
                satisfaction=Satisfaction.GOOD,
                comments="Clear plan comparison.",
            ),
            Feedback(
                customer_id=customers[3].id,
                name="Imran Shaikh",
                email="imran@example.com",
                satisfaction=Satisfaction.AVERAGE,
                comments="Network drops in my area.",
            ),
        ]
    )
    db.commit()
    return len(DEMO_CUSTOMERS)


def reset_demo_data(db) -> int:
    """Put the shared demo accounts back to their starting state; leave everyone else alone.

    Their bills, usage, complaints and messages go with them (cascades), along with the seeded
    feedback, then they are seeded afresh with packs dated relative to today.
    """
    # End their sessions first: SQLite may give the re-created accounts the same ids.
    ids = list(db.scalars(select(Customer.id).where(Customer.mobile_no.in_(DEMO_MOBILES))))
    db.execute(
        delete(AuthSession).where(
            AuthSession.subject_type == "customer", AuthSession.subject_id.in_(ids)
        )
    )
    db.execute(delete(Customer).where(Customer.mobile_no.in_(DEMO_MOBILES)))
    db.execute(delete(Feedback).where(Feedback.email.in_(DEMO_EMAILS)))
    db.commit()
    db.expire_all()
    return seed_demo(db)


def main(argv: list[str]) -> None:
    demo = "--demo" in argv or get_settings().seed_demo_data
    with SessionLocal() as db:
        print(f"plans added: {seed_plans(db)}")
        print(f"add-ons added: {seed_addons(db)}")
        admin = seed_admin(db)
        if admin:
            print(f"admin created: {admin} (password from ADMIN_PASSWORD, default admin12345)")
        if demo:
            n = seed_demo(db)
            print(
                f"demo customers added: {n} (password {DEMO_PASSWORD})"
                if n
                else "demo data present"
            )


if __name__ == "__main__":
    main(sys.argv[1:])
