import gzip
import json
from datetime import UTC, datetime, timedelta

import pytest
import time_machine
from conftest import GO, WHEEL

from trainer.models import Assignment, Attempt, Card, Lesson, Question

pytestmark = pytest.mark.django_db


def pack(client):
    return client.post("practice/pack", key=False)["pack"]


def body(p, events, phase="done"):
    return {
        "lesson_id": p["lesson_id"],
        "packet": p["packet"],
        "events": [{"action": e} if isinstance(e, str) else e for e in events],
        "phase": phase,
    }


def submit(client, p, events, phase="done", status=200):
    return client.post("practice/sync", body(p, events, phase), status=status, key=False)


def answer(step):
    if step["kind"] == "intro":
        return "intro"
    if step["kind"] == "adult":
        return "know"
    return {"action": "answer", "answer": step["answers"][0]}


def test_prefetch_is_not_practice(family):
    parent, a, b, child, other = family
    assert not pack(child)
    parent.add([a], [WHEEL, GO])
    result = child.post("practice/pack")
    plan = result["pack"]
    assert plan == pack(child)
    assert plan["phase"] == "ready" and plan["target"] == 4
    assert [q["kind"] for q in plan["steps"]] == ["intro"] * 2 + ["question"] * 4
    assert not result["home"]["used"] and not result["home"]["ongoing"]
    assert not result["reserve"] and not result["question"]
    assert not any("en" in word for word in result["words"])
    assert not Assignment.objects.exclude(introduced=None).exists()
    assert not Card.objects.exclude(exposure=None).exists()
    assert not Question.objects.exists() and not Attempt.objects.exists()
    assert not pack(other)
    parent.post("practice/pack", status=403)
    submit(other, plan, list(map(answer, plan["steps"])), status=404)
    assert len(parent.get("parent/dashboard")["reports"]) == 2
    child.get("parent/dashboard", status=403)


def test_written_ordered_sync_replay_scores(family):
    parent, a, _, child, _ = family
    parent.add([a], [WHEEL, GO])
    plan = pack(child)
    events = list(map(answer, plan["steps"]))
    for i, q in enumerate(plan["steps"]):
        if q.get("form") == "v1":
            events[i] = {"action": "answer", "answer": " To   GO "}
        if q.get("form") == "v3":
            events[i] = {"action": "answer", "answer": "went"}
    submit(child, plan, [], "front")
    assert pack(child)["phase"] == "front"
    assert not Attempt.objects.exists()
    submit(child, plan, events[:1], "front")
    assert child.get("me")["home"]["used"] == 1
    submit(child, plan, events[:2], "front")
    assert Question.objects.filter(status="open").count() == 1
    first = submit(child, plan, events[:3], "feedback")
    assert first == submit(child, plan, events[:3], "feedback")
    assert Attempt.objects.count() == 1
    submit(child, plan, events[:3], "front")
    submit(child, plan, events[:3], "feedback", status=409)
    result = submit(child, plan, events)
    again = submit(child, plan, events)
    assert result["feedback"] == again["feedback"]
    assert len(result["feedback"]) == 4
    assert result["summary"]["recalled"] == 1
    assert Attempt.objects.count() == 4
    assert Attempt.objects.get(form="v1").result == "correct"
    assert Attempt.objects.get(form="v3").result == "wrong"
    assert not Question.objects.filter(status="open").exists()
    assert not pack(child)
    assert parent.get(f"stats?child_id={a}")["attempts"] == 4


def test_offline_after_midnight(family):
    parent, a, _, child, _ = family
    with time_machine.travel(datetime(2026, 12, 12, 20, 59, 59, tzinfo=UTC), tick=False) as clock:
        parent.add([a], [WHEEL])
        p = pack(child)
        clock.shift(timedelta(minutes=5))
        result = submit(child, p, ["intro", {"action": "answer", "answer": " WHEEL ", "seconds": 8}])
        assert result["summary"]["recalled"] == 1
        assert Attempt.objects.get().seconds == 8
        assert child.get("me")["home"]["used"] == 1


