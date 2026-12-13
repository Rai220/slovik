from collections import Counter, defaultdict
from datetime import datetime, time, timedelta

from django.conf import settings
from django.db.models import F, Min, Q
from django.utils import timezone
from ninja.errors import HttpError

from . import policy
from .catalogue import normal, score_info
from .models import Assignment, Attempt, Card, Inbox, OralCheck, Question
from .practice import rng

RESULTS = ("correct", "wrong", "dont_know", "hint")
ARTICLE_FIELDS = (
    "en",
    "ru",
    "example",
    "explanation",
    "transcription",
    "tags",
    "type",
    "prompts",
    "infinitive",
    "forms",
    "version",
)


def period(filters):
    end = filters.end or timezone.localdate()
    start = filters.start or end - timedelta(days=6)
    if start > end or start.year < 1900 or end.year > 9998:
        raise HttpError(422, "Проверьте даты начала и конца периода")
    tz = timezone.get_current_timezone()
    return (
        datetime.combine(start, time.min, tzinfo=tz),
        datetime.combine(end + timedelta(days=1), time.min, tzinfo=tz),
    )


def page(items, f):
    offset = (f.page - 1) * f.limit
    return {
        "total": len(items),
        "page": f.page,
        "limit": f.limit,
        "items": items[offset : offset + f.limit],
    }


def selected(child, f, personal=False, include_inactive=False):
    qs = (
        Assignment.objects.filter(child=child)
        .select_related("entry", "child")
        .prefetch_related("cards")
        .order_by("-created", "-id")
    )
    if not include_inactive:
        qs = qs.filter(active=True)
    if f.source in ("required", "personal"):
        qs = qs.filter(required=f.source == "required")
    elif f.source != "all":
        qs = qs.filter(source=f.source)
    if f.type != "all":
        qs = qs.filter(entry__data__type=f.type)
    if f.assignment_id is not None:
        qs = qs.filter(id=f.assignment_id)
    if personal and f.set_name:
        raise HttpError(403, "Фильтр наборов доступен родителю")
    results = []
    for a in qs:
        if f.set_name and f.set_name not in a.sets:
            continue
        if f.q:
            text = a.entry.data["ru"]
            if not personal:
                text += " " + a.entry.data["en"]
            if normal(f.q) not in normal(text):
                continue
        results.append(a)
    return results


def words(child, f, personal=False):
    assignments = selected(child, f, personal)
    result = page(assignments, f)
    result["items"] = [score_info(a, not personal) for a in result["items"]]
    locked = Question.objects.filter(child=child, status="open").exists()
    result["locked"] = locked
    result["drafts"] = (
        [
            {
                "id": d.id,
                "kind": d.kind,
                "en": d.data.get("en", ""),
                "created": d.created,
                **({} if personal else {"data": d.data}),
            }
            for d in Inbox.objects.filter(child=child, resolved=None, kind__in=["draft", "review"])
        ]
        if not personal or not locked
        else []
    )
    return result


def activity(child, assignments, filters):
    start, end = period(filters)
    qs = Attempt.objects.filter(
        child=child,
        question__card__direction__in=child.directions,
        assignment_id__in=[a.id for a in assignments],
        at__gte=start,
        at__lt=end,
    )
    if filters.form:
        qs = qs.filter(form=filters.form)
    if filters.result:
        qs = qs.filter(result=filters.result)
    return qs.select_related("question").order_by("at", "id")


def history(child, f):
    assignments = selected(child, f, include_inactive=True)
    qs = (
        activity(child, assignments, f)
        .order_by("-at", "-id")
        .select_related("assignment__entry", "question")
    )
    start = (f.page - 1) * f.limit
    rows = []
    for a in qs[start : start + f.limit]:
        q = a.question
        rows.append(
            {
                "id": a.id,
                "at": a.at,
                "assignment_id": a.assignment_id,
                "en": a.assignment.entry.data["en"],
                "form": a.form,
                "direction": q.snapshot.get("direction", "written"),
                "choice": q.decision,
                "prompt": q.snapshot.get("front", q.snapshot["ru"]),
                "gap": q.snapshot["gap"],
                "answers": q.snapshot["answers"],
                "answer": a.answer,
                "action": a.action,
                "result": a.result,
                "before": a.before,
                "after": a.after,
                "seconds": a.seconds,
                "due": a.feedback["due"],
                "offline": q.offline,
                **({"extra": q.snapshot["extra"]} if q.snapshot.get("extra") else {}),
                "version": q.version,
            }
        )
    return {"total": qs.count(), "page": f.page, "limit": f.limit, "items": rows}


def breakdown(events):
    counts = Counter(a.result for a in events)
    return {key: counts[key] for key in RESULTS}


