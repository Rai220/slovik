"""Plan a whole approach and replay its ordered prefix under one database transaction.

The phone can show the next item while offline. The service accepts only decisions
and typed text. The plan, card IDs, answer rules, scores and clock belong to Django.
"""

from datetime import timedelta
from uuid import uuid4

from django.db.models import Max
from django.utils import timezone
from ninja.errors import HttpError

from . import adult, policy, practice, schemas, today
from .catalogue import release_additions
from .models import Attempt, Card, Lesson, Question


def conflict():
    raise HttpError(409, "Занятие изменилось на другом устройстве или у родителя. Обновите задания.")


def qslot(card, question=None):
    return {
        "kind": "question" if card.direction == "written" else "adult",
        "id": str(question.id if question else uuid4()),
        "card": card.pk,
        "generation": card.generation,
        "assignment": card.assignment_id,
        "version": card.assignment.entry.version,
    }


def intro(a):
    return {"kind": "intro", "assignment": a.id, "version": a.entry.version}


def plan(child, lesson, now, due, new, left, opened, base, *, extra=None):
    """Freeze due work before new words. Never count a prefetch as exposure."""
    slots = []
    room = lesson.target - base
    previous = (
        Attempt.objects.filter(child=child, question__card__direction__in=child.directions)
        .select_related("question__card")
        .order_by("-at", "-id")
        .first()
    )
    last = previous.assignment_id if previous else None
    direction = previous.question.card.direction if previous else None
    chosen = set()
    if opened:
        slots.append(qslot(opened.card, opened))
        room -= 1
        last = opened.card.assignment_id
        direction = opened.card.direction
        chosen.add((last, opened.card.form))
    if extra == "review":
        # Cycle through the least recently attempted sides, including mastered
        # forms. An early success does not move the FSRS timestamp.
        cards = list(
            due.select_related("assignment__entry").annotate(tried=Max("question__attempt__at"))
        )
        practice.rng.shuffle(cards)
        cards.sort(
            key=lambda c: (
                c.tried is not None,
                c.tried,
                not c.failed,
                c.score,
                c.assignment.required,
                c.due,
            )
        )
    elif child.adult:
        cards = list(due.select_related("assignment__entry"))
        practice.rng.shuffle(cards)
        cards.sort(key=lambda c: adult.priority(c, now, last))
    else:
        cards = practice.order_cards(due, last)
    cards = [c for c in cards if (c.assignment_id, c.form) not in chosen]
    # Do not ask for both directions of an adult word/form immediately.
    included = set()
    reserved = 1 if lesson.preview_id else 0
    if not extra and left and room > reserved:
        # Leave room for newly submitted personal words even on a busy review day.
        personal = new.filter(required=False).count()
        reserved = max(reserved, min(left, personal, room if not cards else max(1, room - 1)))
    while room > reserved and cards:
        idx = next((i for i, c in enumerate(cards) if c.assignment_id != last), 0)
        if extra == "review":
            idx = next(
                (
                    i
                    for i, c in enumerate(cards)
                    if c.assignment_id != last and c.assignment_id not in included
                ),
                idx,
            )
        card = cards.pop(idx)
        key = (card.assignment_id, card.form)
        if key in chosen:
            continue
        slots.append(qslot(card))
        chosen.add(key)
        included.add(card.assignment_id)
        last, direction = card.assignment_id, card.direction
        room -= 1
    if room > 0 and left > 0:
        fresh = []
        if not child.adult and lesson.preview_id and not opened:
            current = (
                new.filter(pk=lesson.preview_id)
                .select_related("entry")
                .prefetch_related("cards")
                .first()
            )
            if current:
                fresh.append(current)
                new = new.exclude(id=current.id)
        fresh.extend(
            new.select_related("entry")
            .prefetch_related("cards")
            .order_by("required", "?")[: max(0, min(left, room) - len(fresh))]
        )
        groups = []
        for a in fresh:
            if child.adult:
                direction = "ru_en" if direction == "en_ru" else "en_ru"
            else:
                direction = "written"
            group = [c for c in a.cards.all() if c.direction == direction]
            practice.rng.shuffle(group)
            if group:
                groups.append((a, group))
        # Show the following introduction before checking the previous word.
        if groups and not child.adult:
            if lesson.preview_id:
                slots.insert(0, intro(groups[0][0]))
            else:
                slots.append(intro(groups[0][0]))
        first_round = True
        while groups and room:
            for i, (_, group) in enumerate(groups):
                if not room:
                    break
                if first_round and not child.adult and i + 1 < len(groups):
                    slots.append(intro(groups[i + 1][0]))
                slots.append(qslot(group.pop()))
                room -= 1
            first_round = False
            groups = [g for g in groups if g[1]]
    if not slots:
        return {}
    return {
        "id": uuid4().hex,
        **({"extra": extra} if extra else {}),
        "mode": child.adult,
        "slots": slots,
        "events": [],
        "base": base,
        "date": timezone.localdate(now).isoformat(),
        "phase": (
            "know"
            if opened and opened.decision == "know"
            else "front"
            if opened or lesson.preview_id
            else "ready"
        ),
    }