def test_atomic_invalid_and_untrusted_results(family):
    parent, a, _, child, _ = family
    parent.add([a], [WHEEL])
    p = pack(child)
    for invalid in [
        ["intro", {"action": "answer", "answer": ""}],
        ["intro", "know"],
        ["intro", {"action": "answer", "answer": "xxx", "correct": True}],
        ["intro", {"action": "hint", "answer": "test"}],
        ["intro", {"action": "hint", "seconds": 65}],
        ["intro"],
        ["intro", "hint", "hint"],
        ["dont_know", "dont_know"],
    ]:
        submit(child, p, invalid, status=422)
    assert not Assignment.objects.get().introduced
    assert not Attempt.objects.exists() and not Question.objects.exists()
    assert not Lesson.objects.get().packet["events"]
    submit(child, p, ["intro", "hint"])
    assert Attempt.objects.get().result == "hint"
    submit(child, p, ["intro", "dont_know"], status=409)
    assert Attempt.objects.count() == 1


def test_daily_limits_priorities_and_stale_change(family):
    parent, a, _, child, _ = family
    parent.post(f"children/{a}/settings", {"name": "A", "daily": 1, "lesson_size": 1})
    parent.add([a], [WHEEL, GO])
    p = pack(child)
    assert p["target"] == 1 and len(p["steps"]) == 2
    parent.post(f"children/{a}/settings", {"name": "A", "daily": 0})
    submit(child, p, ["intro", "hint"], status=409)
    assert not pack(child)
    parent.post(f"children/{a}/settings", {"name": "A", "daily": 1, "lesson_size": 1})
    p = pack(child)
    submit(child, p, ["intro", "dont_know"], "feedback")
    assert pack(child)["phase"] == "feedback"
    submit(child, p, ["intro", "dont_know"])
    assert not child.get("me")["home"]["new"]
    Card.objects.filter(last__isnull=False).update(due=datetime(2020, 1, 1, tzinfo=UTC))
    review = pack(child)
    assert review["steps"][0]["kind"] == "question"
    Card.objects.all().update(generation=50)
    submit(child, review, ["hint"], status=409)
    assert Attempt.objects.count() == 1
    assert pack(child)["packet"] != review["packet"]


def test_adult_can_correct_after_reload(family):
    parent, a, _, child, _ = family
    parent.post(f"children/{a}/settings", {"name": "A", "adult": True})
    parent.add([a], [WHEEL, {"en": "west", "ru": "запад"}, {"en": "east", "ru": "восток"}])
    p = pack(child)
    assert [s["direction"] for s in p["steps"]] == ["en_ru", "ru_en", "en_ru"]
    submit(child, p, [], "know")
    assert not Attempt.objects.exists()
    assert pack(child)["phase"] == "know"
    second = parent.connect(a)
    submit(second, p, ["mistake"], "front")
    submit(second, p, ["mistake", "dont_know"], "unknown")
    assert pack(child)["phase"] == "unknown"
    assert Attempt.objects.count() == 2
    events = ["mistake", "dont_know", "know"]
    result = submit(second, p, events)
    assert result["summary"]["recalled"] == 1
    assert submit(child, p, events)["accepted"] == 3
    assert list(Attempt.objects.order_by("id").values_list("action", flat=True)) == [
        "self_error",
        "self_dont_know",
        "self_know",
    ]
    assert all(a.review for a in Attempt.objects.all())
    assert not pack(child)


@pytest.mark.parametrize("adult", [False, True])
def test_upgrade_open_legacy_question(family, adult):
    parent, a, _, child, _ = family
    parent.post(f"children/{a}/settings", {"name": "A", "adult": adult})
    parent.add([a], [WHEEL])
    q = child.question()
    if adult:
        child.post("practice/adult/reveal", {"question_id": q["question_id"], "choice": "know"})
    p = pack(child)
    assert p["steps"][0]["question_id"] == q["question_id"]
    assert p["phase"] == ("know" if adult else "front")
    assert submit(child, p, list(map(answer, p["steps"])))["summary"]["recalled"] == 1
    assert Attempt.objects.count() == 1


def test_compressed_parent_summary_and_access(family):
    parent, a, _, child, _ = family
    parent.add([a], [{"en": f"test {i}", "ru": f"номер {i}"} for i in range(107)], set_name="Урок")
    home = parent.get("parent/dashboard?view=home")
    assert home["reports"][0]["dictionary"] == 107
    assert home["sets"] == ["Урок"]
    assert not home["reports"][0]["words"]
    assert "access" not in home["family"]
    access = parent.get("parent/dashboard?view=access")
    assert access["family"]["access"]["devices"]
    parent.get("parent/dashboard?child_id=9999", status=404)
    response = parent.client.get(
        "/api/v1/parent/dashboard?view=progress",
        headers={**parent.headers, "Accept-Encoding": "gzip"},
    )
    assert response.status_code == 200
    assert response.headers["Content-Encoding"] == "gzip"
    assert "no-store" in response.headers["Cache-Control"]
    raw = gzip.decompress(response.content)
    assert len(response.content) < len(raw) / 5
    assert len(json.loads(raw)["reports"][0]["words"]) == 107
    assert len(child.post("practice/pack")["words"]) == 107


