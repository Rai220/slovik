"""The server is the only grader and the only source of time."""

import random
import uuid
from datetime import timedelta
from difflib import SequenceMatcher

import fsrs
from django.core import signing
from django.db.models import Min, Q
from django.utils import timezone
from ninja.errors import HttpError

from . import policy
from . import today as daygoals
from .activity import record_first
from .catalogue import base, normal, release_additions, word_label
from .models import Attempt, Card, Inbox, Lesson, Question

rng = random.SystemRandom()
scheduler = fsrs.Scheduler(
    parameters=policy.FSRS_PARAMETERS,
    desired_retention=policy.RETENTION,
    learning_steps=policy.STEPS,
    relearning_steps=policy.RELEARN,
    enable_fuzzing=False,
)
SALT = "slovik.reserve.1"


def next_score(before, correct, at, previous):
    if not correct:
        return 0
    if before == 0:
        return 1
    if before < policy.MASTERED and previous and at - previous >= policy.INTERVALS[before]:
        return before + 1
    return before


def matches(snapshot, text):
    value = normal(text)
    if not snapshot["gap"] and snapshot["infinitive"]:
        value = base(value)
    return value in {normal(v) for v in snapshot["answers"]}


def difference(typed, reference):
    a, b = normal(typed), normal(reference)
    seq = SequenceMatcher(None, a, b, autojunk=False)
    return [{"op": tag, "typed": a[i:j], "target": b[k:m]} for tag, i, j, k, m in seq.get_opcodes()]


def queue(child, now):
    today = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
    started = child.started_field
    used = child.assignments.filter(**{started + "__gte": today}).count()
    new = child.assignments.filter(active=True, **{started: None})
    due = Card.objects.filter(
        child=child,
        assignment__active=True,
        direction__in=child.directions,
        due__lte=now,
        **{"assignment__" + started + "__isnull": False},
    )
    return due, new, max(0, child.daily - used), used


def home(child):
    now = timezone.now()
    due, new, remaining, used = queue(child, now)
    new_total = new.count()
    available = min(remaining, new_total)
    due_total = due.values("assignment_id").distinct().count()
    next_due = Card.objects.filter(
        child=child, direction__in=child.directions, assignment__active=True, due__gt=now
    ).aggregate(x=Min("due"))["x"]
    scores = child.assignments.filter(active=True).annotate(
        low=Min("cards__score", filter=Q(cards__direction__in=child.directions))
    )
    learned = scores.filter(low__gte=policy.LEARNED).count()
    lesson = Lesson.objects.filter(child=child, finished=None).first()
    tried = Attempt.objects.filter(
        child=child,
        question__card__direction__in=child.directions,
        at__gte=timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0),
    )
    return {
        "adult": child.adult,
        "name": child.name,
        "id": child.id,
        "due": due_total,
        "due_cards": due.count(),
        "new": available,
        "later": new_total - available,
        "available": available + due_total,
        "total": scores.count(),
        "learned": learned,
        "limit": child.daily,
        "used": used,
        "lesson_size": child.lesson_size,
        "checked": tried.values("assignment_id").distinct().count(),
        "correct": tried.filter(result="correct").count(),
        "attempts": tried.count(),
        "next_due": next_due,
        "reminder": child.reminder,
        "drafts": Inbox.objects.filter(child=child, kind__in=["draft", "review"], resolved=None).count(),
        "ongoing": bool(lesson and (lesson.preview_id or lesson.questions.exists())),
        "locked": Question.objects.filter(child=child, status="open").exists(),
        "server_time": now,
        "today_goals": daygoals.status(child),
    }


def snapshot(card):
    data = card.assignment.entry.data
    key = card.form
    return {
        "form": key,
        "ru": data["ru"],
        "type": data["type"],
        "gap": data["prompts"].get(key, ""),
        "answers": data["forms"][key],
        "example": data["example"],
        "explanation": data["explanation"],
        "transcription": data["transcription"] if key in ("v1", "word") else "",
        "infinitive": bool(key == "v1" or key == "word" and data.get("infinitive")),
    }


def safe_prompt(item):
    # No English lemma, example, sets, word IDs, expected answers or audio references.
    return {"form": item["form"], "type": item["type"], "prompt": item["ru"], "gap": item["gap"]}


def session_for(child):
    lesson, _ = Lesson.objects.get_or_create(
        child=child, finished=None, defaults={"target": child.lesson_size}
    )
    return lesson


def position(lesson):
    n = lesson.questions.filter(status="closed").count()
    return {
        "session_id": lesson.id,
        "target": lesson.target,
        "done": n,
        "remaining_in_session": max(0, lesson.target - n),
    }


def public_question(q):
    return {
        "kind": "question",
        "question_id": str(q.id),
        **safe_prompt(q.snapshot),
        **position(q.lesson),
    }


