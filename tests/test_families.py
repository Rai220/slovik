"""Every boundary is exercised in both directions, including the installation owner's own account."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from urllib.parse import urlsplit

import pytest
import time_machine
from conftest import API, WHEEL
from django.contrib.auth.hashers import make_password
from django.core.management import call_command
from django.db import connections
from django.utils import timezone

from trainer.models import (
    AccessCode,
    AgentKey,
    Assignment,
    Attempt,
    Child,
    Device,
    Entry,
    Family,
    FamilyInvite,
)
from trainer.security import code_text, parent_digest

pytestmark = pytest.mark.django_db


def invite(owner):
    return owner.post("family-invites", {"note": "Отдельная семья"})


def activate(code, raw=None):
    key = raw or code_text(24)
    data = API().post("family-invites/activate", {"invite": code, "key": key, "device": "test"})
    return API(data["token"]), key


def test_invites_by_installation_owner_only_and_no_time_limit(parent):
    owner = parent
    anonymous = API()
    first = invite(owner)
    assert urlsplit(first["link"]).fragment == "join=" + first["code"]
    assert not urlsplit(first["link"]).query
    assert first["code"] not in str(owner.get("family-invites"))
    assert owner.get(f"family-invites/{first['id']}/link") == first
    assert Family.objects.count() == 2
    assert not owner.get("children")
    anonymous.post("family-invites", {}, 401)
    anonymous.post("family-invites/activate", {"invite": "invalid", "key": code_text(24)}, 401)
    anonymous.post("login", {"role": "parent", "code": first["code"]}, 401)
    with time_machine.travel(timezone.now() + timedelta(days=1200), tick=False):
        second, key = activate(first["code"].lower())
        assert not second.get("children") and not second.get("catalogue")
        assert not second.get("parent/state")["can_invite"]
        assert not FamilyInvite.objects.exists()
        anonymous.post("family-invites/activate", {"invite": first["code"], "key": code_text(24)}, 401)
        other_session = API(anonymous.post("login", {"role": "parent", "code": key.lower()})["token"])
        assert other_session.get("me")["role"] == "parent"
        second.get("family-invites", 403)
        second.post("family-invites", {}, 403)
        second.post("logout")
        assert other_session.get("children") == []
        assert key not in str(Family.objects.values())
    assert owner.get("family-invites") == []
    owner.get(f"family-invites/{first['id']}/link", 404)
    owner.post(f"family-invites/{first['id']}/cancel", {}, 404)
    assert Family.objects.count() == 2
    assert owner.get("parent/state")["can_invite"]


def test_cancel_works_only_before_acceptance(parent):
    p = parent
    a = invite(p)
    b = invite(p)
    assert len(p.get("family-invites")) == 2
    p.post(f"family-invites/{a['id']}/cancel")
    API().post("family-invites/activate", {"invite": a["code"], "key": code_text(24)}, 401)
    assert Family.objects.count() == 2
    other, _ = activate(b["code"])
    other.post(f"family-invites/{b['id']}/cancel", {}, 403)
    p.post(f"family-invites/{b['id']}/cancel", {}, 404)
    assert not other.get("children")


def test_legacy_parent_key_migrates_and_rotation_is_scoped(settings, tmp_path):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
    legacy = code_text(24)
    owner_record = Family.objects.create(id=1, password=make_password(legacy))
    owner = API(API().post("login", {"role": "parent", "code": legacy})["token"])
    owner_record.refresh_from_db()
    assert owner_record.key_digest == parent_digest(legacy)
    token = invite(owner)
    API().post("family-invites/activate", {"invite": token["code"], "key": legacy}, 401)
    other, key = activate(token["code"])
    call_command("setup_parent", output=str(tmp_path / "key.txt"), rotate=True)
    owner.get("me", 401)
    API().post("login", {"role": "parent", "code": legacy}, 401)
    assert other.get("me")["role"] == "parent"
    new = API(API().post("login", {"role": "parent", "code": key})["token"])
    assert not new.get("parent/state")["can_invite"]
    replacement = API(
        API().post("login", {"role": "parent", "code": (tmp_path / "key.txt").read_text().strip()})[
            "token"
        ]
    )
    assert replacement.get("parent/state")["can_invite"]


def test_full_tenant_separation(parent):
    p = parent
    other, _ = activate(invite(p)["code"])
    admins = [p, other]
    keys = []
    kids = []
    members = []
    devices = []
    articles = []
    drafts = []
    for i, adm in enumerate(admins):
        assert adm.get("children") == adm.get("catalogue") == adm.get("inbox") == []
        cid = adm.post("children", {"name": "Ира"}, key="same-key")["id"]
        kids.append(cid)
        pupil = adm.connect(cid)
        members.append(pupil)
        devices.append(pupil.get("me")["device_id"])
        assert Device.objects.get(pk=devices[-1]).family_id == Child.objects.get(pk=cid).family_id
        key = adm.post("keys", {"name": "Hermes", "child_ids": [cid], "read": True, "write": True})
        keys.append((key["id"], API(key["token"])))
        item = {**WHEEL, "example": "Example " + str(i)}
        body = {"child_ids": [cid], "items": [item], "set_name": "Test", "dry_run": False}
        assert keys[-1][1].post("words/batch", body, key="same-import")["created_entries"] == 1
        cat = adm.get("catalogue")
        assert len(cat) == 1 and cat[0]["example"] == item["example"]
        articles.append(cat[0]["id"])
        pupil.post("personal", {"items": [{"en": "draft"}]})
        inbox = adm.get("inbox")
        assert len(inbox) == 1
        drafts.append(inbox[0]["id"])
    assert len(set(articles)) == len(set(kids)) == 2
    for i, admin in enumerate(admins):
        dashboard = admin.get("parent/dashboard?view=progress")
        assert [r["child_id"] for r in dashboard["reports"]] == [kids[i]]
        admin.get(f"parent/dashboard?child_id={kids[1 - i]}", 404)
        pack = members[i].post("practice/pack")["pack"]
        assert pack["steps"][0]["example"] == "Example " + str(i)
        members[1 - i].post(
            "practice/sync",
            {"lesson_id": pack["lesson_id"], "packet": pack["packet"], "phase": "front", "events": []},
            404,
        )
        keys[i][1].post("practice/pack", status=403)
        keys[i][1].get("parent/dashboard", status=403)
    questions = [k.question() for k in members]
    for i in [0, 1]:
        j = 1 - i
        home, foreign = kids[i], kids[j]
        adm = admins[i]
        pupil = members[i]
        agent = keys[i][1]
        assert [kid["id"] for kid in adm.get("children")] == [home]
        assert [kid["id"] for kid in agent.get("children")] == [home]
        assert [row["child_id"] for row in adm.get("family?child_id=0")] == [home]
        assert [row["id"] for row in adm.get("keys")] == [keys[i][0]]
        assert all(row["child_id"] in (home, None) for row in adm.get("devices")["devices"])
        assert len(adm.get("catalogue")) == 1
        for api in [adm, agent]:
            for endpoint in ["words", "stats", "attempts", "difficult"]:
                api.get(f"{endpoint}?child_id={foreign}", 404)
            api.post(
                "assignments", {"entry_ids": [articles[j]], "child_ids": [home], "dry_run": False}, 404
            )
            api.post(
                "words/batch", {"items": [WHEEL], "child_ids": [home, foreign], "dry_run": False}, 403
            )
            api.post(
                "words/batch",
                {"items": [{**WHEEL, "draft_id": drafts[j]}], "child_ids": [home], "dry_run": False},
                422,
            )
        pupil.get(f"words?child_id={foreign}", 404)
        pupil.answer(questions[j], "wheel", status=404)
        pupil.post("family-invites", {}, 403)
        agent.post("family-invites", {}, 403)
        adm.post(f"entries/{articles[j]}", {**WHEEL, "ru": "изменение"}, 404)
        foreign_assignment = Assignment.objects.get(child_id=foreign)
        adm.post(f"assignments/{foreign_assignment.id}/active", {"active": False}, 404)
        adm.post(f"children/{foreign}/code", {}, 404)
        adm.get(f"children/{foreign}/code", 404)
        adm.post(f"children/{foreign}/code/revoke", {}, 404)
        adm.post(f"children/{foreign}/settings", {"name": "Другое"}, 404)
        adm.post(f"children/{foreign}/disable", {"active": False}, 404)
        adm.post(f"children/{foreign}/oral", {}, 404)
        adm.post(f"devices/{devices[j]}/revoke")
        adm.post(f"keys/{keys[j][0]}/revoke")
        adm.post(f"inbox/{drafts[j]}/resolve")
        adm.post(f"devices/{devices[j]}/push-test", {}, 404)
        adm.post(
            f"children/{home}/settings", {"name": "Ира", "adult": True, "activity_ids": [foreign]}, 422
        )
        assert len(admins[j].get("inbox")) == 1
        assert members[j].get("me")["home"]["id"] == foreign
        assert len(keys[j][1].get("children")) == 1
    assert AgentKey.objects.filter(revoked=True).count() == 0
    assert not Attempt.objects.exists()
    members[0].answer(questions[0], "wheel")
    assert other.get(f"stats?child_id={kids[1]}")["attempts"] == 0
    assert other.get(f"attempts?child_id={kids[1]}")["total"] == 0
    p.post(f"entries/{articles[0]}", {**WHEEL, "ru": "колесо машины"})
    assert other.get("catalogue")[0]["ru"] == "колесо"
    assert members[1].answer(questions[1], "wheel")["correct"]
    assert Entry.objects.count() == 2


def test_personal_word_cannot_inherit_private_metadata_across_families(family):
    p, a, _, x, _ = family
    p.add([a], [{**WHEEL, "example": "Private sentence", "answers": ["undisclosed"]}])
    other, _ = activate(invite(p)["code"])
    c = other.post("children", {"name": "Ира"})["id"]
    y = other.connect(c)
    y.post("personal", {"items": [WHEEL]})
    word = other.get(f"words?child_id={c}")["items"][0]
    assert not word["example"] and word["forms"]["word"] == ["wheel"]
    assert other.get("catalogue") == []
    other.add([c], [WHEEL])
    assert len(other.get("catalogue")) == 1 and Entry.objects.filter(scope=0).count() == 2
    assert x.next()["example"] == "Private sentence"


def test_child_code_replacement_revoke_and_discard_guard(family):
    p, a, b, x, y = family
    first = p.post(f"children/{b}/code")["code"]
    assert p.get("parent/state")["profiles"][1]["has_code"]
    assert p.get(f"children/{b}/code")["code"] == first
    y.get(f"children/{b}/code", 403)
    second = p.post(f"children/{b}/code")["code"]
    API().post("login", {"role": "child", "code": first}, 401)
    p.post(f"children/{b}/code/revoke")
    p.get(f"children/{b}/code", 404)
    API().post("login", {"role": "child", "code": second}, 401)
    assert y.get("me")["home"]["id"] == b
    assert not AccessCode.objects.exists()
    p.post(f"children/{b}/discard-empty", {"name": "Вика"}, 404)
    p.post(f"children/{b}/disable", {"active": False})
    p.post(f"children/{b}/discard-empty", {"name": "Вика"})
    assert p.get("devices")["disabled"] == []
    p.add([a], [WHEEL])
    p.post(f"children/{a}/disable", {"active": False})
    p.post(f"children/{a}/discard-empty", {"name": "Миша"}, 409)
    assert x.get("me", 401)
    assert Assignment.objects.count() == 1


@pytest.mark.parametrize("grant", ["child", "family"])
@pytest.mark.django_db(transaction=True)
def test_concurrent_code_consumption_is_one_time(parent, grant):
    if grant == "child":
        c = parent.post("children", {"name": "Саша"})["id"]
        data = {"role": "child", "code": parent.post(f"children/{c}/code")["code"]}
        path = "login"
    else:
        data = {"invite": invite(parent)["code"], "key": code_text(24)}
        path = "family-invites/activate"
    gate = Barrier(2)

    def send(_):
        try:
            gate.wait(timeout=5)
            return (
                API().client.post("/api/v1/" + path, data, content_type="application/json").status_code
            )
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(send, [1, 2])) == [200, 401]


def test_new_install_uses_cloud_secret_for_first_parent_index(tmp_path, settings):
    import json
    import sqlite3
    from contextlib import closing

    from ops.modal_setup import make
    from trainer.storage import unseal

    make("temporary", tmp_path)
    keys = json.loads((tmp_path / "recovery.json").read_text())
    settings.SECRET_KEY = keys["DJANGO_SECRET_KEY"]
    private = (tmp_path / "parent-key.txt").read_text().strip()
    with closing(sqlite3.connect(":memory:")) as db:
        db.deserialize(unseal((tmp_path / "initial.enc").read_bytes(), keys["VAULT_KEY"]))
        assert (
            db.execute(
                "SELECT COUNT(*) FROM trainer_family WHERE id=1 and key_digest=?",
                (parent_digest(private),),
            ).fetchone()[0]
            == 1
        )
        assert not db.execute("select count(*) from trainer_child").fetchone()[0]
        assert not db.execute("select count(*) from trainer_familyinvite").fetchone()[0]


def test_separate_families_cannot_take_or_trigger_each_others_push(
    family, monkeypatch, tmp_path, settings
):
    import base64
    import secrets
    from unittest.mock import Mock

    from trainer import push
    from trainer.models import Delivery, Subscription

    p, a, b, x, y = family
    settings.VAPID_FILE = tmp_path / "test.pem"
    push.generate(settings.VAPID_FILE)
    sender = Mock()
    monkeypatch.setattr(push, "webpush", sender)
    q, _ = activate(invite(p)["code"])
    c = q.post("children", {"name": "Олег"})["id"]
    d = q.post("children", {"name": "Родитель", "adult": True, "activity_ids": [c], "reminder": ""})[
        "id"
    ]
    z, t = q.connect(c), q.connect(d)
    p.post(
        f"children/{b}/settings",
        {"name": "Родитель", "adult": True, "activity_ids": [a], "reminder": ""},
    )
    sub = {
        "endpoint": "https://fcm.googleapis.com/fake/first",
        "keys": {
            "p256dh": push.public_key(),
            "auth": base64.urlsafe_b64encode(secrets.token_bytes(16)).decode().rstrip("="),
        },
    }
    y.post("push", sub)
    t.post("push", sub, 409)
    assert Subscription.objects.get().device.child_id == b
    t.post("push", {**sub, "endpoint": "https://fcm.googleapis.com/fake/second"})
    p.add([a], [WHEEL])
    q.add([c], [WHEEL])
    x.answer(x.question(), "wheel")
    assert list(Delivery.objects.values_list("learner_id", "device__child_id")) == [(a, b)]
    assert push.send_due()["sent"] == 1
    assert sender.call_args.kwargs["subscription_info"]["endpoint"].endswith("/first")
    assert t.get("practice/state?with_activity=true")["activity"]["people"] == [
        {"name": "Олег", "first_at": None}
    ]
    z.answer(z.question(), "wheel")
    assert push.send_due()["sent"] == 1
    assert sender.call_args.kwargs["subscription_info"]["endpoint"].endswith("/second")
    assert sender.call_count == 2


@pytest.mark.django_db(transaction=True)
def test_multi_family_encrypted_backup_roundtrip(parent, tmp_path):
    import secrets
    from contextlib import closing

    from django.db import connection

    from ops.vault import verify
    from trainer import storage

    owner = parent
    second, _ = activate(invite(parent)["code"])
    for principal in (owner, second):
        child = principal.post("children", {"name": "Олег"})["id"]
        principal.add([child], [WHEEL])
        principal.post(f"children/{child}/code")
    invite(owner)
    snapshot = storage.snapshot(connection.settings_dict["NAME"])
    secret = secrets.token_urlsafe(32)
    data, _ = verify(storage.seal(snapshot, secret), {"VAULT_KEY": secret})
    copy = tmp_path / "restored.sqlite3"
    storage.restore(data, copy)
    with closing(storage.connect_ro(copy)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM trainer_family").fetchone()[0] == 3
        assert conn.execute("SELECT COUNT(*) FROM trainer_familyinvite").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM trainer_accesscode").fetchone()[0] == 2
        assert conn.execute("SELECT count(distinct family_id) FROM trainer_entry").fetchone()[0] == 2
        assert not conn.execute(
            "SELECT 1 FROM trainer_assignment a JOIN trainer_entry e ON e.id=a.entry_id JOIN trainer_child c ON c.id=a.child_id WHERE e.family_id<>c.family_id"
        ).fetchall()
