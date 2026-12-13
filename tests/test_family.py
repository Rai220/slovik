import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from conftest import API, GO, WHEEL
from django.db import connection, connections

from trainer.models import Assignment, Attempt, Card, Child, Entry, Inbox, Question

pytestmark = pytest.mark.django_db


def test_01_profiles_and_isolation(family):
    p, a, b, x, y = family
    p.add([a], [{"en": "ball", "ru": "мяч"}, {"en": "apple", "ru": "яблоко"}])
    p.add([a, b], [WHEEL])
    assert [c.get("me")["home"]["total"] for c in (x, y)] == [3, 1]
    assert Entry.objects.count() == 3 and Assignment.objects.count() == 4
    q = y.question()
    assert y.answer(q, "  WhEEL ")["score"] == 1
    assert not Card.objects.filter(child_id=a, score__gt=0).exists()
    assert Attempt.objects.count() == 1
    assert y.next()["kind"] == "summary"


def test_02_03_personal_draft_promotion(family):
    p, a, b, x, y = family
    r = x.post("personal", {"items": [WHEEL, GO, {"en": "cherry"}]})
    assert (r["added"], r["drafts"]) == (2, 1)
    assert y.get("me")["home"]["total"] == 0
    assert x.get("me")["home"]["new"] == 2
    assert len(p.get("inbox")) == 3
    q = x.question()
    x.answer(q, "wrong")
    assignment = Attempt.objects.get().assignment
    old = list(assignment.cards.values("id", "state", "due"))
    item = WHEEL if q["form"] == "word" else GO
    draft = Inbox.objects.get(kind="draft")
    r = p.add([a], [{**item}, {"en": "cherry", "ru": "вишня", "draft_id": draft.id}])
    assert r["children"][0]["promoted"] == 1
    assignment.refresh_from_db()
    assert assignment.required and assignment.attempts.count() == 1
    assert list(assignment.cards.values("id", "state", "due")) == old
    assert x.get("me")["home"]["total"] == 3
    assert x.get("me")["home"]["drafts"] == 0
    assert y.get("me")["home"]["total"] == 0


def test_04_import_hermes(family):
    p, a, b, x, y = family
    agent = API(
        p.post("keys", {"name": "Словарь", "read": True, "write": True, "child_ids": [a, b]})["token"]
    )
    body = {"child_ids": [a, b], "set_name": "Lesson 5", "items": [WHEEL, GO]}
    assert agent.post("words/batch", body)["created_entries"] == 2
    assert not Entry.objects.exists()
    body["dry_run"] = False
    agent.post("words/batch", body, 400, key=False)
    one = agent.post("words/batch", body, key="one")
    assert one == agent.post("words/batch", body, key="one")
    agent.post("words/batch", {**body, "set_name": "Other"}, 409, key="one")
    assert (Entry.objects.count(), Assignment.objects.count(), Card.objects.count()) == (2, 4, 8)
    r = agent.post("words/batch", body)
    assert r["created_entries"] == 0 and r["children"][0]["already_assigned"] == 2
    assert (
        agent.post(
            "words/batch", {**body, "items": [{"en": "dog", "ru": "собака"}, {"en": "cat"}]}, 422
        )["errors"][0]["line"]
        == 2
    )
    assert Entry.objects.count() == 2


def test_05_rbac(family):
    p, a, b, x, y = family
    key = p.post("keys", {"name": "Только один", "child_ids": [a], "read": True, "write": True})
    agent = API(key["token"])
    assert [k["id"] for k in agent.get("children")] == [a]
    for other in [agent, x, y, API()]:
        status = 403 if other.headers else 401
        other.post("children", {"name": "Новый"}, status)
        other.post(f"children/{a}/code", {}, status)
        other.post("words/batch", {"child_ids": [a, b], "items": [WHEEL], "dry_run": False}, status)
    assert Child.objects.count() == 2 and not Assignment.objects.exists()
    p.add([a], [WHEEL])
    q = x.question()
    y.answer(q, "wheel", status=404)
    x.next()
    for other in [agent, p]:
        other.post("practice/next", {}, 403)
        other.answer(q, "wheel", status=403)
    assert not Attempt.objects.exists()
    p.post(f"keys/{key['id']}/revoke")
    agent.get("children", 401)
    p.post(f"devices/{x.get('me')['device_id']}/revoke")
    x.get("me", 401)


@pytest.mark.django_db(transaction=True)
def test_06_concurrent(family):
    assert "memory" not in connection.settings_dict["NAME"].__str__()
    p, a, b, x, y = family
    p.add([a], [WHEEL])
    q = x.question()
    z = p.connect(a)
    assert z.next() == q and "wheel" not in json.dumps(q).lower()
    gate = Barrier(2)

    def submit(c):
        try:
            gate.wait(timeout=5)
            return c.answer(q, "wheel")
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(submit, [x, z]))
    assert replies[0] == replies[1]
    assert Question.objects.count() == Attempt.objects.count() == 1
    assert Card.objects.get().score == 1
    z.answer(q, "another", status=409)
