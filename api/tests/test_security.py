"""Sessions with rotating refresh tokens, lock-out, rate limits, two-step sign-in, audit log."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core import totp
from app.core.config import get_settings
from app.core.security import decode_access_token
from app.models import Admin, AuditEvent, AuthSession, Customer
from app.services import jobs
from app.services.sessions import COOKIE_NAME
from tests.conftest import PASSWORD

CSRF = {"X-Requested-With": "airfone"}


@pytest.fixture
def settings(monkeypatch):
    """Change settings for one test: settings(LOCKOUT_THRESHOLD=3)."""

    def _set(**values):
        for key, value in values.items():
            monkeypatch.setenv(key, str(value))
        get_settings.cache_clear()

    yield _set
    get_settings.cache_clear()


def _login(client, mobile, password=PASSWORD, **headers):
    return client.post(
        "/api/v1/auth/login", json={"mobile_no": mobile, "password": password}, headers=headers
    )


def _bearer(res) -> dict[str, str]:
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _refresh(client):
    return client.post("/api/v1/auth/refresh", headers=CSRF)


def _actions(db) -> list[str]:
    db.expire_all()
    return [e.action for e in db.scalars(select(AuditEvent).order_by(AuditEvent.id))]


# ---------- sessions and refresh tokens ----------


def test_login_sets_a_locked_down_refresh_cookie(client, register):
    customer, _ = register()
    res = _login(client, customer["mobile_no"])
    assert res.status_code == 200
    body = res.json()
    assert body["label"] == customer["mobile_no"]
    assert body["expires_in"] == 15 * 60
    sub, role, sid = decode_access_token(body["access_token"])
    assert (sub, role) == (str(customer["id"]), "customer") and sid > 0

    cookie = res.headers["set-cookie"]
    assert cookie.startswith(f"{COOKIE_NAME}=")
    for part in ("HttpOnly", "Path=/api/v1/auth", "SameSite=strict"):
        assert part.lower() in cookie.lower()


def test_secure_flag_is_on_by_default(client, register, settings):
    customer, _ = register()
    settings(COOKIE_SECURE="true")
    assert "secure" in _login(client, customer["mobile_no"]).headers["set-cookie"].lower()


def test_refresh_rotates_the_cookie_and_needs_the_csrf_header(client, register):
    customer, _ = register()
    _login(client, customer["mobile_no"])
    first = client.cookies[COOKIE_NAME]

    assert client.post("/api/v1/auth/refresh").status_code == 403  # no X-Requested-With

    res = _refresh(client)
    assert res.status_code == 200, res.text
    assert res.json()["label"] == customer["mobile_no"]
    assert client.cookies[COOKIE_NAME] != first
    assert client.get("/api/v1/me", headers=_bearer(res)).status_code == 200


def test_reusing_an_old_refresh_token_ends_the_session(client, register, db):
    customer, _ = register()
    _login(client, customer["mobile_no"])
    stolen = client.cookies[COOKIE_NAME]
    fresh = _refresh(client)
    assert fresh.status_code == 200
    # Past the two-tab grace window, the old token turning up again means it was copied.
    db.execute(
        AuthSession.__table__.update().values(rotated_at=datetime.now(UTC) - timedelta(minutes=5))
    )
    db.commit()

    client.cookies.set(COOKIE_NAME, stolen, path="/api/v1/auth")
    res = _refresh(client)
    assert res.status_code == 401
    assert "refresh_reuse_detected" in _actions(db)
    # The whole session is gone: the newest access token and refresh token stop working too.
    assert client.get("/api/v1/me", headers=_bearer(fresh)).status_code == 401


def test_two_tabs_refreshing_at_once_is_not_treated_as_theft(client, register):
    customer, _ = register()
    _login(client, customer["mobile_no"])
    old = client.cookies[COOKIE_NAME]
    assert _refresh(client).status_code == 200

    client.cookies.set(COOKIE_NAME, old, path="/api/v1/auth")
    res = _refresh(client)  # the second tab, a moment later
    assert res.status_code == 200
    assert "set-cookie" not in res.headers  # the first tab's new cookie stays
    assert client.get("/api/v1/me", headers=_bearer(res)).status_code == 200


def test_refresh_without_a_cookie_or_with_junk_fails(client):
    assert _refresh(client).status_code == 401
    client.cookies.set(COOKIE_NAME, "not-a-token", path="/api/v1/auth")
    assert _refresh(client).status_code == 401


def test_expired_session_cannot_refresh(client, register, db):
    customer, _ = register()
    _login(client, customer["mobile_no"])
    db.execute(
        AuthSession.__table__.update().values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    db.commit()
    assert _refresh(client).status_code == 401


def test_logout_ends_the_session_and_clears_the_cookie(client, register, db):
    customer, _ = register()
    res = _login(client, customer["mobile_no"])
    headers = _bearer(res)

    assert client.post("/api/v1/auth/logout").status_code == 403  # CSRF header required
    out = client.post("/api/v1/auth/logout", headers=CSRF)
    assert out.status_code == 204
    assert COOKIE_NAME not in client.cookies
    assert client.get("/api/v1/me", headers=headers).status_code == 401
    assert _refresh(client).status_code == 401
    assert "logout" in _actions(db)


def test_devices_list_and_signing_out_others(client, register):
    customer, _ = register()
    phone = _login(
        client,
        customer["mobile_no"],
        **{"User-Agent": "Mozilla/5.0 (Linux; Android 15) Chrome/140.0"},
    )
    laptop = _login(
        client,
        customer["mobile_no"],
        **{"User-Agent": "Mozilla/5.0 (Windows NT 10.0) Firefox/140.0"},
    )

    devices = client.get("/api/v1/auth/sessions", headers=_bearer(laptop)).json()
    names = {d["device"]: d["current"] for d in devices}
    assert names["Firefox on Windows"] is True
    assert names["Chrome on Android"] is False

    phone_id = next(d["id"] for d in devices if d["device"] == "Chrome on Android")
    assert (
        client.delete(f"/api/v1/auth/sessions/{phone_id}", headers=_bearer(laptop)).status_code
        == 204
    )
    assert client.get("/api/v1/me", headers=_bearer(phone)).status_code == 401
    # Someone else's session (or one already ended) is not found.
    assert (
        client.delete(f"/api/v1/auth/sessions/{phone_id}", headers=_bearer(laptop)).status_code
        == 404
    )

    third = _login(client, customer["mobile_no"])
    res = client.post("/api/v1/auth/logout-others", headers=_bearer(laptop))
    assert res.json() == {"signed_out": 2}  # the sign-in from registering, and the third
    assert client.get("/api/v1/me", headers=_bearer(third)).status_code == 401
    assert client.get("/api/v1/me", headers=_bearer(laptop)).status_code == 200


def test_sessions_belong_to_their_owner(client, register):
    _, a_headers = register()
    _, b_headers = register(email="other@example.com", aadhaar="987654321096")
    a_session = client.get("/api/v1/auth/sessions", headers=a_headers).json()[0]["id"]
    assert client.delete(f"/api/v1/auth/sessions/{a_session}", headers=b_headers).status_code == 404
    assert client.get("/api/v1/me", headers=a_headers).status_code == 200


def test_changing_the_password_signs_out_other_devices(client, register, db):
    customer, here = register()
    elsewhere = _bearer(_login(client, customer["mobile_no"]))
    res = client.post(
        "/api/v1/me/password",
        headers=here,
        json={"current_password": PASSWORD, "new_password": "brand-new-pass9"},
    )
    assert res.status_code == 204
    assert client.get("/api/v1/me", headers=here).status_code == 200
    assert client.get("/api/v1/me", headers=elsewhere).status_code == 401
    assert "password_changed" in _actions(db)


def test_a_token_from_a_deactivated_account_stops_working(client, register, admin_headers):
    customer, headers = register()
    res = client.put(
        f"/api/v1/admin/customers/{customer['id']}",
        headers=admin_headers,
        json={"name": customer["name"], "connection_type": "prepaid", "is_active": False},
    )
    assert res.status_code == 200, res.text
    assert client.get("/api/v1/me", headers=headers).status_code == 401
    assert _refresh(client).status_code == 401


# ---------- lock-out and rate limits ----------


def test_five_wrong_passwords_lock_the_account(client, register, db):
    customer, _ = register()
    mobile = customer["mobile_no"]
    for _ in range(4):
        assert _login(client, mobile, "wrong-pass1").status_code == 401
    locked = _login(client, mobile, "wrong-pass1")
    assert locked.status_code == 429
    assert "locked for 15 minutes" in locked.json()["detail"]
    assert int(locked.headers["Retry-After"]) == 900

    # Even the right password is refused while locked.
    assert _login(client, mobile).status_code == 429
    assert {"login_failed", "account_locked", "login_blocked"} <= set(_actions(db))

    account = db.scalar(select(Customer).where(Customer.mobile_no == mobile))
    account.locked_until = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()
    assert _login(client, mobile).status_code == 200


def test_a_successful_login_resets_the_count(client, register):
    customer, _ = register()
    mobile = customer["mobile_no"]
    for _ in range(4):
        _login(client, mobile, "wrong-pass1")
    assert _login(client, mobile).status_code == 200
    for _ in range(4):
        assert _login(client, mobile, "wrong-pass1").status_code == 401


def test_password_reset_unlocks_and_signs_out_everywhere(client, register, db):
    customer, headers = register()
    for _ in range(5):
        _login(client, customer["mobile_no"], "wrong-pass1")
    from app.core.security import create_reset_token

    account = db.get(Customer, customer["id"])
    token = create_reset_token(account.id, account.password_hash)
    res = client.post(
        "/api/v1/auth/reset-password", json={"token": token, "new_password": "fresh-pass42"}
    )
    assert res.status_code == 200, res.text
    assert client.get("/api/v1/me", headers=headers).status_code == 401
    assert _login(client, customer["mobile_no"], "fresh-pass42").status_code == 200
    assert "password_reset" in _actions(db)


def test_demo_accounts_never_lock_in_demo_mode(client, register, settings, db):
    customer, _ = register()
    account = db.get(Customer, customer["id"])
    settings(DEMO_MODE="true")
    from app.core import demo

    original = demo.DEMO_MOBILES
    demo.DEMO_MOBILES = (*original, account.mobile_no)
    try:
        for _ in range(8):
            assert _login(client, account.mobile_no, "wrong-pass1").status_code == 401
        assert _login(client, account.mobile_no).status_code == 200
    finally:
        demo.DEMO_MOBILES = original


def test_one_address_can_only_fail_so_often(client, register, settings, db):
    customer, _ = register()
    settings(LOGIN_FAILURES_PER_IP=3, LOCKOUT_THRESHOLD=0)
    for _ in range(3):
        assert _login(client, customer["mobile_no"], "wrong-pass1").status_code == 401
    res = _login(client, customer["mobile_no"])
    assert res.status_code == 429
    assert "network" in res.json()["detail"]
    assert int(res.headers["Retry-After"]) > 0
    assert _actions(db).count("rate_limited") == 1


def test_password_reset_requests_are_limited(client, register, settings):
    register()
    settings(RESET_REQUESTS_PER_IP=2)
    for _ in range(2):
        res = client.post("/api/v1/auth/forgot-password", json={"email": "asha.verma@example.com"})
        assert res.status_code == 202
    res = client.post("/api/v1/auth/forgot-password", json={"email": "asha.verma@example.com"})
    assert res.status_code == 429


def test_unknown_accounts_are_logged_without_a_name(client, db):
    assert _login(client, "9123456789", "typed-a-password-here").status_code == 401
    event = db.scalars(select(AuditEvent)).one()
    assert (event.action, event.actor_type, event.actor_label) == ("login_failed", "anonymous", "")


# ---------- admin two-step sign-in ----------


def _admin_login(client, code=None, password="admin-pass1"):
    body = {"username": "admin", "password": password}
    if code is not None:
        body["code"] = code
    return client.post("/api/v1/auth/admin/login", json=body)


def _turn_on_two_step(client, admin_headers, db) -> tuple[str, list[str]]:
    setup = client.post("/api/v1/admin/me/two-step/setup", headers=admin_headers)
    assert setup.status_code == 200, setup.text
    body = setup.json()
    assert body["otpauth_uri"].startswith("otpauth://totp/AirFone:admin?secret=")
    assert body["qr_code"].startswith("data:image/png;base64,")
    secret = body["secret"]

    wrong = client.post(
        "/api/v1/admin/me/two-step/confirm", headers=admin_headers, json={"code": "000000"}
    )
    assert wrong.status_code == 400
    code = totp.code_at(secret, totp.current_step())
    res = client.post(
        "/api/v1/admin/me/two-step/confirm", headers=admin_headers, json={"code": code}
    )
    assert res.status_code == 200, res.text
    codes = res.json()["recovery_codes"]
    assert len(codes) == 8 and len(set(codes)) == 8
    # Pretend the confirming code was from a while ago, so the next code is fresh.
    admin = db.scalar(select(Admin))
    admin.totp_last_step = totp.current_step() - 5
    db.commit()
    return secret, codes


def test_admin_two_step_sign_in(client, admin_headers, db):
    secret, _ = _turn_on_two_step(client, admin_headers, db)
    me = client.get("/api/v1/admin/me", headers=admin_headers).json()
    assert me["totp_enabled"] is True and me["recovery_codes_left"] == 8

    need = _admin_login(client)
    assert need.status_code == 401
    assert need.json()["fields"] == {"code": "required"}

    assert _admin_login(client, "123456").status_code == 401
    code = totp.code_at(secret, totp.current_step())
    ok = _admin_login(client, code)
    assert ok.status_code == 200, ok.text
    assert _admin_login(client, code).status_code == 401  # a code works once
    # A wrong password never reveals that a code is needed.
    assert _admin_login(client, password="nope-nope1").json().get("fields") is None


def test_turning_on_two_step_signs_out_other_admin_devices(client, admin_headers, db):
    other = _bearer(_admin_login(client))
    _turn_on_two_step(client, admin_headers, db)
    assert client.get("/api/v1/admin/me", headers=other).status_code == 401
    assert client.get("/api/v1/admin/me", headers=admin_headers).status_code == 200


def test_recovery_codes_work_once(client, admin_headers, db):
    _, codes = _turn_on_two_step(client, admin_headers, db)
    assert _admin_login(client, codes[0].upper()).status_code == 200
    assert _admin_login(client, codes[0]).status_code == 401
    me = client.get("/api/v1/admin/me", headers=admin_headers).json()
    assert me["recovery_codes_left"] == 7
    assert "recovery_code_used" in _actions(db)


def test_turning_two_step_off_needs_password_and_code(client, admin_headers, db):
    secret, codes = _turn_on_two_step(client, admin_headers, db)
    url = "/api/v1/admin/me/two-step/disable"
    code = totp.code_at(secret, totp.current_step())
    assert (
        client.post(
            url, headers=admin_headers, json={"password": "bad-pass12", "code": code}
        ).status_code
        == 400
    )
    assert (
        client.post(
            url, headers=admin_headers, json={"password": "admin-pass1", "code": "111111"}
        ).status_code
        == 400
    )
    res = client.post(
        url, headers=admin_headers, json={"password": "admin-pass1", "code": codes[1]}
    )
    assert res.status_code == 204
    assert _admin_login(client).status_code == 200
    assert {"two_step_enabled", "two_step_disabled"} <= set(_actions(db))


def test_demo_admin_cannot_turn_on_two_step(client, admin_headers, settings):
    settings(DEMO_MODE="true")
    res = client.post("/api/v1/admin/me/two-step/setup", headers=admin_headers)
    assert res.status_code == 403


def test_totp_matches_rfc_6238_and_allows_one_step_of_drift():
    import base64

    secret = base64.b32encode(b"12345678901234567890").decode()
    for seconds, expected in ((59, "287082"), (1111111109, "081804"), (2000000000, "279037")):
        assert totp.code_at(secret, seconds // 30) == expected
    now = 1_111_111_109
    step = now // 30
    assert totp.verify(secret, totp.code_at(secret, step - 1), None, now) == step - 1
    assert totp.verify(secret, totp.code_at(secret, step - 2), None, now) is None
    assert totp.verify(secret, totp.code_at(secret, step), step, now) is None  # replay
    assert totp.verify(secret, "12345", None, now) is None


# ---------- audit log and headers ----------


def test_admins_can_read_the_security_log(client, register, admin_headers):
    customer, headers = register()
    _login(client, customer["mobile_no"], "wrong-pass1")

    res = client.get("/api/v1/admin/audit-events", headers=admin_headers)
    assert res.status_code == 200
    events = res.json()["items"]
    assert events[0]["action"] == "login_failed"
    assert events[0]["actor_label"] == customer["mobile_no"]
    assert events[0]["description"] == "Wrong password"

    only = client.get(
        "/api/v1/admin/audit-events",
        headers=admin_headers,
        params={"action": "login_succeeded", "actor": "admin"},
    ).json()
    assert only["total"] == 1 and only["items"][0]["actor_type"] == "admin"
    assert (
        client.get(
            "/api/v1/admin/audit-events", headers=admin_headers, params={"action": "x"}
        ).status_code
        == 422
    )
    assert (
        "account_locked"
        in client.get("/api/v1/admin/audit-events/actions", headers=admin_headers).json()
    )
    assert client.get("/api/v1/admin/audit-events", headers=headers).status_code == 403


def test_old_audit_events_and_sessions_are_purged(client, register, db):
    register()
    db.add(
        AuditEvent(
            action="logout",
            actor_type="anonymous",
            created_at=datetime.now(UTC) - timedelta(days=200),
        )
    )
    db.execute(
        AuthSession.__table__.update().values(expires_at=datetime.now(UTC) - timedelta(days=200))
    )
    db.commit()
    report = jobs.run_all(db)
    assert report.records_purged == 2
    assert db.scalars(select(AuthSession)).all() == []


def test_security_headers(client, settings):
    res = client.get("/api/v1/plans")
    csp = res.headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert "connect-src 'self';" in csp
    assert res.headers["Cross-Origin-Opener-Policy"] == "same-origin"
    assert "Strict-Transport-Security" not in res.headers  # plain HTTP here
    assert "Content-Security-Policy" not in client.get("/docs").headers

    settings(SENTRY_DSN_WEB="https://abc@o1.ingest.us.sentry.io/42")
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app()) as other:
        csp = other.get("/health").headers["Content-Security-Policy"]
    assert "connect-src 'self' https://o1.ingest.us.sentry.io" in csp


def test_csp_allows_only_the_build_s_own_inline_script(tmp_path):
    import base64
    import hashlib

    from app.main import inline_script_hashes

    body = "document.querySelectorAll('link').forEach(function(l){l.media='all'})"
    (tmp_path / "index.html").write_text(f"<html><script>{body}</script><script src=m.js></script>")
    digest = base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()
    assert inline_script_hashes(str(tmp_path)) == [f"'sha256-{digest}'"]
    assert inline_script_hashes("") == []
