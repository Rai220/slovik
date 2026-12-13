from datetime import UTC, datetime, timedelta

import pytest
import time_machine
from conftest import GO, WHEEL
from django.utils import timezone

from trainer.models import Assignment, Attempt, Card, Lesson, Question

pytestmark = pytest.mark.django_db


def offered(client):
    return client.post("practice/pack", {"more": True}, key=False)["pack"]


def event(s):
    if s["kind"] == "intro":
        return {"action": "intro"}
    if s["kind"] == "adult":
        return {"action": "know"}
    return {"action": "answer", "answer": s["answers"][0]}


def sync(client, plan, events=None, phase="done", status=200, **updates):
    body = {
        "lesson_id": plan["lesson_id"],
        "packet": plan["packet"],
        "events": list(map(event, plan["steps"])) if events is None else events,
        "phase": phase,
        "more": True,
        **updates,
    }
    return client.post("practice/sync", body, status=status, key=False)


def words(n):
    return [{"en": f"word {i}", "ru": f"слово {i}"} for i in range(n)]


def configure(parent, pk, adult, daily=5, size=10):
    return parent.post(
        f"children/{pk}/settings",
        {"name": "Профиль", "daily": daily, "lesson_size": size, "adult": adult},
    )


@pytest.mark.parametrize("adult", [False, True])
def test_keep_learning_new_words_and_then_repeat(family, adult):
    parent, a, _, x, _ = family
    configure(parent, a, adult)
    parent.add([a], words(17))
    p = offered(x)
    assert p["target"] == 5 and "extra" not in p
    result = sync(x, p)
    first = result["next"]
    assert first["target"] == 10 and first["extra"] == "new"
    assert first["alternative"]["extra"] == "review"
    assert first["alternative"]["target"] == 5
    assert not x.post("practice/pack")["pack"]
    assert offered(x) == first
    home = x.get("me")["home"]
    assert home["used"] == 5 and home["limit"] == 5 and home["later"] == 12
    assert home["available"] == 0 and not home["ongoing"]
    assert Attempt.objects.count() == 5 and not Question.objects.filter(status="open").exists()
    sync(x, first, [], "front")
    resumed = offered(x)
    assert resumed["packet"] == first["packet"] and "alternative" not in resumed
    sync(x, first["alternative"], status=409)
    second = sync(x, first)
    assert second["summary"]["home"]["used"] == 15
    assert second["next"]["extra"] == "new" and second["next"]["target"] == 2
    third = sync(x, second["next"])
    assert third["summary"]["home"]["used"] == 17
    assert third["summary"]["home"]["available"] == 0
    assert third["next"]["extra"] == "review" and third["next"]["target"] == 10
    assert "alternative" not in third["next"]
    again = sync(x, third["next"])
    assert again["next"]["extra"] == "review"
    assert again["summary"]["home"]["used"] == 17
    assert sync(x, third["next"])["next"] == again["next"]
    assert parent.get(f"stats?child_id={a}")["attempts"] == 27
    history = parent.get(f"attempts?child_id={a}")["items"]
    assert sum(r.get("extra") == "new" for r in history) == 12
    assert sum(r.get("extra") == "review" for r in history) == 10
    assert Attempt.objects.count() == 27


@pytest.mark.parametrize("adult", [False, True])
def test_choose_review_instead_of_more_and_restart(family, adult):
    parent, a, _, x, other = family
    configure(parent, a, adult, daily=1)
    parent.add([a], words(12))
    new = sync(x, offered(x))["next"]
    review = new["alternative"]
    assert review["packet"] != new["packet"]
    assert new["lesson_id"] == review["lesson_id"]
    sync(other, review, status=404)
    sync(parent, review, status=403)
    sync(x, review, [], "know" if adult else "front")
    assert offered(x)["extra"] == "review"
    assert offered(x)["packet"] == review["packet"]
    sync(x, new, status=409)
    result = sync(x, review)
    assert result["summary"]["home"]["used"] == 1
    assert result["next"]["extra"] == "new"
    assert (
        Assignment.objects.filter(
            child_id=a, **{("adult_started" if adult else "introduced") + "__isnull": False}
        ).count()
        == 1
    )
    assert x.get("me")["home"]["available"] == 0
    assert not x.get("me")["home"]["ongoing"]


@pytest.mark.parametrize("adult", [False, True])
def test_everything_mastered_is_still_practicable(family, adult):
    parent, a, _, x, _ = family
    configure(parent, a, adult)
    parent.add([a], [GO, WHEEL])
    with time_machine.travel(datetime(2026, 12, 13, 8, tzinfo=UTC), tick=False) as clock:
        sync(x, offered(x))
        next_due = timezone.now() + timedelta(days=40)
        Card.objects.filter(direction__in=(["ru_en", "en_ru"] if adult else ["written"])).update(
            score=4,
            best=4,
            last=timezone.now() - timedelta(days=35),
            due=next_due,
        )
        assert x.get("me")["home"]["learned"] == 2
        for _ in range(3):
            p = offered(x)
            assert p["extra"] == "review" and p["target"] == 4
            assert {s["form"] for s in p["steps"]} == {"word", "v1", "v2", "v3"}
            assert all(s["kind"] == ("adult" if adult else "question") for s in p["steps"])
            before = list(
                Card.objects.order_by("id").values("id", "due", "last", "score", "best", "state")
            )
            result = sync(x, p)
            assert (
                list(Card.objects.order_by("id").values("id", "due", "last", "score", "best", "state"))
                == before
            )
            assert result["summary"]["recalled"] == 2
            assert result["summary"]["home"]["available"] == 0
            assert result["next"]["extra"] == "review"
            clock.shift(timedelta(seconds=2))
        assert Attempt.objects.filter(review__early=True).count() == 12
        assert not x.get("me")["home"]["due"]


