"""A self-assessment is never a written answer. Each direction keeps its own FSRS card."""

import uuid
from datetime import timedelta

import fsrs
from django.db.models import F
from django.utils import timezone
from ninja.errors import HttpError

from . import policy, practice
from .activity import record_first
from .catalogue import release_additions
from .models import Attempt, Card, Lesson, Question

DIRECTIONS = ("en_ru", "ru_en")


def change_mode(child, enabled):
    now = timezone.now()
    Question.objects.filter(child=child, status="open").update(status="stale")
    Lesson.objects.filter(child=child, finished=None).update(finished=now, preview=None)
    Card.objects.filter(child=child).update(generation=F("generation") + 1)
    child.adult = enabled
    child.save(update_fields=["adult"])
    if enabled:
        # Re-entering the mode preserves every review in both directions.
        Card.objects.bulk_create(
            [
                Card(child=child, assignment_id=card.assignment_id, form=card.form, direction=d)
                for card in Card.objects.filter(child=child, direction="written")
                for d in DIRECTIONS
            ],
            ignore_conflicts=True,
        )
    release_additions(child)


def face(q):
    s = q.snapshot
    data = {
        "kind": "adult",
        "direction": s["direction"],
        "front": s["front"],
        "form": s["form"],
        "question_id": str(q.id),
        **practice.position(q.lesson),
    }
    if q.decision:
        data.update(choice=q.decision, back=s["answers"])
    return data


def priority(c, at, last):
    # For due directions, FSRS estimates the likelihood of recalling this side.
    # Put the more fragile direction first. Avoid adjacent forms when possible.
    retrievability = (
        practice.scheduler.get_card_retrievability(fsrs.Card.from_dict(c.state), current_datetime=at)
        if c.state
        else 0
    )
    return (
        c.assignment_id == last,
        c.last is None,
        round(retrievability, 4),
        not c.assignment.required,
        c.due,
    )


def advance(child, opened, now):
    if opened:
        return face(opened)
    lesson = practice.session_for(child)
    if practice.position(lesson)["done"] >= lesson.target:
        return practice.summary(lesson)
    due, new, left, _ = practice.queue(child, now)
    last = (
        Attempt.objects.filter(child=child, question__card__direction__in=DIRECTIONS)
        .select_related("question__card")
        .order_by("-at", "-id")
        .first()
    )
    candidates = list(due.select_related("assignment__entry"))
    practice.rng.shuffle(candidates)
    if candidates:
        card = min(candidates, key=lambda c: priority(c, now, last.assignment_id if last else None))
    elif left and (a := new.select_related("entry").order_by("-required", "?").first()):
        a.adult_started = now
        a.save(update_fields=["adult_started"])
        # Alternate the initial direction, then use only the separate due queues.
        first = "ru_en" if last and last.question.card.direction == "en_ru" else "en_ru"
        a.cards.filter(direction=first).update(due=now)
        a.cards.filter(direction="ru_en" if first == "en_ru" else "en_ru").update(
            due=now + policy.STEPS[-1]
        )
        card = practice.rng.choice(list(a.cards.filter(direction=first)))
    else:
        return practice.summary(lesson)
    item = practice.snapshot(card)
    item["gap"] = ""
    item["direction"] = card.direction
    if card.direction == "en_ru":
        item["front"] = item["answers"][0]
        item["answers"] = [item["ru"]]
    else:
        item["front"] = item["ru"]
    q = Question.objects.create(
        child=child,
        card=card,
        lesson=lesson,
        version=card.assignment.entry.version,
        snapshot=item,
        issued=now,
    )
    return face(q)


def fetch(child, value):
    if not child.adult:
        raise HttpError(403, "Режим самопроверки выключен")
    try:
        qid = uuid.UUID(value)
    except ValueError as exc:
        raise HttpError(404, "Вопрос недоступен") from exc
    q = (
        Question.objects.select_related("lesson", "card__assignment")
        .filter(id=qid, child=child, card__direction__in=DIRECTIONS)
        .first()
    )
    if not q:
        raise HttpError(404, "Вопрос недоступен")
    if q.status == "stale" or not q.card.assignment.active:
        raise HttpError(409, "Задание изменилось. Обновите занятие.")
    return q


def finalize(q, child, mistake):
    result = "dont_know" if q.decision == "dont_know" else "wrong" if mistake else "correct"
    if q.status == "closed":
        if q.attempt.result != result:
            raise HttpError(409, "Этот выбор уже подтверждён")
        return
    if Question.objects.filter(pk=q.id, status="open").update(status="closed") != 1:
        raise HttpError(409, "Уже подтверждено на другом устройстве")
    q.status = "closed"
    now = q.revealed_at
    before, overall, elapsed, log = practice.review(q, child, result == "correct", now)
    c = q.card
    attempt = Attempt.objects.create(
        question=q,
        child=child,
        assignment=c.assignment,
        form=c.form,
        at=now,
        action="self_error" if mistake else "self_" + q.decision,
        result=result,
        before=before,
        after=c.score,
        review=log.to_dict(),
        seconds=elapsed,
        feedback={
            "due": c.due.isoformat(),
            "overall": overall,
            "direction": c.direction,
            "choice": q.decision,
        },
    )
    record_first(attempt)
    release_additions(child)


def reveal(child, payload):
    q = fetch(child, payload.question_id)
    if q.decision:
        if q.decision != payload.choice:
            raise HttpError(409, "Решение уже принято. После «Знаю» его можно исправить.")
        if q.status == "closed" and Question.objects.filter(child=child, status="open").exists():
            raise HttpError(409, "Уже открыт следующий вопрос")
        return face(q)
    now = timezone.now()
    q.decision = payload.choice
    q.revealed_at = now
    q.save(update_fields=["decision", "revealed_at"])
    # Seeing a translation counts as exposure on the other side too.
    other = q.card.assignment.cards.filter(form=q.card.form).exclude(id=q.card_id)
    other.update(exposure=now)
    other.filter(direction__in=DIRECTIONS, due__lte=now).update(due=now + timedelta(minutes=1))
    if q.decision == "dont_know":
        finalize(q, child, False)
    return face(q)


def confirm(child, payload):
    q = fetch(child, payload.question_id)
    if not q.decision:
        raise HttpError(409, "Сначала ответьте")
    if payload.mistake and q.decision != "know":
        raise HttpError(422, "Этот ответ уже отмечен как «Не знаю»")
    finalize(q, child, payload.mistake)
    # A retry returns the current question or the same summary, without advancing twice.
    if q.lesson.finished:
        return practice.summary(q.lesson)
    return practice.advance(child)
