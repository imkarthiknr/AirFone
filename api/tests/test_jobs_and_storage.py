"""Lasting storage and scheduled jobs: URL handling, the jobs endpoint, demo reset, retries."""

import threading
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.core.config import get_settings, normalize_database_url
from app.models import Bill, Customer, Feedback, Notification, Ticket
from app.seed import reset_demo_data, seed_demo
from app.services import jobs, notifications

JOBS = "/api/v1/jobs/run"
TOKEN = "test-jobs-token-123"


@pytest.fixture
def settings_env(monkeypatch):
    """Set environment variables for one test and re-read settings around it."""

    def _set(**env):
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        get_settings.cache_clear()

    yield _set
    get_settings.cache_clear()


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("postgres://u:p@h/db", "postgresql+psycopg://u:p@h/db"),
        (
            "postgresql://u:p@ep-x.neon.tech/db?sslmode=require",
            "postgresql+psycopg://u:p@ep-x.neon.tech/db?sslmode=require",
        ),
        ("postgresql+psycopg://u:p@h/db", "postgresql+psycopg://u:p@h/db"),
        ("mysql+pymysql://u:p@h/db", "mysql+pymysql://u:p@h/db"),
        ("  ", "sqlite:///./airfone.db"),
    ],
)
def test_database_urls_from_providers_are_normalised(given, expected):
    assert normalize_database_url(given) == expected


def test_storage_is_reported_as_lasting_only_off_sqlite(settings_env):
    settings_env(DATABASE_URL="sqlite:///./x.db")
    assert get_settings().persistent_storage is False
    settings_env(DATABASE_URL="postgres://u:p@h/db")
    assert get_settings().persistent_storage is True
    assert get_settings().database_url.startswith("postgresql+psycopg://")


def test_jobs_endpoint_is_off_without_a_token(client):
    assert client.post(JOBS).status_code == 404


def test_jobs_endpoint_needs_the_right_token(client, settings_env):
    settings_env(JOBS_TOKEN=TOKEN)
    assert client.post(JOBS).status_code == 401
    assert client.post(JOBS, headers={"Authorization": "Bearer nope"}).status_code == 401
    res = client.post(JOBS, headers={"Authorization": f"Bearer {TOKEN}"})
    assert res.status_code == 200, res.text
    assert res.json()["ran"] is True
    assert res.json()["demo_reset"] is False


def test_nightly_reset_restores_demo_accounts_and_keeps_real_customers(
    client, db, register, settings_env
):
    settings_env(JOBS_TOKEN=TOKEN, DEMO_MODE="true")
    seed_demo(db)
    real, _ = register(email="real.person@example.com")

    # A visitor changes a demo account: a new complaint and an extra (cancelled) pack.
    asha = db.scalar(select(Customer).where(Customer.mobile_no == "9000000001"))
    asha.name = "Changed by a visitor"
    db.add(Ticket(ticket_no="TKT999999", customer_id=asha.id, assigned_to="X", description="hi"))
    db.commit()
    tickets_before = db.scalar(select(func.count(Ticket.id)))

    res = client.post(
        JOBS, params={"reset_demo": "true"}, headers={"Authorization": f"Bearer {TOKEN}"}
    )
    assert res.status_code == 200, res.text
    assert res.json()["demo_reset"] is True

    db.expire_all()
    asha = db.scalar(select(Customer).where(Customer.mobile_no == "9000000001"))
    assert asha.name == "Asha Verma"
    assert db.scalar(select(func.count(Ticket.id))) == tickets_before - 1
    assert db.scalar(select(Customer).where(Customer.mobile_no == real["mobile_no"]))
    assert db.scalar(select(func.count(Customer.id))) == 7
    # Seeded feedback is replaced, not duplicated.
    assert db.scalar(select(func.count(Feedback.id))) == 3


def test_reset_is_ignored_outside_demo_mode(client, db, settings_env):
    settings_env(JOBS_TOKEN=TOKEN)
    res = client.post(
        JOBS, params={"reset_demo": "true"}, headers={"Authorization": f"Bearer {TOKEN}"}
    )
    assert res.json()["demo_reset"] is False