def relevant(child, slots):
    assignments = (
        child.assignments.filter(
            id__in={s["assignment"] for s in slots}, active=True, entry__family_id=child.family_id
        )
        .select_related("entry")
        .prefetch_related("cards")
    )
    by_id = {a.id: a for a in assignments}
    by_card = {
        c.id: c
        for a in by_id.values()
        for c in a.cards.all()
        if c.child_id == child.pk and c.direction in child.directions
    }
    return by_id, by_card


def valid_slot(slot, assignments, cards):
    a = assignments.get(slot["assignment"])
    if not a or a.entry.version != slot["version"]:
        return False
    if slot["kind"] == "intro":
        return True
    c = cards.get(slot["card"])
    return bool(c and c.assignment_id == a.id and c.generation == slot["generation"])


def count_questions(slots):
    return sum(s["kind"] != "intro" for s in slots)


def still_current(child, lesson, packet, opened, left):
    if not packet or packet["mode"] != child.adult:
        return False
    completed = len(packet["events"])
    pending = packet["slots"][completed:]
    if opened and (not pending or pending[0].get("id") != str(opened.id)):
        return False
    if packet["phase"] == "ready" and opened:
        return False
    if lesson.questions.filter(status="closed").count() != packet["base"] + count_questions(
        packet["slots"][:completed]
    ):
        return False
    assignments, cards = relevant(child, packet["slots"])
    if any(
        s["assignment"] not in assignments or assignments[s["assignment"]].entry.version != s["version"]
        for s in packet["slots"]
    ):
        return False
    # A lower daily limit can invalidate previously reserved introductions, even
    # after a checkpoint. Never keep offering the client an impossible plan.
    needed = {
        s["assignment"]
        for s in pending
        if not getattr(assignments[s["assignment"]], child.started_field)
    }
    if packet.get("extra") in {"new", "personal", "today"}:
        if needed and not child.daily:
            return False
        if packet.get("extra") == "personal" and any(assignments[i].required for i in needed):
            return False
    elif len(needed) > left or (needed and packet.get("extra") == "review"):
        return False
    if not child.adult:
        introductions = {s["assignment"] for s in pending if s["kind"] == "intro"}
        if introductions != needed:
            return False
        if lesson.preview_id and (not pending or pending[0] != intro(lesson.preview)):
            return False
    return all(valid_slot(s, assignments, cards) for s in pending)


def bonus_plans(child, lesson, now, upcoming, new):
    """Offer new words and an early review without starting either branch."""
    choices = []
    if child.daily:
        fresh = plan(child, lesson, now, upcoming.none(), new, child.lesson_size, None, 0, extra="new")
        if fresh:
            choices.append(fresh)
    review = plan(child, lesson, now, upcoming, new, 0, None, 0, extra="review")
    if review:
        choices.append(review)
    if len(choices) == 2:
        choices[0]["alternative"] = choices[1]
    return choices[0] if choices else {}


def fresh_choices(child, lesson, now, new, left):
    """Supplement an unstarted approach. The planned reviews keep their place."""
    packet = lesson.packet
    if packet["phase"] != "ready" or packet["base"]:
        return
    # An older app may already have cached the main packet. Extending that
    # offer must not invalidate the ID it will submit after coming online.
    previous = packet.get("options", {})
    choices = {}
    urgent = today.build(child, now, previous.get("today"))
    if urgent:
        choices["today"] = urgent
    sources = {"personal": new.filter(required=False)} if child.daily else {}
    if child.daily and not left and not packet.get("extra") and new.filter(required=True).exists():
        sources["new"] = new
    for kind, source in sources.items():
        if not source.exists():
            continue
        cached = previous.get(kind)
        if cached and still_current(child, lesson, cached, None, left):
            choices[kind] = cached
        else:
            choice = plan(
                child, lesson, now, Card.objects.none(), source, child.lesson_size, None, 0, extra=kind
            )
            if choice:
                choices[kind] = choice
    if choices != previous:
        packet["options"] = choices
        lesson.save(update_fields=["packet"])


