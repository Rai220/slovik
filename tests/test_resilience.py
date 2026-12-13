import base64
import json
import secrets
import time
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock

import pytest
import time_machine
from conftest import API, GO, WHEEL
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.core.management import call_command
from django.db import connection
from django.test import RequestFactory
from django.utils import timezone
from http_ece import decrypt
from requests import Response

from trainer import push, storage
from trainer.modal_store import Store, tick_signature
from trainer.models import AgentKey, Assignment, Attempt, Card, Inbox, Question
from trainer.wsgi import application

pytestmark = pytest.mark.django_db


def test_waiting_does_not_disclose_membership(family):
    p, a, b, x, y = family
    p.add([a], [WHEEL])
    q = x.question()
    before = x.get("practice/state")
    for item in [WHEEL, {"en": "car", "ru": "машина"}, {"en": "apple"}]:
        assert x.post("personal", {"items": [item]}) == {"errors": [], "accepted": 1}
    after = x.get("practice/state")
    assert before["words"] == after["words"]
    assert not p.get("inbox")
    assert x.get("me")["home"]["total"] == 1
    x.answer(q, "wheel")
    assert x.get("me")["home"]["total"] == 2
    assert x.get("me")["home"]["drafts"] == 1
    assert len(p.get("inbox")) == 2
    assert not Inbox.objects.filter(kind="waiting").exists()
    assert not y.get("practice/state")["words"]


def test_multiple_senses_conflicts_and_private_entries(family):
    p, a, b, x, y = family
    bank = {"en": "bank", "ru": "берег реки"}
    second = {"en": "bank", "ru": "банк"}
    x.post("personal", {"items": [bank]})
    assert not p.get("catalogue")
    assert not y.get(f"words?child_id={b}")["total"]
    error = x.post("personal", {"items": [second]})
    assert error["errors"][0]["conflict"]
    assert x.post("personal", {"items": [{**second, "conflict": "review"}]})["review"] == 1
    assert Assignment.objects.count() == 1
    assert x.post("personal", {"items": [{**second, "conflict": "separate"}]})["added"] == 1
    assert Assignment.objects.count() == 2
    item = Assignment.objects.get(entry__data__ru="банк")
    y.post("personal/flag", {"assignment_id": item.id, "message": "?!"}, 404)
    x.post("personal/flag", {"assignment_id": item.id, "message": "Проверьте перевод"})
    assert p.get("inbox")[0]["kind"] == "error"
    p.post(f"inbox/{p.get('inbox')[0]['id']}/resolve")
    assert all(n["kind"] != "error" for n in p.get("inbox"))
    p.add([a, b], [second])
    assert Assignment.objects.count() == 3
    assert len(p.get("catalogue")) == 1
    assert p.get(f"stats?child_id={a}&source=personal")["dictionary"] == 1


def test_limits_continuation_and_archives(family):
    p, a, b, x, y = family
    p.post(f"children/{a}/settings", {"name": "Аня", "daily": 1, "lesson_size": 1, "reminder": ""})
    x.post("personal", {"items": [{"en": "river", "ru": "река"}]})
    p.add([a], [WHEEL], set_name="A")
    q = x.question()
    assert q["prompt"] == "колесо"
    assert x.answer(q, "wheel")["remaining_in_session"] == 0
    assert x.next()["kind"] == "summary"
    home = x.get("me")["home"]
    assert home["later"] == 1 and home["new"] == 0
    c = Card.objects.get(assignment__required=True)
    c.due = timezone.now()
    c.save()
    assert x.question()["prompt"] == "колесо"
    p.post(f"assignments/{c.assignment_id}/active", {"active": False})
    assert not x.get("me")["home"]["locked"]
    assert x.get("me")["home"]["total"] == 1
    assert p.get(f"attempts?child_id={a}")["total"] == 1
    assert p.get(f"stats?child_id={a}&include_archived=true")["dictionary"] == 1
    p.post(f"assignments/{c.assignment_id}/active", {"active": True})
    assert Card.objects.get(id=c.id).score == 1
    payload = {
        "entry_ids": [c.assignment.entry_id],
        "child_ids": [a, b],
        "set_name": "B",
        "dry_run": False,
    }
    assert p.post("assignments", payload)["children"][1]["assigned"] == 1
    assert Assignment.objects.get(pk=c.assignment_id).sets == ["A", "B"]
    assert p.get(f"stats?child_id={a}&set_name=B")["dictionary"] == 1
    assert p.get(f"words?child_id={a}&q=wheel&limit=1")["total"] == 1
    assert x.next()["prompt"] == "колесо"
    x.answer(x.next(), action="hint")
    assert x.post("practice/finish")["words"][0]["ok"] is False
    assert p.get(f"difficult?child_id={a}")["items"][0]["counts"]["hint"] == 1
    assert y.get("me")["home"]["new"] == 1


