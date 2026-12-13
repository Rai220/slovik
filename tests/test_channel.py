"""The alternate transport must use the same authenticated WSGI routes."""

import gzip
import json

import pytest
from asgiref.sync import async_to_sync
from asgiref.testing import ApplicationCommunicator
from conftest import WHEEL

from trainer.channel import CHANNEL, application
from trainer.models import Attempt, Device
from trainer.wsgi import application as django_app

pytestmark = pytest.mark.django_db(transaction=True)


@async_to_sync
async def call(frame=None, *, origin=b"http://127.0.0.1:5196", path=CHANNEL, query=b"", app=django_app):
    client = ApplicationCommunicator(
        application(app),
        {
            "type": "websocket",
            "path": path,
            "query_string": query,
            "headers": [(b"host", b"testserver"), (b"origin", origin)],
        },
    )
    await client.send_input({"type": "websocket.connect"})
    msg = await client.receive_output()
    if msg["type"] == "websocket.close":
        await client.wait()
        return msg["code"], None
    assert msg["type"] == "websocket.accept"
    await client.send_input({"type": "websocket.receive", "text": json.dumps(frame)})
    result = await client.receive_output()
    if result["type"] == "websocket.close":
        await client.wait()
        return result["code"], None
    assert result["type"] == "websocket.send"
    raw = result["bytes"]
    assert (await client.receive_output())["code"] == 1000
    await client.wait()
    return int(raw[:3]), json.loads(gzip.decompress(raw[3:]))


def frame(actor, path, **body):
    return {"token": actor.headers["Authorization"].split()[1], "path": path, **body}


def test_socket_scope_and_forbidden_messages(family):
    p, _, _, child, _ = family
    read = frame(p, "parent/dashboard?view=home&compact=true")
    for opts in [
        {"origin": b"https://unrelated.test"},
        {"origin": b""},
        {"path": "/internal/tick"},
        {"query": b"token=test"},
    ]:
        assert call(read, **opts)[0] == 1008
    for msg in [
        [],
        {},
        {"path": "login"},
        {**read, "method": "POST"},
        frame(p, "login", body={}),
        frame(p, "devices/1/revoke", body={}),
        frame(p, "children", body={}),
        frame(p, "../internal/tick"),
        frame(p, "parent/dashboard?view=x\n"),
        frame(p, "practice/pack"),
        frame(p, "me", body={}),
        {**read, "token": "x"},
        {**read, "token": "sd_" + "z" * 48, "other": "x" * 161000},
    ]:
        assert call(msg)[0] == 1008
    assert call(read)[0] == 200
    assert call(frame(child, "parent/dashboard"))[0] == 403
    assert call(frame(p, "practice/pack", body={}))[0] == 403
    assert call({**read, "token": "sd_" + "z" * 48})[0] == 401


def test_phone_retry_does_not_double_grade(family):
    p, a, _, child, other = family
    p.add([a], [WHEEL])
    status, data = call(frame(child, "practice/pack", body={}))
    assert status == 200
    plan = data["pack"]
    assert child.post("practice/pack")["pack"] == plan
    body = {
        "lesson_id": plan["lesson_id"],
        "packet": plan["packet"],
        "phase": "done",
        "events": [{"action": "intro"}, {"action": "answer", "answer": "wheel"}],
    }
    assert call(frame(other, "practice/sync", body=body))[0] == 404
    first = child.post("practice/sync", body)
    status, repeated = call(frame(child, "practice/sync", body=body))
    assert status == 200 and first["feedback"] == repeated["feedback"]
    assert Attempt.objects.count() == 1
    Device.objects.filter(child_id=a).update(revoked=True)
    assert call(frame(child, "practice/pack", body={}))[0] == 401
    assert call(frame(child, "practice/sync", body=body))[0] == 401


def test_channel_goes_through_persistence_barrier(family):
    _, _, _, child, _ = family
    calls = []

    def unavailable(env, respond):
        calls.append((env["REQUEST_METHOD"], env["PATH_INFO"], env["HTTP_ORIGIN"]))
        respond("503 Service Unavailable", [("Content-Type", "application/json")])
        return [b'{"detail":"retry"}']

    assert call(frame(child, "practice/pack", body={}), app=unavailable) == (503, {"detail": "retry"})
    assert calls == [("POST", "/api/v1/practice/pack", "http://127.0.0.1:5196")]


def test_logout_retry_only_revokes_own_device(family):
    _, _, _, child, other = family
    request = frame(child, "logout", body={})
    assert call(request)[0] == 200
    assert call(request)[0] == 401
    child.get("me", 401)
    other.get("me")
