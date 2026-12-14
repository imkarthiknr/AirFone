"""Public-demo rules: which accounts are the shared demo ones and what they may not change.

In demo mode (DEMO_MODE=true, used by the hosted copy) anyone can log in with the published
demo accounts. To stop one visitor locking everyone else out, those accounts keep their
passwords, can't be deactivated or deleted, and the demo admin's login can't be changed.
"""

from app.core.config import get_settings

DEMO_PASSWORD = "airfone123"
DEMO_MOBILES = (
    "9000000001",
    "9000000002",
    "9000000003",
    "9000000004",
    "9000000005",
    "9000000006",
)
# The seeded demo e-mails (customers and sample feedback), reserved so a sign-up can't take
# one and block the nightly reset.
DEMO_EMAILS = (
    "asha@example.com",
    "rohan@example.com",
    "leela@example.com",
    "imran@example.com",
    "kavya@example.com",
    "arjun@example.com",
    "visitor@example.com",
)

LOCKED_MESSAGE = (
    "This is a shared demo account, so it can't be changed here. "
    "Register your own connection to try this."
)


def demo_mode() -> bool:
    return get_settings().demo_mode


def is_protected_customer(mobile_no: str) -> bool:
    return demo_mode() and mobile_no in DEMO_MOBILES


def is_reserved_email(email: str) -> bool:
    return demo_mode() and email.strip().lower() in DEMO_EMAILS