def build(child, *, more=False):
    """Called atomically. Repeat requests reuse a plan until the queue changes."""
    now = timezone.now()
    release_additions(child)
    lesson = Lesson.objects.filter(child=child, finished=None).select_related("preview").first()
    if (
        lesson
        and lesson.packet.get("extra") == "today"
        and lesson.packet["date"] != timezone.localdate(now).isoformat()
    ):
        today.close_practice(lesson, now)
        release_additions(child)
        lesson = None
    opened = (
        Question.objects.select_related("card__assignment__entry")
        .filter(child=child, status="open")
        .first()
    )
    due, new, left, _ = practice.queue(child, now)
    regular = (left and new.exists()) or due.exists()
    upcoming = Card.objects.filter(
        child=child,
        assignment__child=child,
        assignment__active=True,
        direction__in=child.directions,
        due__gt=now,
        **{"assignment__" + child.started_field + "__isnull": False},
    )
    optional = more and not regular and ((child.daily and new.exists()) or upcoming.exists())
    if not lesson and not opened and not regular and not optional:
        return None
    if not lesson:
        lesson = practice.session_for(child)
    base = lesson.questions.filter(status="closed").count()
    if (
        base >= lesson.target
        and not opened
        and lesson.packet.get("phase") not in ("feedback", "unknown")
    ):
        practice.summary(lesson)
        if not regular and not optional:
            return None
        lesson = practice.session_for(child)
        base = 0
    packet = lesson.packet

    # No dictionary mutation is performed when planning. A ready plan may be
    # replaced when new assignments arrive or another review becomes due.
    def basis():
        key = [child.daily, child.lesson_size, left, new.count(), due.count()]
        if optional:
            key.append(upcoming.count())
        personal_count = new.filter(required=False).count()
        if personal_count:
            key.append({"personal": personal_count})
        return key

    ready = not packet or packet["phase"] == "ready"
    if ready and packet.get("extra") and not regular and not more:
        # An old client polling the same profile must not discard the offer.
        return None
    key = basis() if ready else None
    if (
        not still_current(child, lesson, packet, opened, left)
        or (ready and packet.get("basis") != key)
        or (
            packet.get("alternative")
            and not still_current(child, lesson, packet["alternative"], opened, left)
        )
    ):
        if lesson.preview_id and (not left or not new.filter(pk=lesson.preview_id).exists()):
            lesson.preview = None
            lesson.save(update_fields=["preview"])
        if not opened and not base and not lesson.preview_id:
            lesson.target = child.lesson_size
        if optional and not opened and not lesson.preview_id:
            if base:
                practice.summary(lesson)
                lesson = practice.session_for(child)
            packet = bonus_plans(child, lesson, now, upcoming, new)
        else:
            packet = plan(child, lesson, now, due, new, left, opened, base)
        if not packet:
            practice.summary(lesson)
            return None
        if packet["phase"] == "ready":
            packet["basis"] = key if key is not None else basis()
        lesson.packet = packet
        lesson.save(update_fields=["packet", "target"])
    if more and not opened and not lesson.preview_id:
        fresh_choices(child, lesson, now, new, left)
    return present(child, lesson, lesson.packet, more=more)


