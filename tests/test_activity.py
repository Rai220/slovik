"""Family alerts on the recipient's existing subscription, independent of personal reminders."""

import base64
import json
import secrets
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest
import time_machine
from conftest import API, WHEEL
from django.db import connection
from django.test import RequestFactory
from django.utils import timezone
from pywebpush import WebPushException

from trainer import push, storage
from trainer.modal_store import Store, tick_signature
from trainer.models import Attempt, Delivery, Subscription
from trainer.timing import should_tick
from trainer.wsgi import application

pytestmark = pytest.mark.django_db
T0 = datetime(2026, 12, 13, 10, 0, tzinfo=UTC)
LATE = datetime(2026, 12, 13, 17, 0, tzinfo=UTC)


def grant(parent, observer, children, personal=""):
    return parent.post(
        f"children/{observer}/settings",
        {
            "name": "Марина",
            "adult": True,
            "reminder": personal,
            "activity_ids": children,
        },
    )


@pytest.fixture
def phone(family, settings, tmp_path, monkeypatch):
    p, a, b, x, y = family
    settings.VAPID_FILE = tmp_path / "test.pem"
    push.generate(settings.VAPID_FILE)
    server = Mock()
    monkeypatch.setattr(push, "webpush", server)

    def connect(api, n):
        api.post(
            "push",
            {
                "endpoint": "https://fcm.googleapis.com/test/" + n,
                "keys": {
                    "p256dh": push.public_key(),
                    "auth": base64.urlsafe_b64encode(secrets.token_bytes(16)).decode().rstrip("="),
                },
            },
        )

    connect(y, "observer")
    grant(p, b, [a])
    return server, connect


def kinds(fake):
    return [json.loads(call.kwargs["data"]).get("kind", "personal") for call in fake.call_args_list]


def test_first_attempt_only_not_visits_personal_progress_or_retries(family, phone):
    p, a, b, x, y = family
    server, connect = phone
    p.add([a, b], [WHEEL, {"en": "sky", "ru": "небо"}])
    with time_machine.travel(T0, tick=False) as clock:
        assert push.schedule() == ["20:00"]
        assert "activity" not in y.get("practice/state")
        own = y.next()
        y.post("practice/adult/reveal", {"question_id": own["question_id"], "choice": "dont_know"})
        assert not Delivery.objects.exists()
        q = x.question()
        assert not Delivery.objects.exists()
        assert y.get("practice/state?with_activity=true")["activity"]["people"] == [
            {"name": "Миша", "first_at": None}
        ]
        assert x.get("practice/state?with_activity=true")["activity"] is None
        x.answer(q, "wrong")
        assert x.answer(q, "wrong")["correct"] is False
        assert server.call_count == 0 and Delivery.objects.get().status == "queued"
        assert should_tick(push.schedule(), timezone.localtime())
        assert "@2026-12-13" in push.schedule()
        assert push.send_due()["sent"] == 1
        assert not should_tick(push.schedule(), timezone.localtime())
        assert kinds(server) == ["studied"]
        assert server.call_args.kwargs["subscription_info"]["endpoint"].endswith("/observer")
        body = server.call_args.kwargs["data"]
        assert not any(s in body for s in ["Миша", "Вика", "Марина", "wheel", "wrong", "badge"])
        clock.shift(timedelta(minutes=1))
        x.answer(x.question(), action="dont_know")
        status = y.get("practice/state?with_activity=true")["activity"]
        assert len(status["people"]) == 1 and status["day"] == "2026-12-13"
        assert datetime.fromisoformat(status["people"][0]["first_at"]) == T0
        clock.move_to(LATE)
        assert push.send_due()["sent"] == 0 and server.call_count == 1
        assert "@2026-12-13" not in push.schedule()
        clock.shift(timedelta(days=1))
        assert push.send_due()["sent"] == 1
        assert push.send_due()["sent"] == 0
        assert kinds(server) == ["studied", "missing"]


def test_evening_missing_then_late_sync_and_independent_reminder(family, phone):
    p, a, b, x, y = family
    server, _ = phone
    grant(p, b, [a], "20:00")
    p.add([a, b], [WHEEL])
    with time_machine.travel(LATE - timedelta(seconds=1), tick=False) as clock:
        assert not should_tick(push.schedule(), timezone.localtime())
        assert push.send_due()["sent"] == 0
        clock.shift(timedelta(seconds=1))
        assert should_tick(push.schedule(), timezone.localtime())
        assert push.send_due()["sent"] == 2
        assert kinds(server) == ["personal", "missing"]
        assert push.send_due()["sent"] == 0
        clock.shift(timedelta(minutes=2))
        q = x.question()
        x.answer(q, "wheel")
        assert push.send_due()["sent"] == 1 and push.send_due()["sent"] == 0
        assert kinds(server) == ["personal", "missing", "studied"]
        assert all(d.status == "sent" for d in Delivery.objects.all())
        assert y.get("push")["reminder"] == "20:00"