def test_hermes_read_write_and_replay_after_scope_change(family):
    p, a, b, x, y = family
    info = p.post("keys", {"name": "Write", "child_ids": [a, b], "read": False, "write": True})
    write = API(info["token"])
    read = API(p.post("keys", {"name": "Read", "child_ids": [b], "read": True, "write": False})["token"])
    write.get(f"stats?child_id={a}", 403)
    body = {"items": [GO], "child_ids": [a, b], "dry_run": False}
    write.post("words/batch", body, key="repeat")
    AgentKey.objects.get(pk=info["id"]).children.remove(a)
    write.post("words/batch", body, status=403, key="repeat")
    read.post("words/batch", {**body, "child_ids": [b]}, 403)
    read.get(f"words?child_id={a}", 404)
    assert read.get(f"words?child_id={b}")["total"] == 1
    assert len(p.get("keys")) == 2
    assert not any("digest" in record for record in p.get("keys"))
    read.get("keys", 403)
    read.get("starter", 403)
    read.get("family?child_id=0", 403)
    p.get("stats", 422)
    x.get("parent/state", 403)
    x.get("starter", 403)


def test_starter_and_safe_edit(family):
    p, a, b, x, y = family
    rows = p.get("starter")
    assert len(rows) == len({w["en"] for w in rows}) == 30
    assert not Assignment.objects.exists()
    p.add([a], rows)
    assert Card.objects.count() == 90
    assert p.get(f"stats?child_id={a}&type=word")["dictionary"] == 0
    assert len(p.get("family?child_id=0")) == 2
    assert not y.get("practice/state")["words"]
    first = x.next()
    assert first == x.next()
    assert not Attempt.objects.exists()
    q = x.question()
    row = Question.objects.get(pk=q["question_id"]).card.assignment.entry
    source = next(r for r in rows if r["en"] == row.data["en"])
    p.post(f"entries/{row.id}", {**source, "transcription": "[test]"})
    assert x.next() == q
    x.answer(q, Question.objects.get(pk=q["question_id"]).snapshot["answers"][0])
    p.post(f"entries/{row.id}", {**source, "prompts": {}})
    assert Card.objects.get(assignment__entry=row, form=q["form"]).score == 1
    p.post(f"entries/{row.id}", WHEEL, 422)
    bad = p.post(
        "words/batch",
        {
            "items": [{"en": "king", "ru": "король king"}, {**GO, "prompts": {"v2": "I went ___"}}],
            "child_ids": [b],
        },
    )
    assert [i["line"] for i in bad["errors"]] == [1, 2]


def test_offline_version_wrong_question_and_claims(family):
    p, a, b, x, y = family
    p.add([a], [WHEEL])
    now = timezone.now()
    Assignment.objects.update(introduced=now)
    Card.objects.update(due=now)
    ticket = x.get("practice/reserve")[0]
    x.answer({**ticket, "ticket": "bad"}, "wheel", status=409)
    x.post(
        "practice/answer",
        {
            "question_id": ticket["question_id"],
            "ticket": ticket["ticket"],
            "action": "hint",
            "answer": "wheel",
        },
        422,
    )
    assert x.answer(ticket, "wheel")["score"] == 1
    assert x.answer(ticket, "wheel")["score"] == 1
    assert not x.get("me")["home"]["locked"]
    assert Attempt.objects.count() == 1
    x.post("logout")
    x.get("me", 401)