def present(child, lesson, p, *, more=False):
    assignments, cards = relevant(child, p["slots"])
    items = []
    for slot in p["slots"]:
        a = assignments[slot["assignment"]]
        if slot["kind"] == "intro":
            data = a.entry.data
            items.append(
                {
                    "kind": "intro",
                    "intro_id": a.pk,
                    **{
                        k: data[k]
                        for k in ("type", "en", "ru", "forms", "example", "transcription", "explanation")
                    },
                }
            )
            continue
        card = cards[slot["card"]]
        snapshot = practice.snapshot(card)
        common = {
            "kind": slot["kind"],
            "question_id": slot["id"],
            "form": card.form,
            "word": a.pk,
            "meaning": snapshot["ru"],
        }
        if child.adult:
            reverse = card.direction == "en_ru"
            items.append(
                {
                    **common,
                    "direction": card.direction,
                    "front": snapshot["answers"][0] if reverse else snapshot["ru"],
                    "solution": [snapshot["ru"]] if reverse else snapshot["answers"],
                    **({"english": snapshot["answers"]} if p.get("extra") == "today" else {}),
                }
            )
        else:
            items.append(
                {
                    **common,
                    **practice.safe_prompt(snapshot),
                    **{
                        k: snapshot[k]
                        for k in ("answers", "infinitive", "example", "explanation", "transcription")
                    },
                }
            )
    return {
        "lesson_id": lesson.id,
        "packet": p["id"],
        **({"streaks": p["streaks"], "spares": p["spares"]} if p.get("extra") == "today" else {}),
        **(
            {"options": {kind: present(child, lesson, option) for kind, option in p["options"].items()}}
            if more and p.get("options")
            else {}
        ),
        **({"extra": p["extra"]} if p.get("extra") else {}),
        **({"alternative": present(child, lesson, p["alternative"])} if p.get("alternative") else {}),
        "base": p["base"],
        "date": p["date"],
        "target": p["base"] + count_questions(p["slots"]),
        "steps": items,
        "phase": p["phase"],
        "events": p["events"],
    }


def may_introduce(lesson, child, now):
    return bool(child.daily) and (
        lesson.packet.get("extra") in {"new", "personal", "today"} or practice.queue(child, now)[2] > 0
    )


def ensure_intro(a, lesson, child, now, ack):
    if child.adult or a.introduced is not None:
        conflict()
    if not may_introduce(lesson, child, now):
        conflict()
    if ack:
        a.introduced = now
        a.save(update_fields=["introduced"])
        a.cards.filter(direction="written").update(due=now, exposure=now)
        lesson.preview = None
    else:
        if lesson.preview_id == a.pk:
            return
        lesson.preview = a
        a.cards.update(exposure=now)
    lesson.save(update_fields=["preview"])


def ensure_question(child, lesson, slot, now, seconds=0):
    opened = (
        Question.objects.select_related("card__assignment__entry")
        .filter(child=child, status="open")
        .first()
    )
    if opened:
        if (
            str(opened.id) != slot["id"]
            or opened.lesson_id != lesson.id
            or opened.card_id != slot["card"]
        ):
            conflict()
        return opened
    card = Card.objects.select_related("assignment__entry").get(pk=slot["card"], child=child)
    a = card.assignment
    if lesson.preview_id:
        conflict()
    if child.adult and not a.adult_started:
        if not may_introduce(lesson, child, now):
            conflict()
        a.adult_started = now
        a.save(update_fields=["adult_started"])
        a.cards.filter(direction=card.direction).update(due=now)
        a.cards.filter(direction="ru_en" if card.direction == "en_ru" else "en_ru").update(
            due=now + practice.policy.STEPS[-1]
        )
        card.due = now
    if (
        not getattr(a, child.started_field)
        or not card.due
        or (card.due > now and lesson.packet.get("extra") not in {"review", "today"})
        or card.generation != slot["generation"]
    ):
        conflict()
    if Question.objects.filter(pk=slot["id"]).exists():
        conflict()
    item = practice.snapshot(card)
    if lesson.packet.get("extra"):
        item["extra"] = lesson.packet["extra"]
    if child.adult:
        item["gap"] = ""
        item["direction"] = card.direction
        if card.direction == "en_ru":
            item["front"] = item["answers"][0]
            item["answers"] = [item["ru"]]
        else:
            item["front"] = item["ru"]
    return Question.objects.create(
        id=slot["id"],
        child=child,
        card=card,
        lesson=lesson,
        version=a.entry.version,
        snapshot=item,
        issued=max(lesson.started, now - timedelta(seconds=seconds)),
    )


def apply_event(child, lesson, slot, event, now):
    action = event.action
    if action != "answer" and event.answer is not None:
        raise HttpError(422, "Укажите одно действие для карточки")
    if slot["kind"] == "intro":
        if action != "intro":
            raise HttpError(422, "Сначала нужно познакомиться со словом")
        ensure_intro(child.assignments.get(pk=slot["assignment"]), lesson, child, now, True)
        return
    ensure_question(child, lesson, slot, now, event.seconds)
    qid = slot["id"]
    if child.adult:
        if action not in ("know", "dont_know", "mistake"):
            raise HttpError(422, "Для самопроверки нужен выбор")
        choice = "dont_know" if action == "dont_know" else "know"
        adult.reveal(child, schemas.RevealChoice(question_id=qid, choice=choice))
        if action != "dont_know":
            adult.finalize(adult.fetch(child, qid), child, action == "mistake")
        return action == "know"
    if action not in ("answer", "dont_know", "hint"):
        raise HttpError(422, "Нужен письменный ответ")
    feedback = practice.answer(
        child, schemas.Answer(question_id=qid, action=action, answer=event.answer)
    )
    return feedback["correct"]


