from datetime import UTC, datetime, timedelta

import pytest
import time_machine
from conftest import GO, WHEEL
from django.utils import timezone
from test_extra_practice import configure, event, offered, sync, words

from trainer.models import Assignment, Attempt, Card, TodayGoal
from trainer.policy import MAX_LESSON

pytestmark = pytest.mark.django_db


def mark(x, pk, enabled=True, adult=False, status=200, **kw):
    return x.post(
        "practice/today",
        {
            "assignment_id": pk,
            "day": timezone.localdate().isoformat(),
            "enabled": enabled,
            "adult": adult,
            **kw,
        },
        status,
        key=False,
    )


def yes(value="wheel"):
    return {"action": "answer", "answer": value}


INTRO = {"action": "intro"}


@pytest.mark.parametrize("adult", [False, True])
def test_own_words_first_and_on_demand_after_target(family, adult):
    p, a, _, x, y = family
    configure(p, a, adult, daily=1, size=2)
    p.add([a], words(10))
    first = offered(x)
    assert not first.get("options")
    x.post("personal", {"items": [WHEEL, {"en": "uncle", "ru": "дядя"}]})
    plan = offered(x)
    own = {s.id for s in Assignment.objects.filter(child_id=a, required=False)}
    assert plan["steps"][-1]["word"] in own
    specific = plan["options"]["personal"]
    assert {q["word"] for q in specific["steps"] if "word" in q} == own
    sync(y, specific, status=404)
    result = sync(x, plan)
    assert result["summary"]["home"]["used"] == 1
    assert result["next"]["options"]["personal"]["target"] == 1
    Card.objects.filter(child_id=a, last__isnull=False).update(due=timezone.now())
    due = offered(x)
    assert due["target"] == 1 and not due.get("extra")
    assert due["options"]["new"]["target"] == 2
    one = due["options"]["personal"]
    assert one["target"] == 1 and one["steps"][-1]["word"] in own
    assert offered(x)["options"]["personal"] == one
    assert sync(x, one)["summary"]["home"]["used"] == 2
    sync(x, due, status=409)
    assert not offered(x).get("options", {}).get("personal")


def test_legacy_first_choice_is_personal(family):
    p, a, _, x, _ = family
    p.add([a], words(6))
    x.post("personal", {"items": [WHEEL]})
    assert x.next()["en"] == "wheel"


def test_personal_keeps_space_in_busy_queue(family):
    p, a, _, x, _ = family
    configure(p, a, False, daily=20, size=4)
    p.add([a], words(5))
    sync(x, offered(x))
    Card.objects.update(due=timezone.now())
    x.post("personal", {"items": [WHEEL]})
    packet = offered(x)
    assert packet["target"] == 4 and any(s.get("en") == "wheel" for s in packet["steps"])


def test_target_retry_reopen_and_receipt(family):
    p, a, _, x, y = family
    p.add([a], [WHEEL])
    pk = Assignment.objects.get().id
    mark(y, pk, status=404)
    mark(p, pk, status=403)
    state = mark(x, pk)
    drill = state["pack"]["options"]["today"]
    assert mark(x, pk)["pack"]["options"]["today"] == drill
    assert len(drill["steps"]) == 2 and drill["streaks"][str(pk)] == {"word": 0}
    assert not Attempt.objects.exists() and not state["home"]["used"]
    sync(x, drill, [INTRO, yes()], status=422)
    assert not Attempt.objects.exists() and not Assignment.objects.get().introduced
    events = [INTRO, yes()]
    sync(x, drill, events, "feedback")
    resumed = offered(x)
    assert len(resumed["steps"]) == 3 and resumed["streaks"][str(pk)]["word"] == 1
    ids = [s["question_id"] for s in resumed["steps"] if "question_id" in s]
    assert len(set(ids)) == 2 and ids[1] == drill["spares"][-1]
    events.append(yes("oops"))
    sync(x, drill, events, "front")
    assert offered(x)["streaks"][str(pk)]["word"] == 0
    events.extend([yes(), {"action": "hint"}, yes(), {"action": "dont_know"}, yes(), yes()])
    result = sync(x, drill, events)
    assert (
        result["summary"]["recalled"] == 1
        and result["summary"]["home"]["today_goals"][str(pk)]["word"] == 2
    )
    assert "today" not in result["next"].get("options", {})
    assert sync(x, drill, events)["feedback"] == result["feedback"]
    assert Attempt.objects.count() == len(events) - 1
    assert all(s.question.snapshot["extra"] == "today" for s in Attempt.objects.all())
    assert not mark(x, pk)["pack"].get("options", {}).get("today")
    assert not mark(x, pk, False)["home"]["today_goals"]


def test_multiple_words_retire_separately(family):
    p, a, _, x, _ = family
    p.add([a], [WHEEL, GO])
    for w in Assignment.objects.all():
        mark(x, w.pk)
    q = offered(x)["options"]["today"]
    assert len(q["steps"]) == 6
    values = [event(i) for i in q["steps"]]
    first = [*values, *values[2:]]
    wrong = next(idx for idx, i in enumerate(q["steps"][2:]) if i["form"] == "v3")
    first[6 + wrong] = yes("wrong")
    sync(x, q, first, "feedback")
    next_q = offered(x)
    assert len(next_q["steps"]) == len(first) + 1 and next_q["steps"][-1]["form"] == "v3"
    result = sync(x, q, [*first, yes("gone"), yes("gone")])
    assert result["summary"]["recalled"] == 2
    assert all(n == 2 for g in result["summary"]["home"]["today_goals"].values() for n in g.values())
    assert all(c.score <= 1 for c in Card.objects.all())


