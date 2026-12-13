"""Today-only recall goals, independent of long-term mastery and FSRS."""

from uuid import uuid4

from django.db.models import F
from django.utils import timezone
from ninja.errors import HttpError

from . import policy
from .models import Card, Lesson, Question, TodayGoal

REQUIRED = 2


def current(child):
    goals = TodayGoal.objects.filter(
        assignment__child=child,
        assignment__active=True,
        assignment__entry__family_id=child.family_id,
        assignment__entry__version=F("version"),
        adult=child.adult,
        day=timezone.localdate(),
    )
    if not child.daily:
        goals = goals.filter(**{"assignment__" + child.started_field + "__isnull": False})
    return goals


def status(child):
    return {str(pk): counters for pk, counters in current(child).values_list("assignment_id", "streaks")}


def finished(streaks):
    return bool(streaks) and all(n >= REQUIRED for n in streaks.values())


def select(child, assignment):
    if not child.daily and not getattr(assignment, child.started_field):
        raise HttpError(409, "Новые слова поставлены на паузу родителем.")
    goal, _ = TodayGoal.objects.get_or_create(
        assignment=assignment,
        adult=child.adult,
        defaults={
            "day": timezone.localdate(),
            "version": assignment.entry.version,
            "streaks": dict.fromkeys(assignment.entry.data["forms"], 0),
        },
    )
    if goal.day != timezone.localdate() or goal.version != assignment.entry.version:
        goal.day = timezone.localdate()
        goal.version = assignment.entry.version
        goal.streaks = dict.fromkeys(assignment.entry.data["forms"], 0)
        goal.save(update_fields=["day", "version", "streaks"])
    return goal


def close_practice(lesson, now):
    """Retain all recorded attempts when the learner explicitly stops a goal."""
    Question.objects.filter(lesson=lesson, status="open").update(status="stale")
    lesson.finished = now
    lesson.preview = None
    lesson.save(update_fields=["finished", "preview"])


def toggle(child, payload):
    if payload.day != timezone.localdate() or child.adult != payload.adult:
        raise HttpError(409, "Сменился день или режим. Обнови словарь.")
    a = (
        child.assignments.select_related("entry")
        .filter(pk=payload.assignment_id, active=True, entry__family_id=child.family_id)
        .first()
    )
    if not a:
        raise HttpError(404, "Слово недоступно")
    if payload.enabled:
        select(child, a)
        return
    lesson = Lesson.objects.filter(child=child, finished=None).first()
    if lesson and str(a.id) in lesson.packet.get("streaks", {}):
        if payload.packet != lesson.packet["id"]:
            raise HttpError(409, "Тренировка открыта на другом устройстве. Обнови словарь.")
        close_practice(lesson, timezone.now())
    TodayGoal.objects.filter(assignment=a, adult=child.adult, day=payload.day).delete()


def switch(child, payload):
    """End just the confirmed ordinary approach, never grade the open card."""
    if payload.adult != child.adult or payload.day != timezone.localdate():
        raise HttpError(409, "Сменился день или режим. Обнови словарь.")
    if not any(not finished(streaks) for streaks in status(child).values()):
        raise HttpError(409, "Нет незакреплённых слов на сегодня.")
    lesson = Lesson.objects.filter(child=child, finished=None).first()
    if not lesson:
        return
    p = lesson.packet
    if p.get("phase") == "ready" and not lesson.preview_id and not lesson.questions.exists():
        return  # idempotent retry after the replayable response was lost
    if (
        p.get("id") != payload.packet
        or p.get("extra") == "today"
        or p.get("phase") != payload.phase
        or len(p.get("events", [])) != payload.count
    ):
        raise HttpError(409, "Подход изменился. Обнови данные перед переходом.")
    close_practice(lesson, timezone.now())


def build(child, now, cached):
    """One initial prompt per unfinished form. Later prompts depend on actual answers."""
    from .packets import intro, qslot, valid_slot

    goals = [
        g
        for g in current(child)
        .select_related("assignment__entry")
        .prefetch_related("assignment__cards")
        .order_by("assignment__required", "id")
        if not finished(g.streaks)
    ][: min(child.lesson_size, policy.MAX_LESSON // 2)]
    if not goals:
        return None
    streaks = {str(g.assignment_id): g.streaks.copy() for g in goals}
    assignments = {g.assignment_id: g.assignment for g in goals}
    cards = {
        (a.id, c.form, c.direction): c
        for a in assignments.values()
        for c in a.cards.all()
        if c.child_id == child.id
    }
    if cached and cached["date"] == timezone.localdate(now).isoformat() and cached["streaks"] == streaks:
        by_id = {c.id: c for c in cards.values()}
        if all(valid_slot(s, assignments, by_id) for s in cached["slots"]):
            return cached
    slots = []
    groups = []
    for goal in goals:
        a = goal.assignment
        if not child.adult and not a.introduced:
            slots.append(intro(a))
        group = []
        for form, n in goal.streaks.items():
            if n >= REQUIRED:
                continue
            direction = ("ru_en" if n else "en_ru") if child.adult else "written"
            group.append(qslot(cards[(a.id, form, direction)]))
        groups.append(group)
    # Rotate words and verb forms. If more remain at the packet boundary the
    # next packet starts from the same streaks after the receipt is persisted.
    remaining = policy.MAX_LESSON // 2
    while any(groups) and remaining:
        for group in groups:
            if group and remaining:
                slots.append(group.pop(0))
                remaining -= 1
    return {
        "id": uuid4().hex,
        "extra": "today",
        "mode": child.adult,
        "slots": slots,
        "events": [],
        "base": 0,
        "date": timezone.localdate(now).isoformat(),
        "phase": "ready",
        "streaks": streaks,
        "spares": [
            str(uuid4()) for _ in range(policy.MAX_LESSON - sum(s["kind"] != "intro" for s in slots))
        ],
    }


def record(child, packet, slot, correct):
    """The phone never sends a streak, an answer key or an extra question ID."""
    from .packets import qslot

    original = Card.objects.select_related("assignment__entry").get(pk=slot["card"], child=child)
    form = original.form
    counts = packet["streaks"][str(original.assignment_id)]
    counts[form] = counts[form] + 1 if correct else 0
    TodayGoal.objects.filter(
        assignment=original.assignment, adult=child.adult, day=packet["date"], version=slot["version"]
    ).update(streaks=counts)
    if counts[form] >= REQUIRED or not packet["spares"]:
        return
    card = original
    if child.adult:
        direction = "ru_en" if counts[form] else "en_ru"
        if card.direction != direction:
            card = original.assignment.cards.select_related("assignment__entry").get(
                child=child, form=form, direction=direction
            )
    packet["slots"].append({**qslot(card), "id": packet["spares"].pop()})