def summary(lesson):
    attempts = (
        Attempt.objects.filter(question__lesson=lesson)
        .select_related("assignment__entry", "question__card")
        .order_by("at", "id")
    )
    words = {}
    for a in attempts:
        word = words.setdefault(
            a.assignment_id,
            {
                "id": a.assignment_id,
                "ru": a.question.snapshot["ru"],
                "ok": True,
                "due": None,
                "forms": {},
            },
        )
        word["ok"] &= a.result == "correct"
        word["forms"][a.form] = {
            "form": a.form,
            "due": a.question.card.due,
            "label": word_label(a.question.card),
            "score": a.question.card.score,
        }
        if a.question.card.due and (not word["due"] or a.question.card.due < word["due"]):
            word["due"] = a.question.card.due
    if lesson.finished is None:
        lesson.finished = timezone.now()
        lesson.preview = None
        lesson.save(update_fields=["finished", "preview"])
    return {
        "kind": "summary",
        "words": list(words.values()),
        "recalled": sum(1 for w in words.values() if w["ok"]),
        **position(lesson),
        "home": home(lesson.child),
    }


def show_intro(lesson, assignment, now):
    data = assignment.entry.data
    lesson.preview = assignment
    lesson.save(update_fields=["preview"])
    assignment.cards.update(exposure=now)
    return {
        "kind": "intro",
        "intro_id": assignment.id,
        **{k: data[k] for k in ("type", "en", "ru", "forms", "example", "transcription", "explanation")},
        **position(lesson),
    }


def order_cards(cards, last_assignment=None):
    # Preserve priority groups, shuffling within each group and preferring another word.
    rows = list(cards.select_related("assignment__entry"))
    rng.shuffle(rows)
    rows.sort(
        key=lambda c: (
            c.last is None,
            c.assignment_id == last_assignment,
            c.assignment.required,
            c.assignment.introduced if c.last is None else 0,
        )
    )
    return rows


def advance(child, ack=None):
    now = timezone.now()
    release_additions(child)
    opened = Question.objects.select_related("lesson").filter(child=child, status="open").first()
    if child.adult:
        from .adult import advance as adult_advance

        return adult_advance(child, opened, now)
    if opened:
        return public_question(opened)
    lesson = session_for(child)
    if position(lesson)["done"] >= lesson.target:
        return summary(lesson)
    due, new, left, _ = queue(child, now)
    if lesson.preview_id:
        if not lesson.preview.active or not left:
            lesson.preview = None
            lesson.save(update_fields=["preview"])
        elif lesson.preview_id != ack:
            return show_intro(lesson, lesson.preview, now)
        else:
            viewed = lesson.preview
            viewed.introduced = now
            viewed.save(update_fields=["introduced"])
            viewed.cards.filter(direction="written").update(due=now, exposure=now)
            lesson.preview = None
            lesson.save(update_fields=["preview"])
            left -= 1
    # An introduction does not count as a test. When possible, interleave another
    # introduction before asking for the first word from memory.
    previous = (
        Attempt.objects.filter(child=child)
        .order_by("-at", "-id")
        .values_list("assignment_id", flat=True)
        .first()
    )
    cards = order_cards(due, previous)
    if left and (
        not cards
        or (
            all(c.last is None for c in cards)
            and (
                all(c.assignment_id == ack for c in cards)
                or all(c.assignment_id == previous for c in cards)
            )
        )
    ):
        candidate = new.select_related("entry").order_by("required", "?").first()
        if candidate:
            return show_intro(lesson, candidate, now)
    if not cards:
        return summary(lesson)
    card = cards[0]
    q = Question.objects.create(
        child=child,
        card=card,
        lesson=lesson,
        version=card.assignment.entry.version,
        snapshot=snapshot(card),
        issued=now,
    )
    return public_question(q)


def reserve(child):
    """Offline prompts are signed invitations. They are not open or graded questions."""
    now = timezone.now()
    if child.adult:
        return []
    until = now + timedelta(days=3)
    opened = Question.objects.filter(child=child, status="open").first()
    possible = Card.objects.filter(
        child=child,
        direction="written",
        assignment__active=True,
        assignment__introduced__isnull=False,
        due__lte=until,
    )
    if opened:
        possible = possible.exclude(pk=opened.card_id)
    rows = list(possible.select_related("assignment__entry").order_by("due")[: policy.MAX_RESERVE])
    rng.shuffle(rows)
    rows.sort(key=lambda x: x.due > now)
    tickets = []
    for card in rows:
        qid = str(uuid.uuid4())
        payload = {"id": qid, "child": child.id, "card": card.id, "generation": card.generation}
        ticket = signing.dumps(payload, salt=SALT, compress=True)
        tickets.append(
            {
                "kind": "question",
                "question_id": qid,
                "ticket": ticket,
                "opens_at": card.due,
                **safe_prompt(snapshot(card)),
            }
        )
    return tickets