def test_choice_must_be_confirmed_and_scopes_do_not_leak(family, phone):
    p, a, b, x, y = family
    server, _ = phone
    p.post(f"children/{a}/settings", {"name": "Миша", "adult": True})
    p.add([a], [WHEEL])
    with time_machine.travel(T0, tick=False):
        q = x.next()
        x.post("practice/adult/reveal", {"question_id": q["question_id"], "choice": "know"})
        assert not Delivery.objects.exists()
        x.post("practice/adult/confirm", {"question_id": q["question_id"], "mistake": True})
        assert push.send_due()["sent"] == 1 and kinds(server) == ["studied"]
        assert x.get("practice/state?with_activity=true")["activity"] is None
        assert y.get(f"words?child_id={a}", 404)
        assert y.get(f"stats?child_id={a}", 403)
        x.post("push/activity", {"first_answer": True, "missing_at": "18:00"}, 403)
        y.post("push/activity", {"first_answer": False, "missing_at": "19:00", "activity_ids": [a]}, 422)
        y.post(f"children/{b}/settings", {"name": "Марина", "activity_ids": [a], "adult": True}, 403)
        for ids in [[b], [a, a], [9999999]]:
            p.post(
                f"children/{b}/settings", {"name": "Неверно", "adult": True, "activity_ids": ids}, 422
            )
        assert p.get("parent/state")["profiles"][1]["activity_ids"] == [a]
        agent = API(
            p.post("keys", {"name": "Read", "read": True, "write": False, "child_ids": [b]})["token"]
        )
        assert "activity_ids" not in agent.get("children")[0]
        agent.get("practice/state?with_activity=true", 403)
        agent.post("push/activity", {"first_answer": True, "missing_at": ""}, 403)


@pytest.mark.parametrize("what", ["scope", "mode", "disabled", "revoked", "unsubscribe", "switch"])
def test_revoke_before_tick_suppresses_even_queued_alert(family, phone, what):
    p, a, b, x, y = family
    server, _ = phone
    p.add([a], [WHEEL])
    with time_machine.travel(LATE, tick=False):
        x.answer(x.question(), "wheel")
        assert Delivery.objects.get().status == "queued"
        if what == "scope":
            grant(p, b, [])
        elif what == "mode":
            p.post(f"children/{b}/settings", {"name": "Марина", "adult": False, "reminder": ""})
        elif what == "disabled":
            p.post(f"children/{a}/disable", {"active": False})
        elif what == "revoked":
            p.post("devices/" + str(y.get("me")["device_id"]) + "/revoke")
        elif what == "unsubscribe":
            y.post("push/disable")
        else:
            y.post("push/activity", {"first_answer": False, "missing_at": ""})
        assert push.send_due()["sent"] == 0 and not server.called
        assert push.schedule() == []
        assert Delivery.objects.get().status == "cancelled"


def test_multiple_children_one_evening_per_device_and_configurable_time(family, phone):
    p, a, b, x, y = family
    server, connect = phone
    c = p.post("children", {"name": "Нина"})["id"]
    grant(p, b, [a, c])
    p.add([a, c], [WHEEL])
    second = p.connect(b)
    connect(second, "second")
    with time_machine.travel(T0, tick=False) as clock:
        x.answer(x.question(), "wheel")
        assert push.send_due()["sent"] == 2
        assert kinds(server) == ["studied", "studied"]
        y.post("push/activity", {"first_answer": True, "missing_at": "25:99"}, 422)
        before = y.get("push")["reminder"]
        options = y.post("push/activity", {"first_answer": False, "missing_at": "21:15"})
        assert options["missing_at"] == "21:15" and not options["first_answer"]
        assert push.schedule() == ["21:15"] and y.get("push")["reminder"] == before
        clock.move_to(LATE)
        assert push.send_due()["sent"] == 0
        clock.shift(timedelta(minutes=75))
        assert push.send_due()["sent"] == 2 and push.send_due()["sent"] == 0
        z = p.connect(c)
        z.answer(z.question(), "wheel")
        assert push.send_due()["sent"] == 0
        assert kinds(server) == ["studied", "studied", "missing", "missing"]
        assert len(second.get("practice/state?with_activity=true")["activity"]["people"]) == 2