def test_demo_seed_ignores_real_customers(db, register):
    register(email="first.real@example.com")
    assert seed_demo(db) == 6
    assert reset_demo_data(db) == 6
    assert db.scalar(select(func.count(Customer.id))) == 7
    assert db.scalar(select(func.count(Bill.id))) >= 5


def test_demo_emails_are_reserved_in_demo_mode(client, settings_env):
    from tests.conftest import registration

    settings_env(DEMO_MODE="true")
    res = client.post("/api/v1/auth/register", json=registration(email="Rohan@example.com"))
    assert res.status_code == 409


def test_only_one_jobs_run_at_a_time(db):
    engine = db.get_bind()
    with jobs.job_lock(engine) as first:
        assert first is True
        result = {}
        t = threading.Thread(target=lambda: result.update(r=jobs.run_all(db).ran))
        t.start()
        t.join()
        assert result["r"] is False
    with jobs.job_lock(engine) as again:
        assert again is True


def test_backoff_doubles_each_attempt():
    now = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    assert notifications.retry_due(1, now - timedelta(minutes=2), now)
    assert not notifications.retry_due(2, now - timedelta(minutes=3), now)
    assert notifications.retry_due(2, now - timedelta(minutes=4), now)
    assert notifications.retry_due(0, None, now)


def test_failed_emails_are_retried_until_they_go_or_give_up(
    db, register, monkeypatch, settings_env
):
    settings_env(SMTP_HOST="smtp.invalid", NOTIFICATION_MAX_ATTEMPTS="3")
    outcomes = iter([False, False, True])  # welcome fails, first retry fails, second succeeds
    monkeypatch.setattr(notifications, "_deliver_email", lambda *a: next(outcomes))

    register(email="retry.me@example.com")
    n = db.scalar(select(Notification).where(Notification.recipient == "retry.me@example.com"))
    assert (n.delivered, n.attempts) == (False, 1)

    start = datetime.now(UTC)
    assert notifications.retry_failed(db, now=start) == 0  # too soon: waits 2 minutes
    assert notifications.retry_failed(db, now=start + timedelta(minutes=3)) == 0
    db.refresh(n)
    assert (n.delivered, n.attempts) == (False, 2)
    assert notifications.retry_failed(db, now=start + timedelta(minutes=8)) == 1
    db.refresh(n)
    assert (n.delivered, n.attempts) == (True, 3)


def test_retries_stop_at_the_limit(db, register, monkeypatch, settings_env):
    settings_env(SMTP_HOST="smtp.invalid", NOTIFICATION_MAX_ATTEMPTS="2")
    monkeypatch.setattr(notifications, "_deliver_email", lambda *a: False)
    register(email="never@example.com")
    later = datetime.now(UTC) + timedelta(hours=1)
    notifications.retry_failed(db, now=later)
    notifications.retry_failed(db, now=later + timedelta(hours=1))
    n = db.scalar(select(Notification).where(Notification.recipient == "never@example.com"))
    assert (n.delivered, n.attempts) == (False, 2)


def test_no_retries_without_an_email_provider(db, register):
    register(email="outbox.only@example.com")
    n = db.scalar(select(Notification).where(Notification.recipient == "outbox.only@example.com"))
    assert n.attempts == 0
    assert notifications.retry_failed(db) == 0


def test_jobs_lock_holds_across_connections_on_postgres_and_mysql(db):
    from sqlalchemy import text

    engine = db.get_bind()
    if engine.dialect.name not in ("postgresql", "mysql"):
        pytest.skip("cross-process lock only applies to Postgres and MySQL")
    with engine.connect() as other:  # stands in for another instance of the app
        if engine.dialect.name == "postgresql":
            other.execute(text("SELECT pg_advisory_lock(:k)"), {"k": jobs._LOCK_KEY})
        else:
            other.execute(text("SELECT GET_LOCK(:n, 0)"), {"n": jobs._LOCK_NAME})
        with jobs.job_lock(engine) as held:
            assert held is False
        if engine.dialect.name == "postgresql":
            other.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": jobs._LOCK_KEY})
        else:
            other.execute(text("SELECT RELEASE_LOCK(:n)"), {"n": jobs._LOCK_NAME})
    with jobs.job_lock(engine) as held:
        assert held is True