def test_large_results_scoped_to_the_same_device(family, monkeypatch):
    from base64 import b64decode

    from trainer import transfer

    parent, a, _, child, other = family
    sibling_device = parent.connect(a)
    parent.add([a], [WHEEL, GO])
    monkeypatch.setattr(transfer, "LIMIT", 200)
    monkeypatch.setattr(transfer, "PART", 150)
    response = child.client.post(
        "/api/v1/practice/pack",
        {},
        content_type="application/json",
        headers={**child.headers, "Accept-Encoding": "gzip", "Accept": transfer.ACCEPT},
    )
    assert response.status_code == 200 and "no-store" in response["Cache-Control"]
    data = response.json()
    assert data["count"] >= 2
    parts = [b64decode(data["data"])]
    body = {"key": data["_parts"], "index": 1}
    for stranger in (parent, other, sibling_device):
        stranger.post("parts", body, 410)
    for index in range(1, data["count"]):
        part = child.post("parts", {**body, "index": index})["data"]
        parts.append(b64decode(part))
    full = json.loads(gzip.decompress(b"".join(parts)))
    assert full["pack"] == pack(child)
    child.post("parts", {**body, "index": data["count"]}, 410)
    child.post("parts", {**body, "index": 0}, 422)
    transfer.buffers.clear()
    child.post("parts", body, 410)


def test_next_approach_in_receipt_not_exposed_until_started(family):
    parent, a, _, child, _ = family
    parent.post(f"children/{a}/settings", {"name": "A", "daily": 12, "lesson_size": 10})
    parent.add([a], [{"en": f"test {i}", "ru": f"номер {i}"} for i in range(14)])
    p = pack(child)
    assert p["target"] == 10
    result = submit(child, p, list(map(answer, p["steps"])))
    remainder = result["next"]
    assert remainder["target"] == 2 and remainder["phase"] == "ready"
    assert remainder == pack(child)
    assert child.get("me")["home"]["used"] == 10
    assert submit(child, p, list(map(answer, p["steps"])))["next"] == remainder
    last = submit(child, remainder, list(map(answer, remainder["steps"])))
    assert not last.get("next")
    assert Attempt.objects.count() == 12
    assert child.get("me")["home"]["later"] == 2


def test_late_daily_limit_does_not_trap_phone(family):
    parent, a, _, child, _ = family
    parent.add([a], [WHEEL, GO])
    p = pack(child)
    submit(child, p, ["intro"], "front")
    parent.post(f"children/{a}/settings", {"name": "A", "daily": 1})
    submit(child, p, ["intro", "intro"], "front", 409)
    updated = pack(child)
    assert updated and updated["packet"] != p["packet"]
    assert all(s["kind"] == "question" for s in updated["steps"])
    submit(child, updated, list(map(answer, updated["steps"])))
    assert child.get("me")["home"]["used"] == 1


def test_compact_reports_roundtrip_and_revalidate(family):
    parent, a, b, child, _ = family
    parent.add([a, b], [WHEEL, GO], set_name="Слова")
    path = "parent/dashboard?view=progress"
    reference = parent.get(path)
    path += "&compact=true"
    result = parent.get(path)
    revision = result.pop("revision")
    articles = result.pop("articles")
    assert len(articles) == 2
    for report in result["reports"]:
        for word in report["words"]:
            word.update(articles[str(word["entry_id"])])
    assert reference == result
    conditional = path + "&known=" + revision
    assert parent.get(conditional) == {"unchanged": True}
    assert parent.get(conditional.replace("view=progress", "view=home"))["revision"] != revision
    p = pack(child)
    submit(child, p, list(map(answer, p["steps"])))
    changed = parent.get(conditional)
    assert changed["revision"] != revision and changed["reports"][0]["attempts"] == 4
    child.get(conditional, status=403)