def test_midnight_and_no_stale_notifications(family, phone):
    p, a, b, x, y = family
    server, _ = phone
    p.add([a], [WHEEL, {"en": "bird", "ru": "птица"}])
    with time_machine.travel(datetime(2026, 12, 13, 20, 59, 59, tzinfo=UTC), tick=False) as clock:
        x.answer(x.question(), "wrong")
        yesterday = push.schedule()
        assert should_tick(yesterday, timezone.localtime())
        clock.shift(timedelta(seconds=1))
        assert not should_tick(yesterday, timezone.localtime())
        assert push.send_due()["sent"] == 0
        assert y.get("practice/state?with_activity=true")["activity"]["people"][0]["first_at"] is None
        x.answer(x.question(), "wrong")
        assert push.send_due()["sent"] == 1
        assert kinds(server) == ["studied"] and Delivery.objects.count() == 2


def test_device_test_is_manual_and_rate_limited(family, phone):
    p, a, b, x, y = family
    server, _ = phone
    p.post("push/test", {}, 403)
    x.post("push/test", {}, 409)
    assert y.post("push/test") == {"status": "sent"}
    y.post("push/test", {}, 429)
    assert kinds(server) == ["test"] and not Delivery.objects.exists()
    server.side_effect = WebPushException("gone", response=Mock(status_code=410))
    with time_machine.travel(timezone.now() + timedelta(minutes=2), tick=False):
        y.post("push/test", {}, 409)
        assert not Subscription.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_modal_restart_and_notification_claim(family, phone, tmp_path, monkeypatch, settings):
    p, a, b, x, y = family
    server, _ = phone
    p.add([a], [WHEEL])
    q = x.question()
    db = Path(connection.settings_dict["NAME"])
    key = secrets.token_urlsafe(32)
    monkeypatch.setenv("VAULT_KEY", key)
    monkeypatch.setenv("VAPID_BASE64", base64.b64encode(settings.VAPID_FILE.read_bytes()).decode())
    monkeypatch.setenv("TICK_AUTH", "fake-test-only")
    vault = tmp_path / "volume"
    vault.mkdir()
    connection.close()
    storage.safe_write(
        vault / "state-00000000000000000001-demo.enc", storage.seal(storage.snapshot(db), key)
    )
    storage.safe_write(vault / "schedule.json", b"[]")
    volume = Mock()
    store = Store(volume, vault, application)
    assert json.loads((vault / "schedule.json").read_text()) == ["20:00"]
    req = RequestFactory().post(
        "/api/v1/practice/answer",
        {"question_id": q["question_id"], "action": "answer", "answer": "wheel"},
        headers=x.headers,
        content_type="application/json",
    )
    assert json.loads(store(req.environ, lambda *_: None)[0])["correct"]
    assert should_tick(json.loads((vault / "schedule.json").read_text()), timezone.localtime())
    store = Store(volume, vault, application)
    ts = str(int(time.time()))
    env = {
        "PATH_INFO": "/internal/tick",
        "REQUEST_METHOD": "POST",
        "HTTP_X_SLOVIK_TICK": ts + "." + tick_signature("fake-test-only", ts),
    }
    assert json.loads(store(env, lambda *_: None)[0])["sent"] == 1
    assert not any(x.startswith("@") for x in json.loads((vault / "schedule.json").read_text()))
    store = Store(volume, vault, application)
    assert json.loads(store(env, lambda *_: None)[0])["sent"] == 0
    assert kinds(server) == ["studied"] and Attempt.objects.count() == 1


