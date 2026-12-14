"""POST /api/v1/jobs/run: run the scheduled jobs from an outside scheduler.

Free hosts put idle apps to sleep, which stops the in-process job loop. The GitHub Actions
workflow `.github/workflows/scheduled-jobs.yml` calls this every hour (which also wakes the
app) and once a night with `reset_demo=true`. It is authorised by a shared secret,
JOBS_TOKEN, sent as `Authorization: Bearer <token>`; with no token configured the endpoint
doesn't exist.
"""

import secrets
from typing import Annotated

from fastapi import APIRouter, Header, Query

from app.api.deps import DbSession
from app.api.errors import ApiError
from app.core.config import get_settings
from app.schemas import ScheduledJobsResult
from app.services import jobs

router = APIRouter(prefix="/jobs", tags=["jobs"])


def _check_token(authorization: str | None) -> None:
    expected = get_settings().jobs_token
    if not expected:
        raise ApiError(404, "Not found.")
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not secrets.compare_digest(token.encode(), expected.encode()):
        raise ApiError(401, "A valid jobs token is required.")


@router.post("/run", response_model=ScheduledJobsResult)
def run(
    db: DbSession,
    authorization: Annotated[str | None, Header()] = None,
    reset_demo: Annotated[bool, Query(description="Also reset the demo accounts.")] = False,
) -> ScheduledJobsResult:
    _check_token(authorization)
    # Only the public demo has demo accounts to reset.
    r = jobs.run_all(db, reset_demo=reset_demo and get_settings().demo_mode)
    return ScheduledJobsResult(
        ran=r.ran,
        renewed=r.renewed,
        renewal_failed=r.renewal_failed,
        reminders=r.reminders,
        emails_retried=r.emails_retried,
        demo_reset=r.demo_reset,
    )
