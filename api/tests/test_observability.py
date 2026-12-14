"""Request IDs, logs, health checks, metrics and Sentry scrubbing."""

import json
import logging

import pytest
from fastapi.testclient import TestClient

from app.core import observability
from app.core.config import Settings
from app.db.session import get_db
from app.main import create_app
from tests.conftest import GOOD_CARD, plan_id


class Recorder:
    """Stands in for an OpenTelemetry counter or histogram."""

    def __init__(self) -> None:
        self.calls: list[tuple[float, dict]] = []

    def add(self, value, attributes=None):
        self.calls.append((value, dict(attributes or {})))

    record = add


@pytest.fixture
def recorded(monkeypatch):
    names = [
        "signups",
        "recharges",
        "recharge_revenue",
        "payment_failures",
        "renewals",
        "emails",
    ]
    recorders = {name: Recorder() for name in names}
    for name, rec in recorders.items():
        monkeypatch.setattr(observability, name, rec)
    return recorders


# ---------- request IDs ----------


def test_every_response_gets_a_request_id(client):
    first = client.get("/health").headers["X-Request-ID"]
    second = client.get("/api/v1/plans/9999").headers["X-Request-ID"]
    assert len(first) == 32 and first != second


def test_a_well_formed_incoming_request_id_is_kept(client):
    res = client.get("/health", headers={"X-Request-ID": "edge-abc12345"})
    assert res.headers["X-Request-ID"] == "edge-abc12345"


@pytest.mark.parametrize("bad", ["short", "has spaces in it!", "x" * 65, "<script>alert</script>"])
def test_a_malformed_incoming_request_id_is_replaced(client, bad):
    res = client.get("/health", headers={"X-Request-ID": bad})
    assert res.headers["X-Request-ID"] != bad
    assert len(res.headers["X-Request-ID"]) == 32


def test_cors_lets_the_browser_read_the_request_id(client):
    res = client.get("/api/v1/plans", headers={"Origin": "http://localhost:4200"})
    assert "x-request-id" in res.headers["access-control-expose-headers"].lower()


def test_an_unhandled_error_returns_json_with_the_request_id(db, caplog):
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db

    @app.get("/boom")
    def boom():
        raise RuntimeError("kaboom")

    with TestClient(app) as c, caplog.at_level(logging.ERROR, logger="airfone.errors"):
        res = c.get("/boom", headers={"X-Request-ID": "support-ref-0001"})
    assert res.status_code == 500
    assert res.headers["X-Request-ID"] == "support-ref-0001"
    assert res.json() == {
        "detail": "Something went wrong on our side. Please try again.",
        "request_id": "support-ref-0001",
    }
    assert "kaboom" not in res.text
    [record] = [r for r in caplog.records if r.name == "airfone.errors"]
    assert record.request_id == "support-ref-0001"
    assert record.exc_info is not None


# ---------- access log ----------


def test_access_log_has_route_status_and_request_id(client, caplog):
    with caplog.at_level(logging.DEBUG, logger="airfone.access"):
        client.get("/api/v1/plans/9999", headers={"X-Request-ID": "trace-me-123"})
        client.get("/health")
    plan_line, health_line = (r for r in caplog.records if r.name == "airfone.access")
    assert plan_line.levelno == logging.INFO
    assert plan_line.http_route == "/api/v1/plans/{plan_id}"
    assert plan_line.http_status == 404
    assert plan_line.request_id == "trace-me-123"
    # Health probes run every few seconds; they stay out of the INFO log.
    assert health_line.levelno == logging.DEBUG


def test_json_formatter_writes_one_object_with_extras():
    record = logging.LogRecord("airfone.access", logging.INFO, __file__, 1, "GET %s", ("/x",), None)
    record.request_id = "abc12345"
    record.trace_id = None
    record.span_id = None
    record.http_status = 200
    line = json.loads(observability.JsonFormatter().format(record))
    assert line["message"] == "GET /x"
    assert line["level"] == "info"
    assert line["request_id"] == "abc12345"
    assert line["http_status"] == 200
    assert "trace_id" not in line


def test_json_formatter_includes_exceptions():
    try:
        raise ValueError("nope")
    except ValueError:
        import sys

        record = logging.LogRecord("x", logging.ERROR, __file__, 1, "failed", None, sys.exc_info())
    line = json.loads(observability.JsonFormatter().format(record))
    assert "ValueError: nope" in line["exception"]


# ---------- health ----------


def test_readiness_checks_the_database(client):
    assert client.get("/health/ready").json() == {"status": "ok", "database": "up"}


def test_readiness_reports_a_broken_database(db):
    class Broken:
        def execute(self, *_):
            raise OSError("connection refused")

    app = create_app()
    app.dependency_overrides[get_db] = lambda: Broken()
    with TestClient(app) as c:
        res = c.get("/health/ready")
    assert res.status_code == 503
    assert res.json() == {"status": "unavailable", "database": "down"}


# ---------- metrics ----------


def test_unmatched_paths_share_one_route_label(client, caplog):
    with caplog.at_level(logging.INFO, logger="airfone.access"):
        client.get("/no/such/page/at/all")
    [line] = [r for r in caplog.records if r.name == "airfone.access"]
    assert line.http_route == "unmatched"


def test_business_counters(client, register, recorded):
    _, headers = register()
    assert recorded["signups"].calls == [(1, {"connection_type": "prepaid"})]

    pid = plan_id(client, "prepaid", 298)
    ok = client.post(
        "/api/v1/me/recharges", headers=headers, json={"plan_id": pid, "card": GOOD_CARD}
    )
    assert ok.status_code == 201
    assert recorded["recharges"].calls == [(1, {"category": "prepaid", "auto_renew": False})]
    assert recorded["recharge_revenue"].calls == [
        (298, {"category": "prepaid", "source": "recharge"})
    ]

    declined = GOOD_CARD | {"number": "4000 0000 0000 0002"}
    res = client.post(
        "/api/v1/me/recharges", headers=headers, json={"plan_id": pid, "card": declined}
    )
    assert res.status_code >= 400
    assert recorded["payment_failures"].calls == [(1, {"reason": "declined"})]


# ---------- Sentry ----------


def test_sentry_scrubs_credentials_and_bodies():
    event = {
        "request": {
            "headers": {"Authorization": "Bearer secret", "User-Agent": "x"},
            "cookies": {"session": "s"},
            "data": {"card": {"number": "4242424242424242"}},
        }
    }
    out = observability._scrub(event, {})
    assert out["request"]["headers"] == {"Authorization": "[removed]", "User-Agent": "x"}
    assert out["request"]["data"] == "[removed]"
    assert "cookies" not in out["request"]


def test_nothing_is_sent_anywhere_without_configuration():
    settings = Settings()
    assert observability.setup_sentry(settings) is False
    assert observability.setup_otel(settings) is False
