import json
from datetime import UTC, datetime, timedelta

import pytest
import time_machine
from conftest import GO, WHEEL
from django.utils import timezone

from trainer.models import Assignment, Attempt, Card, OralCheck, Question
from trainer.practice import next_score

pytestmark = pytest.mark.django_db


def due_now(child_id, form=None):
    cards = Card.objects.filter(child_id=child_id)
    if form:
        cards = cards.filter(form=form)
    cards.update(due=timezone.now())


def test_07_error_persists(family):
    p, a, b, x, y = family
    p.add([a], [WHEEL])
    first = x.question()
    x.answer(first, "", status=422)
    r = x.answer(first, "whell")
    assert r["result"] == "wrong" and r["score"] == 0 and r["diff"]
    assert x.next()["kind"] == "summary"
    with time_machine.travel(datetime.fromisoformat(r["due"]) + timedelta(seconds=1), tick=False):
        assert x.answer(x.question(), "WHEEL")["score"] == 1
        assert list(Attempt.objects.values_list("result", flat=True)) == ["wrong", "correct"]
        assert p.get(f"stats?child_id={a}")["first_correct"] == 0
        assert x.get("me")["home"]["learned"] == 0


def test_08_independent_forms(family):
    p, a, b, x, y = family
    p.add([a, b], [GO])
    responses = {"v1": "  To   GO ", "v2": "went", "v3": "went"}
    for _ in range(3):
        q = x.question()
        assert not any(f'"{v}"' in json.dumps(q) for v in ["go", "went", "gone"])
        x.answer(q, responses[q["form"]])
    assert dict(Card.objects.filter(child_id=a).values_list("form", "score")) == {
        "v1": 1,
        "v2": 1,
        "v3": 0,
    }
    assert x.get("me")["home"]["used"] == 1
    report = p.get(f"stats?child_id={a}")
    assert (report["dictionary"], report["checked"], report["words"][0]["score"]) == (1, 1, 0)
    assert report["difficult"][0]["form"] == "v3" and report["difficult"][0]["last_miss"] == "went"
    assert p.get(f"attempts?child_id={a}&form=v3")["items"][0]["answers"] == ["gone"]
    assert not Card.objects.filter(child_id=b, last__isnull=False).exists()


@pytest.mark.parametrize(
    "forms,answer",
    [
        (["cut", "cut", "cut"], " CUt "),
        (["buy", "bought", "bought"], "bought"),
        (["learn", "learned", "learned"], "learnt"),
        (["read", "read", "read"], "read"),
        (["write", "wrote", "written"], "written"),
    ],
)
def test_09_variants(family, forms, answer):
    p, a, b, x, y = family
    item = {
        **GO,
        "en": forms[0],
        "forms": {k: [v] for k, v in zip(("v1", "v2", "v3"), forms, strict=True)},
        "prompts": {},
    }
    if forms[0] == "learn":
        item["forms"]["v3"].append("learnt")
    p.add([a], [item])
    for _ in range(3):
        q = x.question()
        response = answer if q["form"] == "v3" else item["forms"][q["form"]][0]
        assert forms[0] not in q["prompt"]
        assert x.answer(q, response)["correct"]
    assert not x.get("me")["home"]["due"]


def test_09_unicode_no_typos_no_extra_to_in_gap(family):
    p, a, b, x, y = family
    p.add(
        [a],
        [
            {"en": "don’t look back", "ru": "не оглядывайся"},
            {"en": "to charge", "ru": "зарядить", "prompts": {"word": "I need to ___ the battery."}},
        ],
    )
    for _ in range(2):
        q = x.question()
        if q["gap"]:
            assert x.answer(q, "to charge")["correct"] is False
        else:
            assert x.answer(q, " DONʼT    LOOK  BACK ")["correct"] is True


def test_10_score_thresholds_independent(family):
    p, a, b, x, y = family
    start = datetime(2026, 3, 1, 7, tzinfo=UTC)
    with time_machine.travel(start, tick=False) as clock:
        p.add([a, b], [WHEEL])
        for day, expected in [(0, 1), (1, 2), (8, 3), (38, 4), (39, 0)]:
            moment = start + timedelta(days=day)
            clock.move_to(moment)
            if day:
                due_now(a)
            q = x.question()
            r = x.answer(q, "wheel" if expected else "bicycle")
            assert r["score"] == expected
        card = Card.objects.get(child_id=a)
        assert card.best == 4 and set(card.milestones) == {"1", "2", "3", "4"}
        assert card.assignment.learned == start + timedelta(days=8)
        assert Card.objects.get(child_id=b).score == 0
        assert p.get(f"stats?child_id={a}&from=2026-03-09&to=2026-03-09")["first_learned"] == 1
        assert p.get(f"stats?child_id={a}&from=2026-03-10&to=2026-04-10")["first_learned"] == 0
    for score, days in [(1, 1), (2, 7), (3, 30)]:
        assert next_score(score, True, start + timedelta(days=days, seconds=-1), start) == score