@pytest.mark.django_db(transaction=True)
def test_real_webpush_encryption_without_network(family, settings, monkeypatch, tmp_path):
    p, a, b, x, y = family
    settings.VAPID_FILE = tmp_path / "vapid.pem"
    settings.VAPID_SUBJECT = "https://example.org"
    call_command("init_push")
    device_key = ec.generate_private_key(ec.SECP256R1())
    pub = device_key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    auth = secrets.token_bytes(16)

    def encode(b):
        return base64.urlsafe_b64encode(b).decode().rstrip("=")

    x.post(
        "push",
        {
            "endpoint": "https://web.push.apple.com/test-device",
            "keys": {"p256dh": encode(pub), "auth": encode(auth)},
        },
    )
    p.add([a], [WHEEL])
    payloads = []

    def local_capture(self, url, **kwargs):
        assert url == "https://web.push.apple.com/test-device"
        assert kwargs["headers"]["authorization"].startswith("vapid ")
        encrypted = kwargs["data"]
        assert b"wheel" not in encrypted
        plain = decrypt(encrypted, private_key=device_key, auth_secret=auth, version="aes128gcm")
        payloads.append(json.loads(plain))
        response = Response()
        response.status_code = 201
        response._content = b""
        return response

    monkeypatch.setattr(push.NoRedirect, "post", local_capture)
    with time_machine.travel(datetime(2026, 12, 12, 15, 0, tzinfo=UTC), tick=False):
        call_command("remind")
        call_command("remind")
    assert payloads == [{"title": "Словик", "body": "Пора немного позаниматься!", "badge": 1}]


@pytest.mark.django_db(transaction=True)
def test_modal_persistence_barrier_retries(family, settings, monkeypatch, tmp_path):
    p, a, b, x, y = family
    p.add([a], [WHEEL])
    q = x.question()
    vault = tmp_path / "vault"
    vault.mkdir()
    key = secrets.token_urlsafe(32)
    settings.VAPID_FILE = tmp_path / "vapid.pem"
    monkeypatch.setenv("VAULT_KEY", key)
    monkeypatch.setenv("VAPID_BASE64", base64.b64encode(b"fake test").decode())
    monkeypatch.setenv("TICK_AUTH", "test-key")
    volume = Mock()
    db = Path(connection.settings_dict["NAME"])
    connection.close()
    storage.safe_write(
        vault / "state-00000000000000000001-first.enc", storage.seal(storage.snapshot(db), key)
    )
    storage.safe_write(vault / "schedule.json", b"[]")
    store = Store(volume, vault, application)
    rf = RequestFactory()
    req_data = {"question_id": q["question_id"], "action": "answer", "answer": "wheel"}

    def send():
        req = rf.post(
            "/api/v1/practice/answer", req_data, headers=x.headers, content_type="application/json"
        )
        result = []
        body = store(req.environ, lambda status, headers: result.append(status))
        return int(result[0][:3]), json.loads(body[0])

    volume.commit.side_effect = OSError("transient store error")
    assert send()[0] == 503
    assert send()[0] == 503
    volume.commit.side_effect = None
    assert send()[1]["score"] == 1
    assert not store.failed
    connection.close()
    reload = Store(volume, vault, application)
    assert Attempt.objects.count() == 1
    assert Card.objects.get().score == 1
    assert reload.tick({"REQUEST_METHOD": "POST"})[0].startswith("404")
    timestamp = str(int(time.time()))
    sig = tick_signature("test-key", timestamp)
    assert reload.tick({"REQUEST_METHOD": "POST", "HTTP_X_SLOVIK_TICK": timestamp + "." + sig})[
        0
    ].startswith("200")
    assert len(list(vault.glob("backup-*.enc"))) == 1


def test_openapi_documents_errors_and_retry_keys():
    doc = API().get("openapi.json")
    op = doc["paths"]["/api/v1/words/batch"]["post"]
    assert "409" in op["responses"] and "422" in op["responses"]
    assert [p["name"] for p in op["parameters"]].count("Idempotency-Key") == 1
    assert op["responses"]["200"]["content"]["application/json"]["example"]["created_entries"] == 2
    assert not any(name in str(doc) for name in ["DJANGO_SECRET_KEY", "TICK_AUTH", "VAULT_KEY"])
