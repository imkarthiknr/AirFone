"""Usage meters and alerts, plan comparison and recommendations, auto-renew and reminders,
demo mode, and serving the web app from the API."""

from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.models import Bill, Customer, Notification, UsageKind
from app.services import lifecycle
from app.services.allowances import Allowance, from_benefits, parse_count, parse_data
from tests.conftest import GOOD_CARD, plan_id


@pytest.fixture
def demo_mode(monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _recharge(client, headers, category="prepaid", price=298, **extra):
    res = client.post(
        "/api/v1/me/recharges",
        headers=headers,
        json={"plan_id": plan_id(client, category, price), "card": GOOD_CARD, **extra},
    )
    assert res.status_code == 201, res.text
    return res.json()


# ---------- allowances ----------


def test_allowance_parsing():
    assert parse_data("2GB/day") == Allowance(2048, per_day=True)
    assert parse_data("2.5GB/day") == Allowance(2560, per_day=True)
    assert parse_data("200MB") == Allowance(200)
    assert parse_data("6GB total") == Allowance(6144)
    assert parse_data("1000GB/month") == Allowance(1024000)
    assert parse_count("Unlimited").unlimited
    assert parse_count("100 min") == Allowance(100)
    assert parse_count("100/day") == Allowance(100, per_day=True)
    assert parse_count(None).included is False
    found = from_benefits("150 Mbps speed, 500GB/month data, 1 Mbps after FUP")
    assert found[UsageKind.DATA].limit == 512000
    assert not found[UsageKind.CALLS].included


def test_plans_carry_comparison_figures(client):
    plans = {p["name"]: p for p in client.get("/api/v1/plans").json()}
    assert plans["Value 298"]["cost_per_day"] == pytest.approx(10.64, abs=0.01)
    assert plans["Value 298"]["data_gb_per_day"] == 2.0
    assert plans["Value 298"]["data_gb_total"] == 56.0
    assert plans["Postpaid 210"]["data_gb_total"] == 50.0


# ---------- usage meters & alerts ----------


def test_usage_meter_and_alerts_fire_once(client, register, demo_mode, db):
    _, headers = register()
    assert client.get("/api/v1/me/usage", headers=headers).json()["meters"] == []
    _recharge(client, headers)

    usage = client.get("/api/v1/me/usage", headers=headers).json()
    assert usage["can_simulate"] is True
    data = next(m for m in usage["meters"] if m["kind"] == "data")
    assert (data["used"], data["limit"], data["period"]) == (0, 2048, "today")

    res = client.post("/api/v1/me/usage", headers=headers, json={"kind": "data", "amount": 1700})
    assert res.status_code == 201
    assert res.json()["alerts"] == ["You've used 80% of today's data"]

    res = client.post("/api/v1/me/usage", headers=headers, json={"kind": "data", "amount": 10})
    assert res.json()["alerts"] == []  # 80% already sent today

    res = client.post("/api/v1/me/usage", headers=headers, json={"kind": "data", "amount": 400})
    body = res.json()
    assert body["alerts"] == ["You've used all of today's data"]
    data = next(m for m in body["meters"] if m["kind"] == "data")
    assert data["percent"] == 100 and data["used"] == 2110

    sms = db.scalars(select(Notification).where(Notification.channel == "sms")).all()
    assert sum("today's data" in n.subject for n in sms) == 2


def test_usage_rules(client, register, demo_mode):
    _, headers = register(connection_type="broadband", email="b@example.com")
    res = client.post("/api/v1/me/usage", headers=headers, json={"kind": "data", "amount": 10})
    assert res.status_code == 409  # no active pack
    _recharge(client, headers, "broadband", 777)
    res = client.post("/api/v1/me/usage", headers=headers, json={"kind": "calls", "amount": 5})
    assert res.status_code == 409  # broadband has no calls
    res = client.post("/api/v1/me/usage", headers=headers, json={"kind": "data", "amount": 99999})
    assert res.status_code == 422


def test_usage_simulation_is_demo_only(client, register):
    _, headers = register()
    _recharge(client, headers)
    res = client.post("/api/v1/me/usage", headers=headers, json={"kind": "data", "amount": 10})
    assert res.status_code == 403
    assert client.get("/api/v1/me/usage", headers=headers).json()["can_simulate"] is False


# ---------- recommendations ----------


def test_public_recommendation_picks_cheapest_plan_that_fits(client):
    res = client.get(
        "/api/v1/plans/recommend",
        params={"category": "prepaid", "data_gb_per_day": 0.5, "calls_min_per_day": 20},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["fits"] is True
    assert body["plan"]["name"] == "Smart 149"  # 2GB/day at ₹5.3 a day beats 1GB/day plans
    assert body["need"]["data_gb_per_day"] == 0.5

    heavy = client.get(
        "/api/v1/plans/recommend", params={"category": "prepaid", "data_gb_per_day": 10}
    ).json()
    assert heavy["fits"] is False and heavy["plan"]["data"] == "3GB/day"


def test_my_recommendation_uses_usage_history(client, register, demo_mode):
    _, headers = register()
    assert client.get("/api/v1/me/recommendation", headers=headers).json() == {
        "days_of_history": 0,
        "recommendation": None,
        "current_plan_name": None,
        "current_monthly_cost": None,
    }
    _recharge(client, headers)
    client.post("/api/v1/me/usage", headers=headers, json={"kind": "data", "amount": 600})
    body = client.get("/api/v1/me/recommendation", headers=headers).json()
    assert body["days_of_history"] == 1
    assert body["current_plan_name"] == "Value 298"
    assert body["current_monthly_cost"] == 319
    assert body["recommendation"]["plan"]["name"] == "Smart 149"


# ---------- auto-renew & reminders ----------


def test_recharge_can_set_up_auto_renew_and_toggle_it(client, register):
    _, headers = register()
    res = client.put("/api/v1/me/auto-renew", headers=headers, json={"enabled": True})
    assert res.status_code == 409  # no card on file yet
    _recharge(client, headers, auto_renew=True)
    me = client.get("/api/v1/me", headers=headers).json()["customer"]
    assert me["auto_renew"] is True
    assert (me["autopay_card_brand"], me["autopay_card_last4"]) == ("Visa", "4242")
    res = client.put("/api/v1/me/auto-renew", headers=headers, json={"enabled": False})
    assert res.json()["auto_renew"] is False


def _age_pack(db, days_left: int) -> Bill:
    bill = db.scalars(select(Bill)).one()
    length = bill.end_date - bill.start_date
    bill.end_date = date.today() + timedelta(days=days_left)
    bill.start_date = bill.end_date - length
    db.commit()
    return bill


def test_auto_renew_queues_the_next_pack_once(client, register, db):
    _, headers = register()
    _recharge(client, headers, auto_renew=True)
    old = _age_pack(db, 1)

    assert lifecycle.run(db).renewed == 1
    assert lifecycle.run(db).renewed == 0  # idempotent

    summary = client.get("/api/v1/me", headers=headers).json()
    assert summary["active_bill"]["id"] == old.id
    queued = summary["queued_bill"]
    assert queued["auto_renewed"] is True
    assert queued["start_date"] == (old.end_date + timedelta(days=1)).isoformat()
    assert queued["payment"]["card_last4"] == "4242"
    subjects = [n.subject for n in db.scalars(select(Notification)).all()]
    assert any(s.startswith("Auto-renewed: Value 298") for s in subjects)


def test_expiry_reminders_go_out_once_per_stage(client, register, db):
    _, headers = register()
    _recharge(client, headers)
    bill = _age_pack(db, 5)
    assert lifecycle.run(db).reminders == 0  # not within 3 days yet

    bill.end_date = date.today() + timedelta(days=2)
    db.commit()
    assert lifecycle.run(db).reminders == 1
    assert lifecycle.run(db).reminders == 0

    bill.end_date = date.today()
    db.commit()
    assert lifecycle.run(db).reminders == 1
    subjects = [n.subject for n in db.scalars(select(Notification)).all()]
    assert "Your AirFone pack expires in 2 days" in subjects
    assert "Your AirFone pack expires today" in subjects


def test_admin_can_run_jobs_now(client, register, admin_headers, db):
    _, headers = register()
    _recharge(client, headers)
    _age_pack(db, 1)
    res = client.post("/api/v1/admin/jobs/run", headers=admin_headers)
    assert res.json() == {
        "ran": True,
        "renewed": 0,
        "renewal_failed": 0,
        "reminders": 1,
        "emails_retried": 0,
    }
    assert client.post("/api/v1/admin/jobs/run", headers=headers).status_code in (401, 403)


# ---------- demo mode ----------


def test_meta_hides_demo_logins_outside_demo_mode(client):
    from app.core.config import get_settings

    assert client.get("/api/v1/meta").json() == {
        "version": "2.5.0",
        "demo_mode": False,
        "persistent_storage": get_settings().persistent_storage,
        "sentry_dsn": None,
        "environment": "development",
        "demo_accounts": [],
        "demo_admin": None,
    }


def test_demo_accounts_cannot_be_locked(client, demo_mode, db, admin_headers):
    from app.seed import seed_demo

    seed_demo(db)
    meta = client.get("/api/v1/meta").json()
    assert meta["demo_mode"] is True
    assert [a["mobile_no"] for a in meta["demo_accounts"]] == [
        "9000000001",
        "9000000002",
        "9000000003",
        "9000000005",
    ]
    login = client.post(
        "/api/v1/auth/login", json={"mobile_no": "9000000001", "password": "airfone123"}
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    res = client.post(
        "/api/v1/me/password",
        headers=headers,
        json={"current_password": "airfone123", "new_password": "other-pass9"},
    )
    assert res.status_code == 403

    asha = db.scalar(select(Customer).where(Customer.mobile_no == "9000000001"))
    url = f"/api/v1/admin/customers/{asha.id}"
    assert client.delete(url, headers=admin_headers).status_code == 403
    assert client.post(f"{url}/password-reset", headers=admin_headers).status_code == 403
    update = {"name": asha.name, "connection_type": "prepaid", "is_active": False}
    assert client.put(url, headers=admin_headers, json=update).status_code == 403
    res = client.put(
        "/api/v1/admin/me",
        headers=admin_headers,
        json={"username": "someone", "current_password": "admin-pass1"},
    )
    assert res.status_code == 403

    before = db.query(Notification).count()
    client.post("/api/v1/auth/forgot-password", json={"email": "asha@example.com"})
    assert db.query(Notification).count() == before  # no reset link for demo accounts


def test_seeded_demo_has_usage_renewal_and_reminder_cases(db):
    from app.seed import seed_demo

    seed_demo(db)
    result = lifecycle.run(db)
    assert (result.renewed, result.reminders) == (1, 1)
    from app.models import UsageEvent

    assert db.query(UsageEvent).count() > 20


# ---------- single-container hosting ----------


def test_api_serves_the_web_app_when_static_dir_is_set(tmp_path, monkeypatch, db):
    from fastapi.testclient import TestClient

    from app.db.session import get_db
    from app.main import create_app

    (tmp_path / "index.html").write_text("<app-root></app-root>")
    (tmp_path / "main-ABC123.js").write_text("console.log(1)")
    monkeypatch.setenv("STATIC_DIR", str(tmp_path))
    get_settings.cache_clear()
    try:
        app = create_app()
    finally:
        get_settings.cache_clear()
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as c:
        assert c.get("/").text == "<app-root></app-root>"
        assert c.get("/plans/prepaid").text == "<app-root></app-root>"  # client-side route
        js = c.get("/main-ABC123.js")
        assert js.text == "console.log(1)" and "immutable" in js.headers["cache-control"]
        assert c.get("/../../etc/passwd").text == "<app-root></app-root>"
        assert c.get("/api/v1/plans").status_code == 200
        assert c.get("/api/v1/nope").status_code == 404
        assert c.get("/health").json() == {"status": "ok"}
        assert c.get("/").headers["x-frame-options"] == "DENY"