def test_self_check_correction_and_reverse(family):
    p, a, _, x, _ = family
    configure(p, a, True)
    p.add([a], [WHEEL])
    q = mark(x, Assignment.objects.get().pk, adult=True)["pack"]["options"]["today"]
    assert q["steps"][0]["direction"] == "en_ru"
    sync(x, q, [], "know")
    assert not Attempt.objects.exists()
    choices = [{"action": s} for s in ["know", "mistake", "dont_know", "know", "know"]]
    sync(x, q, choices[:1], "front")
    assert offered(x)["steps"][1]["direction"] == "ru_en"
    sync(x, q, choices[:2], "front")
    assert offered(x)["steps"][2]["direction"] == "en_ru"
    done = sync(x, q, choices)
    assert done["summary"]["recalled"] == 1
    assert Attempt.objects.count() == 5
    assert Attempt.objects.filter(result="wrong").count() == 1


def test_large_streak_reloads_and_never_overstates_mastery(family):
    p, a, _, x, _ = family
    p.add([a], [WHEEL])
    q = mark(x, Assignment.objects.get().pk)["pack"]["options"]["today"]
    session = sync(x, q, [INTRO] + [{"action": "dont_know"}] * (MAX_LESSON - 1) + [yes()])
    q2 = session["next"]["options"]["today"]
    assert list(q2["streaks"].values()) == [{"word": 1}]
    assert sync(x, q2, [yes()])["summary"]["recalled"] == 1
    assert Card.objects.get().score <= 1


def test_paused_daily_goal_and_new_day(family):
    p, a, _, x, _ = family
    with time_machine.travel(datetime(2026, 12, 13, 20, 59, 55, tzinfo=UTC), tick=False) as clock:
        p.add([a], [WHEEL])
        pk = Assignment.objects.get().id
        configure(p, a, False, daily=0)
        mark(x, pk, status=409)
        configure(p, a, False, daily=1)
        q = mark(x, pk)["pack"]["options"]["today"]
        sync(x, q, [INTRO, yes()], "front")
        clock.shift(timedelta(seconds=10))
        assert not x.get("me")["home"]["today_goals"]
        assert not offered(x).get("options", {}).get("today")
        assert Attempt.objects.count() == 1
        assert mark(x, pk)["home"]["today_goals"][str(pk)]["word"] == 0


def test_mark_from_add_and_pause_active_session(family):
    p, a, _, x, _ = family
    result = x.post("personal", {"items": [WHEEL], "today": timezone.localdate().isoformat()})
    assert result["marked"] == 1
    q = offered(x)["options"]["today"]
    sync(x, q, [INTRO, yes()], "front")
    pk = Assignment.objects.get().id
    mark(x, pk, False, status=409)
    assert not mark(x, pk, False, packet=q["packet"])["home"]["today_goals"]
    assert not TodayGoal.objects.exists() and Attempt.objects.count() == 1
    sync(x, q, [INTRO, yes(), yes()], status=409)


def test_switch_retains_completed_attempts_and_pending_recall(family):
    parent, a, b, x, y = family
    parent.add([a], words(4))
    personal = Assignment.objects.order_by("id").first()
    plan = offered(x)
    stop = next(i for i, s in enumerate(plan["steps"]) if s["kind"] != "intro") + 1
    events = [event(s) for s in plan["steps"][:stop]]
    sync(x, plan, events, "front")
    update = mark(x, personal.id)
    assert update["pack"]["packet"] == plan["packet"]
    assert not update["pack"].get("options")
    request = {
        "count": stop,
        "packet": plan["packet"],
        "phase": "front",
        "day": timezone.localdate().isoformat(),
        "adult": False,
    }
    endpoint = "practice/today/start"
    x.post(endpoint, {**request, "count": stop - 1}, 409)
    x.post(endpoint, {**request, "packet": "wrong"}, 409)
    y.post(endpoint, request, 409)
    parent.post(endpoint, request, 403)
    switch = x.post(endpoint, request)
    drill = switch["pack"]["options"]["today"]
    assert x.post(endpoint, request)["pack"]["options"]["today"] == drill
    assert Attempt.objects.count() == 1
    assert not switch["home"]["locked"]
    sync(x, plan, events, "done", 422)
    sync(x, drill, [], "front")
    x.post(endpoint, request, 409)
    assert offered(x)["packet"] == drill["packet"]


def test_multiple_devices_same_goals_and_no_forced_progress(family):
    p, a, _, x, _ = family
    y = p.connect(a)
    p.add([a], [WHEEL])
    pk = Assignment.objects.get().pk
    q = mark(x, pk)["pack"]["options"]["today"]
    assert offered(y)["options"]["today"]["packet"] == q["packet"]
    sync(y, q, [INTRO, yes()], "feedback")
    assert x.get("me")["home"]["today_goals"][str(pk)]["word"] == 1
    sync(x, q, [INTRO, yes(), yes()])
    assert y.get("me")["home"]["today_goals"][str(pk)]["word"] == 2
    x.post(
        "practice/today",
        {
            "assignment_id": pk,
            "enabled": True,
            "adult": False,
            "day": timezone.localdate().isoformat(),
            "streaks": {"word": 2},
        },
        422,
    )
    assert Attempt.objects.count() == 2


def test_pending_personal_is_marked_after_open_question(family):
    p, a, _, x, _ = family
    p.add([a], [WHEEL])
    q = x.question()
    result = x.post("personal", {"items": [GO], "today": timezone.localdate().isoformat()})
    assert result["accepted"] == 1
    assert not TodayGoal.objects.exists()
    x.answer(q, "wheel")
    assert TodayGoal.objects.filter(assignment__child_id=a).count() == 1
    x.post("practice/finish")
    assert len(offered(x)["options"]["today"]["steps"]) == 4