def test_exposure_never_leaks_or_advances(family):
    p, a, b, x, y = family
    p.add([a], [WHEEL])
    q = x.question()
    assignment = Assignment.objects.get()
    x.post(f"personal/{assignment.id}/reveal", {}, 409)
    for path in ["me", f"words?child_id={a}", "practice/reserve"]:
        assert "wheel" not in json.dumps(x.get(path))
    x.get(f"words?child_id={b}", 404)
    x.get(f"stats?child_id={a}", 403)
    x.get(f"attempts?child_id={a}", 403)
    assert x.post("personal", {"items": [WHEEL]}) == {"errors": [], "accepted": 1}
    x.answer(q, "wheel")
    now = timezone.now()
    with time_machine.travel(now + timedelta(days=2), tick=False):
        x.post(f"personal/{assignment.id}/reveal")
        assert x.answer(x.question(), "wheel")["score"] == 1
    with time_machine.travel(now + timedelta(days=10), tick=False):
        p.get(f"words?child_id={a}")
        due_now(a)
        assert x.answer(x.question(), "wheel")["score"] == 2


def test_11_example_and_moscow(family):
    p, a, b, x, y = family
    with time_machine.travel(datetime(2026, 12, 16, 20, 35, tzinfo=UTC), tick=False) as clock:
        p.add([a], [WHEEL, GO, {"en": "daughter", "ru": "дочь"}])
        # V1 was checked earlier, outside this period.
        Assignment.objects.all().update(introduced=timezone.now())
        Card.objects.exclude(form="v1").update(due=timezone.now())
        Card.objects.filter(form="v1").update(due=timezone.now() + timedelta(days=3))
        for _ in range(4):
            q = x.question()
            if q["prompt"] == "дочь":
                x.answer(q, action="dont_know")
            else:
                x.answer(q, "wheel" if q["form"] == "word" else "went")
        clock.shift(timedelta(seconds=61))
        Card.objects.filter(form="word").update(due=timezone.now() + timedelta(hours=1))
        assert x.answer(x.question(), "gone")["correct"]
        url = f"stats?child_id={a}&from=2026-12-16&to=2026-12-16"
        r = p.get(url)
        assert (r["checked"], r["attempts"], r["first_correct"], r["first_total"]) == (3, 5, 1, 3)
        assert r["counts"] == {"correct": 3, "wrong": 1, "dont_know": 1, "hint": 0}
        assert p.get(f"attempts?child_id={a}&form=v3&result=wrong")["items"][0]["answer"] == "went"
        assert p.get(f"stats?child_id={b}")["first_total"] == 0
        clock.move_to(datetime(2026, 12, 16, 21, 0, tzinfo=UTC))
        x.answer(x.question(), action="hint")
        assert p.get(url)["attempts"] == 5
        assert p.get(f"stats?child_id={a}&from=2026-12-17&to=2026-12-17")["counts"]["hint"] == 1


def test_12_oral(family):
    p, a, b, x, y = family
    p.add([a], [WHEEL, GO, {"en": "daughter", "ru": "дочь"}])
    now = timezone.now()
    Assignment.objects.update(introduced=now)
    Card.objects.update(score=3, best=3, last=now, due=now + timedelta(days=5))
    oral = p.post(f"children/{a}/oral")
    assert len(oral["items"]) == 3
    outcomes = {
        str(row["id"]): outcome
        for row, outcome in zip(oral["items"], ["yes", "no", "skip"], strict=True)
    }
    r = p.post(f"oral/{oral['id']}", {"results": outcomes})
    assert (r["asked"], r["correct"]) == (2, 1)
    assert not Attempt.objects.exists() and OralCheck.objects.count() == 1
    assert Card.objects.get(due__lte=timezone.now()).id == oral["items"][1]["id"]
    assert p.get(f"stats?child_id={a}")["learned"] == 3


def test_13_reserve_replay_and_correction(family):
    p, a, b, x, y = family
    p.add([a, b], [GO, WHEEL])
    Assignment.objects.filter(child_id=a).update(introduced=timezone.now())
    due_now(a)
    rows = x.get("practice/reserve")
    assert len(rows) == 4 and "wheel" not in json.dumps(rows)
    q = next(i for i in rows if i["form"] == "word")
    y.answer(q, "wheel", status=404)
    assert x.answer(q, "wheel") == x.answer(q, "wheel")
    assert Attempt.objects.count() == 1 and Attempt.objects.get().question.offline
    q = x.question()
    new = {**GO, "forms": {**GO["forms"], q["form"]: ["changed"]}}
    if q["form"] == "v1":
        new["en"] = "changed"
    entry = Question.objects.get(pk=q["question_id"]).card.assignment.entry
    p.post(f"entries/{entry.id}", new)
    x.answer(q, "wrong", status=409)
    assert Attempt.objects.count() == 1
    other = next(i for i in rows if i["form"] == q["form"])
    x.answer(other, "wrong", status=409)