def check_phase(child, slots, n, phase):
    if n > len(slots) or (phase == "done" and n != len(slots)):
        raise HttpError(422, "Неверная длина занятия")
    if phase in ("front", "know") and n == len(slots):
        raise HttpError(422, "Вопросы закончились")
    if phase == "know" and not child.adult:
        raise HttpError(422, "Выбор доступен только в режиме самопроверки")
    if phase in ("feedback", "unknown") and (
        not n or slots[n - 1]["kind"] != ("adult" if phase == "unknown" else "question")
    ):
        raise HttpError(422, "Неверная позиция занятия")


def sync(child, data):
    """Append only an ordered prefix of this child's server-selected plan.

    A lost response can be replayed as-is, including after the lesson finished.
    Never accept grades, card IDs, timestamps, recipients or due dates from the phone.
    """
    lesson = Lesson.objects.filter(pk=data.lesson_id, child=child).first()
    if not lesson:
        raise HttpError(404, "Занятие недоступно")
    p = lesson.packet
    if p and p["phase"] == "ready" and p["id"] != data.packet:
        options = [p.get("alternative"), *p.get("options", {}).values()]
        p = next((o for o in options if o and o["id"] == data.packet), {})
    if not p or p["id"] != data.packet or p["mode"] != child.adult:
        conflict()
    slots = p["slots"]
    events = [e.model_dump() for e in data.events]
    n = len(events)
    before = len(p["events"])
    drill = p.get("extra") == "today"
    if not drill or n == before:
        check_phase(child, slots, n, data.phase)
    if n < before or any(
        (a["action"], a["answer"]) != (b["action"], b["answer"])
        for a, b in zip(p["events"], events, strict=False)
    ):
        conflict()
    if data.phase == "unknown" and events[-1]["action"] != "dont_know":
        raise HttpError(422, "Неверное решение")
    replay = n == before and data.phase == p["phase"]
    now = timezone.now()
    if lesson.finished and not replay:
        conflict()
    if not replay:
        opened = Question.objects.filter(child=child, status="open").first()
        if not still_current(child, lesson, p, opened, practice.queue(child, now)[2]):
            conflict()
        if n == before and (
            p["phase"] == "know" or (p["phase"] == "front" and data.phase in ("feedback", "unknown"))
        ):
            conflict()
        # Freeze the selected option even when another device has a cached copy.
        p.pop("alternative", None)
        p.pop("options", None)
        lesson.packet = p
        if drill:
            lesson.target = policy.MAX_LESSON
        for index in range(before, n):
            if index >= len(slots):
                raise HttpError(422, "Вопросы закончились")
            slot = slots[index]
            correct = apply_event(child, lesson, slot, data.events[index], now)
            if drill and slot["kind"] != "intro":
                today.record(child, p, slot, correct)
        if drill:
            check_phase(child, slots, n, data.phase)
        if data.phase in ("front", "know"):
            slot = slots[n]
            if slot["kind"] == "intro":
                ensure_intro(child.assignments.get(pk=slot["assignment"]), lesson, child, now, False)
            else:
                ensure_question(child, lesson, slot, now)
                if data.phase == "know":
                    adult.reveal(child, schemas.RevealChoice(question_id=slot["id"], choice="know"))
        p["phase"] = data.phase
        p["events"] = events
        lesson.packet = p
        lesson.save(update_fields=["packet", "target"])
    replies = {
        str(a.question_id): a.feedback
        for a in Attempt.objects.filter(child=child, question__lesson=lesson)
    }
    response = {"packet": p["id"], "accepted": n, "phase": p["phase"], "feedback": replies}
    if data.phase == "done":
        summary = practice.summary(lesson)
        if drill:
            for word in summary["words"]:
                word["ok"] = today.finished(p["streaks"][str(word["id"])])
            summary["recalled"] = sum(word["ok"] for word in summary["words"])
        response["summary"] = {**summary, "target": summary["done"], "remaining_in_session": 0}
        if data.more or summary["home"]["available"] or summary["home"]["ongoing"]:
            response["next"] = build(child, more=data.more)
    return response