def offline_question(child, qid, ticket, now):
    try:
        ref = signing.loads(ticket, salt=SALT, max_age=timedelta(days=14))
    except signing.BadSignature as exc:
        raise HttpError(409, "Срок действия задания истёк") from exc
    if ref["child"] != child.id or ref["id"] != str(qid):
        raise HttpError(404, "Задание недоступно")
    card = (
        Card.objects.select_related("assignment__entry")
        .filter(
            id=ref["card"],
            direction="written",
            child=child,
            generation=ref["generation"],
            assignment__active=True,
            assignment__introduced__isnull=False,
            due__lte=now,
        )
        .first()
    )
    if not card or Question.objects.filter(child=child, status="open").exists():
        raise HttpError(409, "Вопрос уже изменился на другом устройстве. Ответ не засчитан.")
    lesson = session_for(child)
    if lesson.preview_id:
        raise HttpError(409, "Сначала закончите знакомство со словом")
    return Question.objects.create(
        id=qid,
        child=child,
        lesson=lesson,
        card=card,
        version=card.assignment.entry.version,
        snapshot=snapshot(card),
        issued=now,
        offline=True,
    )


def answer(child, payload):
    now = timezone.now()
    text = payload.answer or ""
    if (payload.action == "answer" and not normal(text)) or (
        payload.action != "answer" and payload.answer is not None
    ):
        raise HttpError(422, "Введите ответ или выберите одно другое действие")
    try:
        qid = uuid.UUID(payload.question_id)
    except ValueError as exc:
        raise HttpError(404, "Задание недоступно") from exc
    q = (
        Question.objects.select_related("card__assignment__entry", "lesson")
        .filter(id=qid, child=child)
        .first()
    )
    if not q and payload.ticket:
        q = offline_question(child, qid, payload.ticket, now)
    if not q:
        raise HttpError(404, "Задание недоступно")
    if q.card.direction != "written":
        raise HttpError(409, "Вопрос из другого режима")
    if q.status == "closed":
        a = q.attempt
        if a.action != payload.action or a.answer != text:
            raise HttpError(409, "На вопрос уже дан другой ответ")
        if Question.objects.filter(child=child, status="open").exists():
            raise HttpError(409, "Уже открыт следующий вопрос")
        return a.feedback
    if q.status != "open" or not q.card.assignment.active:
        raise HttpError(409, "Карточка изменилась. Ответ не учитывается.")
    if Question.objects.filter(id=q.id, status="open").update(status="closed") != 1:
        raise HttpError(409, "Вопрос уже закрыт")
    card = q.card
    item = q.snapshot
    correct = payload.action == "answer" and matches(item, text)
    result = ("correct" if correct else "wrong") if payload.action == "answer" else payload.action
    before, overall, elapsed, log = review(q, child, correct, now)
    assignment = card.assignment
    reference = item["answers"][0]
    feedback = {
        "kind": "feedback",
        "question_id": str(q.id),
        "result": result,
        "correct": correct,
        "score": card.score,
        "label": word_label(card),
        "overall": overall,
        "due": card.due.isoformat(),
        "answer": text,
        "answers": item["answers"],
        "example": item["example"],
        "explanation": item["explanation"],
        "transcription": item["transcription"],
        "diff": difference(text, reference) if result == "wrong" else [],
        **safe_prompt(item),
        **position(q.lesson),
    }
    attempt = Attempt.objects.create(
        question=q,
        child=child,
        assignment=assignment,
        form=card.form,
        at=now,
        action=payload.action,
        answer=text,
        result=result,
        before=before,
        after=card.score,
        review=log,
        feedback=feedback,
        seconds=elapsed,
    )
    record_first(attempt)
    if q.offline and not feedback["remaining_in_session"]:
        q.lesson.finished = now
        q.lesson.save(update_fields=["finished"])
    release_additions(child)
    return feedback


def review(q, child, correct, now):
    """Grade scheduled practice and failures. Do not fast-forward a successful early review."""
    card = q.card
    before = card.score
    elapsed = (
        0 if q.offline else max(0, min(policy.MAX_ACTIVE_SECONDS, int((now - q.issued).total_seconds())))
    )
    if q.snapshot.get("extra") in {"review", "today"} and correct and card.due and card.due > now:
        # The attempt counts for activity and reports. Its answer was shown, so
        # the minimum gap for the next mastery step starts here.
        card.exposure = now
        card.generation += 1
        card.save(update_fields=["exposure", "generation"])
        low = card.assignment.cards.filter(direction__in=child.directions).aggregate(low=Min("score"))[
            "low"
        ]
        return before, low, elapsed, {"early": True}
    previous = max((t for t in [card.last, card.exposure] if t), default=None)
    card.score = next_score(before, correct, now, previous)
    card.best = max(card.best, card.score)
    if card.score:
        card.milestones.setdefault(str(card.score), now.isoformat())
    state = fsrs.Card.from_dict(card.state) if card.state else fsrs.Card(card_id=card.pk, due=now)
    state, log = scheduler.review_card(
        state,
        fsrs.Rating.Good if correct else fsrs.Rating.Again,
        review_datetime=now,
        review_duration=elapsed * 1000,
    )
    card.state = state.to_dict()
    card.due = state.due
    card.failed = not correct
    card.last = now
    card.exposure = now
    card.generation += 1
    card.save()
    assignment = card.assignment
    overall = assignment.cards.filter(direction__in=child.directions).aggregate(low=Min("score"))["low"]
    if not getattr(assignment, child.learned_field) and overall >= policy.LEARNED:
        setattr(assignment, child.learned_field, now)
        assignment.save(update_fields=[child.learned_field])
    return before, overall, elapsed, log.to_dict()
