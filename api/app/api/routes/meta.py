"""What the web app needs to know about this deployment (demo mode, demo logins)."""

from fastapi import APIRouter

from app.core import demo
from app.core.config import get_settings
from app.models import PlanCategory
from app.schemas import DemoAccount, DemoAdmin, MetaRead

router = APIRouter(tags=["meta"])

# The seeded demo customers shown as one-tap logins (see app/seed.py).
_DEMO_LOGINS = [
    ("Prepaid customer", "9000000001", PlanCategory.PREPAID),
    ("Postpaid customer", "9000000002", PlanCategory.POSTPAID),
    ("Broadband customer", "9000000003", PlanCategory.BROADBAND),
    ("Family plan owner", "9000000005", PlanCategory.POSTPAID),
]


@router.get("/meta", response_model=MetaRead)
def meta() -> MetaRead:
    settings = get_settings()
    if not settings.demo_mode:
        return MetaRead(
            version=settings.project_version,
            demo_mode=False,
            persistent_storage=settings.persistent_storage,
            sentry_dsn=settings.sentry_dsn_web or None,
            environment=settings.environment,
        )
    return MetaRead(
        version=settings.project_version,
        demo_mode=True,
        persistent_storage=settings.persistent_storage,
        sentry_dsn=settings.sentry_dsn_web or None,
        environment=settings.environment,
        demo_accounts=[
            DemoAccount(
                label=label, mobile_no=mobile, password=demo.DEMO_PASSWORD, connection_type=kind
            )
            for label, mobile, kind in _DEMO_LOGINS
        ],
        demo_admin=DemoAdmin(username=settings.admin_username, password=settings.admin_password),
    )