@pytest.mark.parametrize("adult", [False, True])
def test_early_mistakes_are_reviewed_normally(family, adult):
    parent, a, _, x, _ = family
    configure(parent, a, adult)
    with time_machine.travel(datetime(2026, 12, 13, 8, tzinfo=UTC), tick=False) as clock:
        parent.add([a], [WHEEL])
        review = sync(x, offered(x))["next"]
        assert review["extra"] == "review"
        Card.objects.filter(child_id=a).update(score=3, best=3, due=timezone.now() + timedelta(days=30))
        incorrect = {"action": "mistake"} if adult else {"action": "answer", "answer": "miss"}
        sync(x, review, [incorrect])
        last = Attempt.objects.latest("id")
        assert last.before == 3 and last.after == 0 and last.result == "wrong"
        assert last.review["rating"] == 1 and last.question.card.failed
        due = last.question.card.due
        assert due < timezone.now() + timedelta(days=1)
        clock.move_to(due + timedelta(seconds=1))
        normal = offered(x)
        assert "extra" not in normal and normal["target"] == 1
        assert sync(x, normal)["summary"]["recalled"] == 1
        assert Attempt.objects.count() == 3


def test_pause_and_empty_dictionary_block_extra_introductions(family):
    parent, a, _, x, y = family
    assert not offered(x)
    parent.add([a], words(2))
    configure(parent, a, False, 0)
    assert not offered(x) and not Lesson.objects.exists()
    configure(parent, a, False, 1, 1)
    new = sync(x, offered(x))["next"]
    assert new["extra"] == "new"
    configure(parent, a, False, 0)
    sync(x, new, status=409)
    review = offered(x)
    assert review["extra"] == "review" and not review.get("alternative")
    assert all(s["kind"] == "question" for s in review["steps"])
    assert not offered(y)
    assert not x.get("me")["home"]["available"]
    assert x.get("me")["home"]["used"] == 1
    x.post("practice/pack", {"more": True, "adult": True}, 422)
    sync(x, review, extra="new", status=422)
    assert x.get("me")["home"]["adult"] is False
    x.post(f"children/{a}/settings", {"name": "Тест", "adult": True}, 403)


def test_today_target_resets_and_takes_priority_over_offer(family):
    parent, a, _, x, _ = family
    with time_machine.travel(datetime(2026, 12, 13, 20, 59, 58, tzinfo=UTC), tick=False) as clock:
        configure(parent, a, False, 1)
        parent.add([a], words(4))
        bonus = sync(x, offered(x))["next"]
        assert bonus["extra"] == "new" and bonus["target"] == 3
        clock.shift(timedelta(seconds=5))
        assert x.get("me")["home"]["used"] == 0
        regular = offered(x)
        assert regular["target"] == 1 and "extra" not in regular
        assert sync(x, regular)["summary"]["home"]["used"] == 1


def test_active_offer_only_and_server_decides_eligibility(family):
    parent, a, _, child, _ = family
    parent.add([a], [WHEEL])
    review = sync(child, offered(child))["next"]
    parent.post(f"assignments/{Assignment.objects.get().pk}/active", {"active": False})
    sync(child, review, status=409)
    assert not offered(child)
    assert Attempt.objects.count() == 1


def test_repeats_rotate_and_do_not_block_scheduled_work(family):
    parent, a, _, x, _ = family
    configure(parent, a, False, 3, 1)
    parent.add([a], words(3))
    p = offered(x)
    for _ in range(3):
        p = sync(x, p)["next"]
    order = []
    for _ in range(6):
        assert p["extra"] == "review"
        order.append(p["steps"][0]["word"])
        p = sync(x, p)["next"]
    assert len(set(order[:3])) == 3 and order[:3] == order[3:]
    card = Card.objects.get(assignment_id=order[-1])
    card.due = timezone.now()
    card.save(update_fields=["due"])
    scheduled = offered(x)
    assert "extra" not in scheduled
    assert scheduled["steps"][0]["word"] == card.assignment_id
    assert x.get("me")["home"]["due"] == 1


def test_early_attempt_that_becomes_due_uses_actual_schedule(family):
    parent, a, _, x, _ = family
    parent.add([a], [WHEEL])
    with time_machine.travel(datetime(2026, 12, 13, 8, tzinfo=UTC), tick=False) as clock:
        p = sync(x, offered(x))["next"]
        assert p["extra"] == "review"
        sync(x, p, [], "front")
        clock.move_to(Card.objects.get().due + timedelta(seconds=1))
        assert offered(x)["packet"] == p["packet"]
        sync(x, p)
        assert Attempt.objects.latest("id").review["rating"] == 3


def test_adult_alternates_directions_when_only_one_word_left(family):
    parent, a, _, x, _ = family
    configure(parent, a, True)
    parent.add([a], [WHEEL])
    p = offered(x)
    directions = []
    for _ in range(5):
        directions.append(p["steps"][0]["direction"])
        p = sync(x, p)["next"]
    assert directions == ["en_ru", "ru_en", "en_ru", "ru_en", "en_ru"]