def test_encrypted_family_push_roundtrip_keeps_names_and_words_private(
    family, phone, settings, monkeypatch
):
    """Run the actual VAPID signer + Web Push encryption, intercept only the HTTPS boundary."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from http_ece import decrypt
    from pywebpush import webpush
    from requests import Response

    p, a, b, x, y = family
    settings.VAPID_SUBJECT = "https://family.example.org/slovik"
    assert push.vapid_subject() == "https://family.example.org"
    monkeypatch.setattr(push, "webpush", webpush)
    secret = secrets.token_bytes(16)
    key = ec.generate_private_key(ec.SECP256R1())

    def encode(v):
        return base64.urlsafe_b64encode(v).decode().rstrip("=")

    pub = key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    y.post(
        "push",
        {
            "endpoint": "https://fcm.googleapis.com/test/family",
            "keys": {"p256dh": encode(pub), "auth": encode(secret)},
        },
    )
    events = []

    def intercept(self, url, **kwargs):
        assert url == "https://fcm.googleapis.com/test/family"
        assert kwargs["headers"]["authorization"].startswith("vapid ")
        signed = kwargs["headers"]["authorization"].split("t=")[1].split(",")[0]
        claims = json.loads(base64.urlsafe_b64decode(signed.split(".")[1] + "=="))
        assert claims["sub"] == "https://family.example.org"
        assert claims["aud"] == "https://fcm.googleapis.com"
        packet = kwargs["data"]
        assert "Сегодня".encode() not in packet
        clear = decrypt(packet, private_key=key, auth_secret=secret, version="aes128gcm").decode()
        assert not any(
            word in clear for word in ("Миша", "Марина", "wheel", "колесо", "badge", "first_at")
        )
        events.append(json.loads(clear)["kind"])
        response = Response()
        response.status_code = 201
        response._content = b""
        return response

    monkeypatch.setattr(push.NoRedirect, "post", intercept)
    p.add([a], [WHEEL])
    with time_machine.travel(LATE, tick=False):
        assert push.send_due()["sent"] == 1
        x.answer(x.question(), "wheel")
        assert push.send_due()["sent"] == 1
        assert push.send_due()["sent"] == 0
        y.post("push/test")
    assert events == ["missing", "studied", "test"]


def test_no_backfill_from_earlier_answers_and_no_self_grant(family, phone):
    p, a, b, x, y = family
    server, _ = phone
    with time_machine.travel(T0, tick=False) as clock:
        grant(p, b, [])
        assert y.get("practice/state?with_activity=true")["activity"] is None
        p.add([a], [WHEEL, {"en": "pen", "ru": "ручка"}])
        x.answer(x.question(), action="dont_know")
        grant(p, b, [a])
        assert y.get("practice/state?with_activity=true")["activity"]["people"][0]["first_at"]
        x.answer(x.question(), action="dont_know")
        clock.move_to(LATE)
        assert push.send_due()["sent"] == 0
        assert not server.called
        assert not Delivery.objects.exists()


def test_only_parent_can_test_a_granted_adult_device(family, phone):
    p, a, b, x, y = family
    web, connect = phone
    connect(x, "learner")
    web.return_value.status_code = 201
    dx, dy = x.get("me")["device_id"], y.get("me")["device_id"]
    rows = {row["id"]: row for row in p.get("devices")["devices"]}
    assert not rows[dx]["family_push"] and rows[dy]["family_push"]
    x.post(f"devices/{dy}/push-test", {}, 403)
    p.post(f"devices/{dx}/push-test", {}, 404)
    assert not web.called
    assert p.post(f"devices/{dy}/push-test") == {"status": "sent", "provider_status": 201}
    assert web.call_args.kwargs["subscription_info"]["endpoint"].endswith("/observer")
    assert kinds(web) == ["test"]
    y.post("push/test", {}, 429)
    grant(p, b, [])
    p.post(f"devices/{dy}/push-test", {}, 404)
    assert kinds(web) == ["test"]


def test_delayed_clock_can_catch_up_once_and_respects_cutoff(family, phone):
    p, a, b, x, y = family
    server, _ = phone
    grant(p, b, [a], "20:00")
    p.add([a, b], [WHEEL])
    with time_machine.travel(LATE + timedelta(minutes=59), tick=False):
        assert push.send_due()["sent"] == 0
        assert push.send_due(window=60, studied_only=True)["sent"] == 0
        assert push.send_due(window=60)["sent"] == 2
        assert push.send_due(window=60)["sent"] == 0
        assert kinds(server) == ["personal", "missing"]
    with time_machine.travel(LATE + timedelta(days=1, hours=1), tick=False):
        assert push.send_due(window=60)["sent"] == 0


@pytest.mark.django_db(transaction=True)
def test_cloudru_first_answer_does_not_wait_for_clock(family, phone, settings, monkeypatch, tmp_path):
    """Use the production ASGI callback and verify the persisted claim before the push provider."""
    import sqlite3
    from contextlib import closing

    import httpx
    from asgiref.sync import async_to_sync

    from trainer.cloudru_store import CloudStore, clock_token

    parent, child_id, _, child, _ = family
    provider, _ = phone
    parent.add([child_id], [WHEEL])
    q = child.question()
    db = Path(connection.settings_dict["NAME"])
    vault = tmp_path / "objects"
    key = secrets.token_urlsafe(32)
    monkeypatch.setenv("VAULT_KEY", key)
    monkeypatch.setenv("VAPID_BASE64", base64.b64encode(settings.VAPID_FILE.read_bytes()).decode())
    monkeypatch.setenv("TICK_AUTH", "test-clock")
    connection.close()
    storage.safe_write(
        vault / "state-00000000000000000001-start.enc", storage.seal(storage.snapshot(db), key)
    )
    store = CloudStore(vault, application, live=True)

    def send(**kwargs):
        with closing(sqlite3.connect(":memory:")) as disk:
            disk.deserialize(storage.unseal((vault / store.head).read_bytes(), key))
            assert disk.execute("SELECT COUNT(*) FROM trainer_attempt").fetchone()[0] == 1
            assert disk.execute("SELECT kind, status FROM trainer_delivery").fetchall() == [
                ("studied", "pending")
            ]
        return Mock(status_code=201)

    provider.side_effect = send

    @async_to_sync
    async def submit():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=store.asgi()), base_url="https://testserver"
        ) as client:
            response = await client.post(
                "/api/v1/practice/answer",
                headers=child.headers,
                json={"question_id": q["question_id"], "action": "answer", "answer": "wheel"},
            )
            return response.status_code, response.json()

    code, answer = submit()
    assert code == 200 and answer["correct"] and kinds(provider) == ["studied"]
    assert submit() == (code, answer)
    store = CloudStore(vault, application, live=True)
    env = {
        "PATH_INFO": "/internal/tick",
        "REQUEST_METHOD": "POST",
        "HTTP_X_SLOVIK_CLOCK": clock_token("test-clock"),
    }
    assert json.loads(store(env, lambda *_: None)[0])["sent"] == 0
    assert kinds(provider) == ["studied"] and Attempt.objects.count() == 1
    assert list(Delivery.objects.values_list("status", flat=True)) == ["sent"]


@pytest.mark.django_db(transaction=True)
def test_cloudru_signed_in_activity_recovers_late_reminders(
    family, phone, settings, monkeypatch, tmp_path
):
    import httpx
    from asgiref.sync import async_to_sync

    from trainer.cloudru_store import CloudStore, clock_token

    p, a, b, x, _ = family
    server, _ = phone
    grant(p, b, [a], "20:00")
    p.add([a, b], [WHEEL])
    vault = tmp_path / "objects"
    key = secrets.token_urlsafe(32)
    monkeypatch.setenv("VAULT_KEY", key)
    monkeypatch.setenv("VAPID_BASE64", base64.b64encode(settings.VAPID_FILE.read_bytes()).decode())
    monkeypatch.setenv("TICK_AUTH", "test-clock")
    connection.close()
    storage.safe_write(
        vault / "state-00000000000000000001-start.enc",
        storage.seal(storage.snapshot(Path(connection.settings_dict["NAME"])), key),
    )
    due = Mock(wraps=push.send_due)
    monkeypatch.setattr(push, "send_due", due)

    @async_to_sync
    async def request(path, headers, *, post=False):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=store.asgi()), base_url="https://testserver"
        ) as client:
            reply = await client.request("POST" if post else "GET", path, headers=headers)
            return reply.status_code

    with time_machine.travel(LATE + timedelta(minutes=36), tick=False) as clock:
        store = CloudStore(vault, application)
        assert request("/api/v1/me", x.headers) == 200
        store = CloudStore(vault, application, live=True)
        assert request("/api/v1/health", x.headers) == 200
        assert request("/api/v1/me", {"Authorization": "Bearer sd_invalid"}) == 401
        check = {"X-Slovik-Clock": clock_token("test-clock")}
        assert request("/internal/tick", {**check, "X-Slovik-Check": "1"}, post=True) == 200
        assert due.call_count == 0 and not server.called
        assert request("/api/v1/me", x.headers) == 200
        assert kinds(server) == ["personal", "missing"]
        assert request("/api/v1/me", x.headers) == 200
        assert due.call_count == 1
        clock.shift(timedelta(minutes=1))
        assert request("/api/v1/parent/dashboard?view=home", p.headers) == 200
        assert due.call_count == 2
        store = CloudStore(vault, application, live=True)
        assert request("/internal/tick", check, post=True) == 200
        assert request("/api/v1/me", x.headers) == 200
        assert due.call_count == 3 and kinds(server) == ["personal", "missing"]
        assert Delivery.objects.filter(status="sent").count() == 2
