from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest
import time_machine
from conftest import GO, WHEEL
from django.db import connections

from trainer.models import Attempt, Card

pytestmark = pytest.mark.django_db


def enable(p, a, flag=True, daily=5, lesson=10):
    return p.post(
        f"children/{a}/settings",
        {"name": "Марина", "adult": flag, "daily": daily, "lesson_size": lesson},
    )


def reveal(x, q, choice="know", status=200):
    return x.post("practice/adult/reveal", {"question_id": q["question_id"], "choice": choice}, status)


def confirm(x, q, mistake=False, status=200):
    return x.post(
        "practice/adult/confirm", {"question_id": q["question_id"], "mistake": mistake}, status
    )


def test_adult_choice_survives_restart_and_correction(family):
    p, a, b, x, y = family
    p.add([a, b], [WHEEL])
    enable(p, a)
    assert x.get("practice/state")["home"]["adult"] is True
    assert p.get("children")[0]["adult"] is True
    assert not y.get("me")["home"]["adult"]
    assert x.get("practice/reserve") == []
    q = x.next()
    assert (
        q["front"] == "wheel"
        and q["direction"] == "en_ru"
        and "back" not in q
        and "колесо" not in str(q)
    )
    assert not Attempt.objects.exists()
    confirm(x, q, status=409)
    reveal(y, q, status=403)
    reveal(p, q, status=403)
    x.answer(q, "wheel", status=409)
    flipped = reveal(x, q)
    assert flipped["back"] == ["колесо"] and flipped == reveal(x, q)
    reveal(x, q, "dont_know", status=409)
    z = p.connect(a)
    assert z.next() == flipped
    assert not Attempt.objects.exists()
    summary = confirm(z, q, True)
    assert summary["kind"] == "summary" and summary["recalled"] == 0
    assert confirm(x, q, True)["kind"] == "summary"
    confirm(x, q, False, 409)
    saved = Attempt.objects.get()
    assert saved.action == "self_error" and saved.result == "wrong" and saved.review["rating"] == 1
    assert saved.after == 0 and saved.question.card.direction == "en_ru"
    assert p.get(f"stats?child_id={a}")["counts"]["wrong"] == 1
    item = p.get(f"attempts?child_id={a}")["items"][0]
    assert item["choice"] == "know" and item["answers"] == ["колесо"] and item["direction"] == "en_ru"
    assert y.next()["kind"] == "intro"


def test_adult_direction_is_independent_and_due(family):
    p, a, b, x, y = family
    with time_machine.travel(datetime(2026, 12, 12, 15, 0, tzinfo=UTC), tick=False) as clock:
        enable(p, a)
        p.add([a], [WHEEL])
        q = x.next()
        assert reveal(x, q, "dont_know")["back"] == ["колесо"]
        assert Attempt.objects.count() == 1
        confirm(x, q, True, status=422)
        assert confirm(x, q)["kind"] == "summary"
        first = Card.objects.get(direction="en_ru")
        reverse = Card.objects.get(direction="ru_en")
        assert first.failed and first.last and not reverse.last
        assert first.due == first.last + timedelta(minutes=1)
        clock.shift(timedelta(minutes=1))
        q = x.next()
        assert q["direction"] == "en_ru"
        reveal(x, q)
        confirm(x, q)
        first.refresh_from_db()
        assert first.score == 1
        clock.shift(timedelta(minutes=9))
        r = x.next()
        assert r["direction"] == "ru_en" and r["front"] == "колесо"
        assert reveal(x, r)["back"] == ["wheel"]
        confirm(x, r)
        assert p.get(f"stats?child_id={a}")["words"][0]["score"] == 1
        assert Card.objects.get(direction="written").score == 0
        clock.shift(timedelta(days=2))
        assert x.next()["direction"] in ("ru_en", "en_ru")


def test_adult_know_alternates_and_does_not_leak_into_written(family):
    p, a, b, x, y = family
    p.add([a], [WHEEL, {"en": "train", "ru": "поезд"}])
    q = x.question()
    word = q["prompt"]
    x.answer(q, "wheel" if word == "колесо" else "train")
    enable(p, a, True, daily=2, lesson=2)
    assert p.get(f"stats?child_id={a}")["attempts"] == 0
    first = x.next()
    reveal(x, first)
    second = confirm(x, first)
    assert first["direction"] == "en_ru" and second["direction"] == "ru_en"
    assert confirm(x, first) == second
    reveal(x, second)
    result = confirm(x, second)
    assert result["kind"] == "summary" and result["recalled"] == 2
    assert p.get(f"stats?child_id={a}")["attempts"] == 2
    assert x.get("me")["home"]["used"] == 2
    enable(p, a, False)
    written = p.get(f"stats?child_id={a}")
    assert written["attempts"] == 1
    assert next(w for w in written["words"] if w["ru"] == word)["score"] == 1
    enable(p, a)
    assert p.get(f"stats?child_id={a}")["attempts"] == 2
    assert Card.objects.count() == 6


def test_adult_verb_one_word_three_independent_faces(family):
    p, a, b, x, y = family
    enable(p, a)
    p.add([a], [GO])
    q = x.next()
    for _ in range(3):
        assert q["kind"] == "adult"
        reveal(x, q)
        q = confirm(x, q, mistake=q["form"] == "v3")
    assert q["kind"] == "summary"
    r = p.get(f"stats?child_id={a}")
    assert r["checked"] == r["dictionary"] == 1
    assert r["words"][0]["score"] == 0
    assert r["difficult"][0]["form"] == "v3"
    assert x.get("me")["home"]["used"] == 1
    assert Card.objects.filter(score=1).count() == 2


@pytest.mark.django_db(transaction=True)
def test_two_devices_confirm_once(family):
    p, a, b, x, y = family
    enable(p, a)
    enable(p, b)
    p.add([a, b], [WHEEL])
    z = p.connect(a)
    q = x.next()
    reveal(y, q, status=404)
    reveal(x, q)
    gate = Barrier(2)

    def run(client):
        try:
            gate.wait(5)
            return confirm(client, q)["kind"]
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(run, [x, z])) == ["summary", "summary"]
    assert Attempt.objects.count() == 1
    assert Card.objects.get(child_id=a, direction="en_ru").score == 1
    assert not Card.objects.filter(child_id=b, last__isnull=False).exists()
