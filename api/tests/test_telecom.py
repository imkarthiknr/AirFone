"""Data add-ons, family plans and usage history."""

from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.models import AddonPurchase, Bill, Customer, FamilyMember, Notification, UsageEvent
from app.services import lifecycle, usage
from tests.conftest import GOOD_CARD


@pytest.fixture
def demo_mode(monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _plan(client, category: str, name: str) -> dict:
    plans = client.get("/api/v1/plans", params={"category": category}).json()
    return next(p for p in plans if p["name"] == name)


def _recharge(client, headers, category: str, name: str, **extra) -> dict:
    res = client.post(
        "/api/v1/me/recharges",
        headers=headers,
        json={"plan_id": _plan(client, category, name)["id"], "card": GOOD_CARD, **extra},
    )
    assert res.status_code == 201, res.text
    return res.json()


def _use(client, headers, kind: str, amount: int):
    res = client.post("/api/v1/me/usage", headers=headers, json={"kind": kind, "amount": amount})
    assert res.status_code == 201, res.text
    return res.json()


def _meter(body: dict, period: str) -> dict:
    return next(m for m in body["meters"] if m["kind"] == "data" and m["period"] == period)


def _postpaid(register, n: int):
    return register(connection_type="postpaid", email=f"person{n}@example.com")


# ---------- add-ons ----------


def test_addon_catalogue_and_purchase(client, register, db):
    _, headers = register()
    body = client.get("/api/v1/me/addons", headers=headers).json()
    assert [p["price"] for p in body["packs"]] == [19, 61, 121, 301]
    assert body["can_top_up"] is False  # no pack yet
    one_gb = body["packs"][0]["id"]
    res = client.post(
        "/api/v1/me/addons", headers=headers, json={"addon_id": one_gb, "card": GOOD_CARD}
    )
    assert res.status_code == 409

    _recharge(client, headers, "prepaid", "Value 298")
    assert client.get("/api/v1/me/addons", headers=headers).json()["can_top_up"] is True
    declined = GOOD_CARD | {"number": "4000000000000002"}
    res = client.post(
        "/api/v1/me/addons", headers=headers, json={"addon_id": one_gb, "card": declined}
    )
    assert res.status_code == 402
    assert db.query(AddonPurchase).count() == 0

    res = client.post(
        "/api/v1/me/addons", headers=headers, json={"addon_id": one_gb, "card": GOOD_CARD}
    )
    assert res.status_code == 201, res.text
    bought = res.json()
    assert bought["invoice_no"].startswith("ADD") and bought["amount"] == 19
    assert (
        client.get("/api/v1/me/addons", headers=headers).json()["purchases"][0]["id"]
        == (bought["id"])
    )
    assert db.scalars(select(Notification.subject)).all()[-1].startswith("Add-on added")

    res = client.post(
        "/api/v1/me/addons", headers=headers, json={"addon_id": 9999, "card": GOOD_CARD}
    )
    assert res.status_code == 404


def test_capped_broadband_can_take_an_addon(client, register):
    _, headers = register(connection_type="broadband", email="fiber@example.com")
    _recharge(client, headers, "broadband", "Fiber Basic")
    # 500GB/month is a set amount, so a fiber pack can take an add-on too.
    assert client.get("/api/v1/me/addons", headers=headers).json()["can_top_up"] is True


def test_addon_data_is_used_only_after_the_pack_runs_out(client, register, demo_mode, db):
    _, headers = register()
    _recharge(client, headers, "prepaid", "Value 298")  # 2GB/day = 2048 MB
    one_gb = client.get("/api/v1/me/addons", headers=headers).json()["packs"][0]["id"]
    client.post("/api/v1/me/addons", headers=headers, json={"addon_id": one_gb, "card": GOOD_CARD})

    body = _use(client, headers, "data", 1000)
    assert _meter(body, "addon")["used"] == 0
    assert _meter(body, "today")["used"] == 1000

    body = _use(client, headers, "data", 1548)  # 1048 left today, 500 from the add-on
    assert _meter(body, "today")["used"] == 2048
    assert (_meter(body, "addon")["used"], _meter(body, "addon")["limit"]) == (500, 1024)
    assert "You've used all of today's data" in body["alerts"]
    full = db.scalars(
        select(Notification.body).where(Notification.subject == "You've used all of today's data")
    ).first()
    assert "add-on data (524 MB left) is in use" in full

    body = _use(client, headers, "data", 800)  # 524 more from the add-on, 276 over
    assert _meter(body, "addon")["used"] == 1024
    assert "You've used all of your add-on data" in body["alerts"]
    assert db.query(UsageEvent).filter(UsageEvent.addon_amount > 0).count() == 2


# ---------- family plans ----------


def test_family_plan_invite_accept_share_and_leave(client, register, demo_mode, db):
    owner, owner_h = _postpaid(register, 1)
    member, member_h = _postpaid(register, 2)
    _recharge(client, member_h, "postpaid", "Postpaid 300", auto_renew=True)

    # An ordinary plan can't be shared.
    _recharge(client, owner_h, "postpaid", "Postpaid 400")
    res = client.post(
        "/api/v1/me/family/invites", headers=owner_h, json={"mobile_no": member["mobile_no"]}
    )
    assert res.status_code == 409

    family = _recharge(client, owner_h, "postpaid", "Family 699")
    assert _plan(client, "postpaid", "Family 699")["family_members"] == 2
    res = client.post(
        "/api/v1/me/family/invites", headers=owner_h, json={"mobile_no": member["mobile_no"]}
    )
    assert res.status_code == 201, res.text
    view = res.json()
    assert view["role"] == "owner" and view["slots"] == 2
    assert [m["status"] for m in view["members"]] == ["owner", "invited"]

    invite = client.get("/api/v1/me/family", headers=member_h).json()
    assert (invite["role"], invite["owner_name"]) == ("invited", owner["name"])
    assert client.get("/api/v1/me", headers=member_h).json()["family_role"] == "invited"

    res = client.post("/api/v1/me/family/answer", headers=member_h, json={"accept": True})
    assert res.status_code == 200 and res.json()["role"] == "member"
    me = client.get("/api/v1/me", headers=member_h).json()
    assert me["active_bill"]["id"] == family["id"]
    assert me["shared_by"] == owner["name"]
    assert me["customer"]["auto_renew"] is False  # the owner pays now

    # The member's usage goes on the owner's pack and shows per person.
    _use(client, member_h, "data", 300)
    _use(client, owner_h, "data", 200)
    usage_view = client.get("/api/v1/me/usage", headers=member_h).json()
    assert usage_view["bill"]["id"] == family["id"]
    assert _meter(usage_view, "pack")["used"] == 500
    people = {
        m["mobile_no"]: m["data_used_mb"]
        for m in client.get("/api/v1/me/family", headers=owner_h).json()["members"]
    }
    assert people == {owner["mobile_no"]: 200, member["mobile_no"]: 300}

    # A member doesn't recharge or renew their own number while sharing.
    res = client.post(
        "/api/v1/me/recharges",
        headers=member_h,
        json={"plan_id": _plan(client, "postpaid", "Postpaid 300")["id"], "card": GOOD_CARD},
    )
    assert res.status_code == 409
    res = client.put("/api/v1/me/auto-renew", headers=member_h, json={"enabled": True})
    assert res.status_code == 409

    res = client.delete("/api/v1/me/family", headers=member_h)
    assert res.status_code == 200 and res.json()["role"] == "none"
    me = client.get("/api/v1/me", headers=member_h).json()
    assert me["shared_by"] is None and me["active_bill"]["plan_name"] == "Postpaid 300"
    assert db.query(FamilyMember).count() == 0


def test_family_invite_rules(client, register, db):
    owner, owner_h = _postpaid(register, 1)
    _recharge(client, owner_h, "postpaid", "Family 699")  # room for 2
    prepaid, _ = register(email="prepaid@example.com")
    a, _ = _postpaid(register, 2)
    b, _ = _postpaid(register, 3)
    c, _ = _postpaid(register, 4)

    def invite(mobile):
        return client.post("/api/v1/me/family/invites", headers=owner_h, json={"mobile_no": mobile})

    assert invite(owner["mobile_no"]).status_code == 422  # yourself
    refused = invite(prepaid["mobile_no"])
    assert refused.status_code == 422  # prepaid numbers can't join
    assert invite("9876543210").json()["detail"] == refused.json()["detail"]  # same message
    assert invite(a["mobile_no"]).status_code == 201
    assert invite(a["mobile_no"]).status_code == 422  # already invited
    assert invite(b["mobile_no"]).status_code == 201
    assert invite(c["mobile_no"]).status_code == 409  # plan is full

    # Withdraw an invite, then the slot is free again.
    res = client.delete(f"/api/v1/me/family/members/{b['id']}", headers=owner_h)
    assert res.status_code == 200
    assert invite(c["mobile_no"]).status_code == 201
    assert client.delete("/api/v1/me/family/members/999999", headers=owner_h).status_code == 404


def test_declining_and_removal_and_member_cannot_own(client, register, demo_mode, db):
    owner, owner_h = _postpaid(register, 1)
    member, member_h = _postpaid(register, 2)
    _recharge(client, owner_h, "postpaid", "Family 999")
    client.post(
        "/api/v1/me/family/invites", headers=owner_h, json={"mobile_no": member["mobile_no"]}
    )
    res = client.post("/api/v1/me/family/answer", headers=member_h, json={"accept": False})
    assert res.json()["role"] == "none"
    assert (
        client.post("/api/v1/me/family/answer", headers=member_h, json={"accept": True}).status_code
        == 404
    )

    client.post(
        "/api/v1/me/family/invites", headers=owner_h, json={"mobile_no": member["mobile_no"]}
    )
    client.post("/api/v1/me/family/answer", headers=member_h, json={"accept": True})
    # A member can't start a family of their own.
    res = client.post(
        "/api/v1/me/family/invites", headers=member_h, json={"mobile_no": owner["mobile_no"]}
    )
    assert res.status_code == 409

    client.delete(f"/api/v1/me/family/members/{member['id']}", headers=owner_h)
    assert client.get("/api/v1/me/family", headers=member_h).json()["role"] == "none"
    removed = db.scalars(
        select(Notification.subject).where(Notification.customer_id == member["id"])
    ).all()
    assert any("left" in s and owner["name"] in s for s in removed)


def test_deactivating_a_customer_ends_their_family_links(client, register, admin_headers, db):
    owner, owner_h = _postpaid(register, 1)
    member, member_h = _postpaid(register, 2)
    _recharge(client, owner_h, "postpaid", "Family 699")
    client.post(
        "/api/v1/me/family/invites", headers=owner_h, json={"mobile_no": member["mobile_no"]}
    )
    client.post("/api/v1/me/family/answer", headers=member_h, json={"accept": True})
    res = client.put(
        f"/api/v1/admin/customers/{owner['id']}",
        headers=admin_headers,
        json={"name": owner["name"], "connection_type": "postpaid", "is_active": False},
    )
    assert res.status_code == 200, res.text
    assert db.query(FamilyMember).count() == 0


def test_lifecycle_skips_members_sharing_a_pack(client, register, db):
    _, owner_h = _postpaid(register, 1)
    member, member_h = _postpaid(register, 2)
    _recharge(client, member_h, "postpaid", "Postpaid 300")
    _recharge(client, owner_h, "postpaid", "Family 699")
    client.post(
        "/api/v1/me/family/invites", headers=owner_h, json={"mobile_no": member["mobile_no"]}
    )
    client.post("/api/v1/me/family/answer", headers=member_h, json={"accept": True})
    # The member's own pack is about to run out: no reminder while they share.
    own = db.scalar(
        select(Bill).where(Bill.customer_id == member["id"], Bill.plan_name == "Postpaid 300")
    )
    own.end_date = date.today() + timedelta(days=1)
    db.commit()
    lifecycle.run(db)
    assert not db.scalars(
        select(Notification).where(
            Notification.customer_id == member["id"], Notification.subject.contains("expires")
        )
    ).all()


# ---------- usage history ----------


def test_usage_history_is_daily_and_zero_filled(client, register, demo_mode, db):
    _, headers = register()
    _recharge(client, headers, "prepaid", "Value 298")
    _use(client, headers, "data", 700)
    _use(client, headers, "calls", 12)
    me = db.scalar(select(Customer))
    bill = db.scalar(select(Bill))
    db.add(
        UsageEvent(
            bill_id=bill.id,
            customer_id=me.id,
            kind="sms",
            amount=4,
            used_on=date.today() - timedelta(days=3),
        )
    )
    db.commit()

    days = client.get("/api/v1/me/usage/history", headers=headers).json()["days"]
    assert len(days) == 30
    assert days[-1]["day"] == date.today().isoformat()
    assert (days[-1]["data_mb"], days[-1]["call_min"], days[-1]["sms"]) == (700, 12, 0)
    assert days[-4]["sms"] == 4
    assert sum(d["data_mb"] for d in days[:-1]) == 0

    week = client.get("/api/v1/me/usage/history", headers=headers, params={"days": 7}).json()
    assert len(week["days"]) == 7
    res = client.get("/api/v1/me/usage/history", headers=headers, params={"days": 365})
    assert res.status_code == 422


def test_seeded_demo_family_and_history(db):
    from app.seed import seed_demo

    seed_demo(db)
    kavya = db.scalar(select(Customer).where(Customer.mobile_no == "9000000005"))
    arjun = db.scalar(select(Customer).where(Customer.mobile_no == "9000000006"))
    link = db.scalar(select(FamilyMember))
    assert (link.owner_id, link.member_id) == (kavya.id, arjun.id)
    days = usage.history(db, arjun, 30)
    assert all(d["data_mb"] > 0 for d in days)  # his own pack, then Kavya's
    assert db.query(AddonPurchase).count() == 1
    # Arjun shares Kavya's pack, so his own expired pack sends him no reminders.
    lifecycle.run(db)
    assert not db.scalars(select(Notification).where(Notification.customer_id == arjun.id)).all()
