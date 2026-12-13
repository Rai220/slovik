import base64
import json
import secrets
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest
import time_machine
from conftest import API, GO, WHEEL
from cryptography.exceptions import InvalidTag
from django.db import connection
from django.test import Client
from django.utils import timezone
from pywebpush import WebPushException

from trainer import push, storage
from trainer.models import Assignment, Attempt, Card, Child, Delivery, Device, Question, Subscription

pytestmark = pytest.mark.django_db


def test_pairing(family):
    p, a, b, x, y = family
    stranger = API()
    code = p.post(f"children/{a}/code")["code"]
    stranger.post("login", {"code": code, "role": "parent"}, 401)
    token = stranger.post("login", {"code": code.lower(), "role": "child"})["token"]
    assert API(token).get("me")["home"]["id"] == a
    stranger.post("login", {"code": code, "role": "child"}, 401)
    ticket = p.post(f"children/{a}/code")
    assert ticket["expires"] is None
    code = ticket["code"]
    with time_machine.travel(timezone.now() + timedelta(days=800), tick=False):
        later = stranger.post("login", {"code": code, "role": "child"})
        assert API(later["token"]).get("me")["home"]["id"] == a
        stranger.post("login", {"code": code, "role": "child"}, 401)
        for _ in range(9):
            stranger.post("login", {"code": "12345678", "role": "child"}, 401)
        stranger.post("login", {"code": "12345678", "role": "child"}, 429)
    p.post(f"children/{a}/disable", {"active": False})
    API(token).get("me", 401)
    x.get("me", 401)
    assert len(p.get("children")) == 1
    p.post(f"children/{a}/disable", {"active": True})
    assert len(p.get("children")) == 2
    x.get("me", 401)


def test_cors_and_no_store():
    client = Client()
    for method in ["get", "options"]:
        assert (
            getattr(client, method)("/api/v1/health", HTTP_ORIGIN="https://unrelated.test").status_code
            == 403
        )
    r = client.get("/api/v1/health", HTTP_ORIGIN="http://127.0.0.1:5196")
    assert (
        r["Access-Control-Allow-Origin"] == "http://127.0.0.1:5196" and "no-store" in r["Cache-Control"]
    )
    assert "Access-Control-Allow-Credentials" not in r
    assert client.post("/api/v1/login", data={"code": "bad", "role": "child"}).status_code == 415
    assert client.get("/admin/").status_code == 404


def test_14_delivery(family, settings, tmp_path, monkeypatch):
    p, a, b, x, y = family
    settings.VAPID_FILE = tmp_path / "key.pem"
    push.generate(settings.VAPID_FILE)
    key = push.public_key()
    keys = {
        "p256dh": key,
        "auth": base64.urlsafe_b64encode(secrets.token_bytes(16)).decode().rstrip("="),
    }
    x.post("push", {"endpoint": "https://unknown.test/abc", "keys": keys}, 422)
    for kid, tail in [(x, "a"), (y, "b")]:
        kid.post("push", {"endpoint": "https://web.push.apple.com/" + tail, "keys": keys})
        assert kid.get("push")["enabled"]
    p.add([a], [WHEEL])
    web = Mock()
    monkeypatch.setattr(push, "webpush", web)
    with time_machine.travel(datetime(2026, 12, 13, 15, tzinfo=UTC), tick=False) as clock:
        assert push.send_due()["sent"] == 1
        assert push.send_due()["sent"] == 0
        assert web.call_count == Delivery.objects.count() == 1
        content = json.loads(web.call_args.kwargs["data"])
        assert "Миша" not in content["body"] and "wheel" not in content["body"] and content["badge"] == 1
        assert web.call_args.kwargs["subscription_info"]["endpoint"].endswith("/a")
        clock.shift(timedelta(days=1))
        web.side_effect = WebPushException("gone", response=Mock(status_code=410))
        assert push.send_due()["expired"] == 1
        assert not x.get("push")["enabled"]
        y.post("push/disable")
        assert not Subscription.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_15_sqlite_restore(family, tmp_path):
    p, a, b, x, y = family
    p.add([a, b], [GO, WHEEL])
    q = x.question()
    x.answer(q, {"word": "wheel", "v1": "go", "v2": "went", "v3": "gone"}[q["form"]])
    opened = x.next()
    key = secrets.token_urlsafe(32)
    blob = storage.seal(storage.snapshot(connection.settings_dict["NAME"]), key)
    with pytest.raises(InvalidTag):
        storage.unseal(blob[:-5] + b"xxxxx", key)
    dest = tmp_path / "restored.db"
    storage.restore(storage.unseal(blob, key), dest)
    restored = storage.connect_ro(dest)
    original = storage.connect_ro(connection.settings_dict["NAME"])
    try:
        for model in [Child, Assignment, Card, Question, Attempt, Device]:
            table = model._meta.db_table
            sql = f"select * from {table} order by id"
            assert original.execute(sql).fetchall() == restored.execute(sql).fetchall()
        assert restored.execute("select id from trainer_question where status='open'").fetchone()[
            0
        ] == opened["question_id"].replace("-", "")
    finally:
        restored.close()
        original.close()


def test_lost_login_receipt_bound_to_attempt_and_code(family):
    from uuid import uuid4

    from trainer.models import Device

    parent, a, b, _, _ = family
    code = parent.post(f"children/{a}/code")["code"]
    key = "login-" + str(uuid4())
    body = {"role": "child", "code": code}
    count = Device.objects.count()
    first = API().post("login", body, key=key)
    assert first == API().post("login", body, key=key)
    assert Device.objects.count() == count + 1
    API().post("login", body, 401, key="login-" + str(uuid4()))
    API().post("login", {**body, "code": "00000000"}, 401, key=key)
    other = parent.post(f"children/{b}/code")["code"]
    second = API().post("login", {**body, "code": other}, key=key)
    assert first["token"] != second["token"] and second["child_id"] == b
    API(first["token"]).post("logout")
    API().post("login", body, 401, key=key)
    assert Device.objects.count() == count + 2