def report(child, f):
    start, end = period(f)
    assignments = selected(child, f, include_inactive=True)
    by_word = defaultdict(list)
    daily = defaultdict(lambda: {"attempts": 0, "correct": 0, "seconds": 0})
    attempts = list(activity(child, assignments, f))
    for a in attempts:
        by_word[a.assignment_id].append(a)
        day = daily[timezone.localdate(a.at).isoformat()]
        day["attempts"] += 1
        day["correct"] += int(a.result == "correct")
        day["seconds"] += a.seconds
    rows = []
    hard = []
    for a in assignments:
        events = by_word[a.id]
        word = score_info(a)
        first = {}
        groups = defaultdict(list)
        for event in events:
            key = (
                event.form,
                event.question.snapshot.get("direction", "written") if child.adult else "written",
            )
            first.setdefault(key, event.result)
            groups[key].append(event)
        mistakes = [
            ((form + " " if form != "word" else "") + direction if child.adult else form)
            for (form, direction), result in first.items()
            if result != "correct"
        ]
        total_due = sum(1 for c in word["cards"] if c["ready"] and a.active)
        first_learned = bool(word["learned"] and start <= word["learned"] < end)
        if not a.active and not events and not first_learned and not f.include_archived:
            continue
        row = {
            **word,
            "attempts": len(events),
            "first": not mistakes if first else None,
            "missed": mistakes,
            "seconds": sum(event.seconds for event in events),
            "due_cards": total_due,
            "counts": breakdown(events),
            "first_learned": first_learned,
        }
        rows.append(row)
        for (key, direction), group in groups.items():
            failed = sum(ev.result != "correct" for ev in group)
            if failed:
                card = next(c for c in word["cards"] if c["form"] == key and c["direction"] == direction)
                hard.append(
                    {
                        "id": a.id,
                        "en": word["en"],
                        "ru": word["ru"],
                        "form": key,
                        "direction": direction,
                        "score": card["score"],
                        "failures": failed,
                        "attempts": len(group),
                        "counts": breakdown(group),
                        "answers": [word["ru"]] if direction == "en_ru" else word["forms"][key],
                        "last_miss": next(ev.answer for ev in reversed(group) if ev.result != "correct"),
                    }
                )
    hard.sort(key=lambda r: (-r["failures"], r["score"], r["en"]))
    active = [r for r in rows if r["active"]]
    count_first = sum(1 for r in rows if r["first"])
    checked = len([r for r in rows if r["attempts"]])
    return {
        "child_id": child.id,
        "name": child.name,
        "adult": child.adult,
        "from": start.date(),
        "to": (end - timedelta(days=1)).date(),
        "timezone": settings.TIME_ZONE,
        "dictionary": len(active),
        "required": sum(r["required"] for r in active),
        "personal": sum(not r["required"] for r in active),
        "checked": checked,
        "attempts": len(attempts),
        "counts": breakdown(attempts),
        "first_correct": count_first,
        "first_total": checked,
        "learned": sum(r["score"] >= policy.LEARNED for r in active),
        "month": sum(r["score"] == policy.MASTERED for r in active),
        "first_learned": sum(r["first_learned"] for r in rows),
        "due": sum(r["due_cards"] > 0 for r in active),
        "due_cards": sum(r["due_cards"] for r in active),
        "seconds": sum(a.seconds for a in attempts),
        "last": attempts[-1].at if attempts else None,
        "daily": dict(daily),
        "difficult": hard,
        "words": rows,
        "url": f"{settings.FRONTEND_URL}/parent/#progress?child={child.id}&from={start.date()}&to={(end - timedelta(days=1)).date()}",
    }


def sample(child, parent):
    qs = (
        child.assignments.filter(active=True)
        .select_related("entry", "child")
        .prefetch_related("cards")
        .annotate(low=Min("cards__score", filter=Q(cards__direction__in=child.directions)))
        .filter(low__gte=policy.LEARNED)
    )
    choices = list(qs)
    rng.shuffle(choices)
    seen = set()
    items = []
    while choices and len(items) < policy.MAX_ORAL:
        a = next((v for v in choices if set(v.sets or [""]) - seen), choices[0])
        choices.remove(a)
        seen.update(a.sets or [""])
        card = rng.choice([c for c in a.cards.all() if c.direction in child.directions])
        data = a.entry.data
        items.append(
            {
                "id": card.id,
                "assignment_id": a.id,
                "form": card.form,
                "ru": data["ru"],
                "answers": data["forms"][card.form],
                "gap": data["prompts"].get(card.form, ""),
                "sets": a.sets,
                "generation": card.generation,
            }
        )
    if not items:
        return {"items": [], "id": None}
    record = OralCheck.objects.create(child=child, parent=parent, items=items)
    return {"items": items, "id": record.id}


def save_oral(record, results):
    if record.finished:
        if record.results["outcomes"] == results:
            return record.results
        raise HttpError(409, "Проверка уже завершена")
    if set(results) != {str(item["id"]) for item in record.items}:
        raise HttpError(422, "Отметьте результат для всех слов")
    now = timezone.now()
    for item in record.items:
        if results[str(item["id"])] == "no":
            Card.objects.filter(
                id=item["id"], generation=item["generation"], child=record.child, assignment__active=True
            ).update(due=now, generation=F("generation") + 1)
    record.finished = now
    record.results = {
        "outcomes": results,
        "asked": sum(r != "skip" for r in results.values()),
        "correct": sum(r == "yes" for r in results.values()),
    }
    record.save()
    return record.results
