"""Canonical entries, per-child assignments and the shared import pipeline."""

import hashlib
import re
import unicodedata

from django.db.models import Q
from django.utils import timezone
from ninja.errors import HttpError
from pydantic import ValidationError

from . import policy, today
from .models import Assignment, Card, Entry, Inbox, Lesson, Question, Revision
from .schemas import Word


def clean(text):
    return " ".join(
        unicodedata.normalize("NFC", text).translate(str.maketrans("‘’ʼ‛\x60", "'''''")).split()
    )


def normal(text):
    return clean(text).casefold()


def base(text):
    return re.sub(r"^to\s+", "", clean(text), flags=re.I)


def fingerprint(data):
    return hashlib.sha256(
        "\0".join((data["type"], normal(data["en"]), normal(data["ru"]))).encode()
    ).hexdigest()


def answer_list(values, infinitive=False):
    if not values or len(values) > 16:
        raise ValueError("Укажите от 1 до 16 вариантов формы")
    result = {}
    for value in values:
        value = base(value) if infinitive else clean(value)
        if len(value) > 160 or not re.search("[a-zA-Z]", value) or re.search("[а-яА-ЯёЁ]", value):
            raise ValueError("Проверьте английское написание")
        result.setdefault(normal(value), value)
    return list(result.values())


def parse(raw, personal=False):
    try:
        item = Word.model_validate(raw)
    except ValidationError as err:
        path = ".".join(map(str, err.errors()[0]["loc"]))
        raise ValueError(f"Проверьте поле {path} и длину текста") from err
    if personal and item.draft_id is not None:
        raise ValueError("Нельзя менять черновик напрямую")
    data = item.model_dump(exclude={"draft_id", "conflict"})
    verb = item.type == "irregular_verb"
    data["en"] = answer_list([item.en], verb or normal(item.en).startswith("to "))[0]
    data["ru"] = clean(item.ru)
    if not data["ru"] and not personal:
        raise ValueError("Укажите перевод")
    if data["ru"] and not re.search("[а-яА-ЯёЁ]", data["ru"]):
        raise ValueError("Укажите смысл на русском языке")
    if any(len(t) > 50 for t in item.tags):
        raise ValueError("Слишком длинная метка")
    if verb:
        if set(item.forms) != set(policy.FORMS) or item.answers:
            raise ValueError("Нужны три формы V1, V2 и V3")
        forms = {key: answer_list(item.forms[key], key == "v1") for key in policy.FORMS}
        if normal(data["en"]) != normal(forms["v1"][0]):
            raise ValueError("Начальная форма должна совпадать с V1")
    else:
        if set(item.forms) - {"word"}:
            raise ValueError("Выберите тип «Неправильный глагол»")
        forms = {"word": answer_list([data["en"], *item.answers, *item.forms.get("word", [])])}
    for variants in forms.values():
        if any(
            re.search(r"(?<!\w)" + re.escape(normal(a)) + r"(?!\w)", normal(data["ru"]))
            for a in variants
        ):
            raise ValueError("В русском задании уже есть английский ответ")
    data["forms"] = forms
    data.pop("answers")
    data["infinitive"] = verb or normal(item.en).startswith("to ")
    for key, text in item.prompts.items():
        if key not in forms or len(text) > 500 or text.count("___") != 1:
            raise ValueError("В предложении нужен один пропуск ___ для нужной формы")
        if any(
            re.search(r"(?<!\w)" + re.escape(normal(a)) + r"(?!\w)", normal(text.replace("___", " ")))
            for a in forms[key]
        ):
            raise ValueError("В предложении уже есть ответ")
    if set(item.prompts) - set(forms):
        raise ValueError("Неизвестная форма")
    return data, item.draft_id, item.conflict


def invalidate(assignment, old, new):
    changes = []
    new_prompts = []
    for key in old["forms"]:
        if old["prompts"].get(key) != new["prompts"].get(key):
            new_prompts.append(key)
        if (
            {normal(v) for v in old["forms"][key]} != {normal(v) for v in new["forms"][key]}
            or normal(old["ru"]) != normal(new["ru"])
            or (key in ("word", "v1") and old.get("infinitive") != new.get("infinitive"))
        ):
            changes.append(key)
    if not changes and not new_prompts:
        return
    affected = assignment.cards.filter(form__in=changes + new_prompts)
    Question.objects.filter(card__in=affected, status="open").update(status="stale")
    from django.db.models import F

    affected.exclude(form__in=changes).update(generation=F("generation") + 1)
    cards = assignment.cards.filter(form__in=changes)

    cards.update(
        score=0,
        state={},
        due=None,
        exposure=None,
        last=None,
        failed=False,
        generation=F("generation") + 1,
    )
    if assignment.introduced:
        cards.filter(direction="written").update(due=timezone.now())
    if assignment.adult_started:
        cards.exclude(direction="written").update(due=timezone.now())


def edit_entry(entry, item, author):
    data, _, _ = parse(item.model_dump())
    if data["type"] != entry.data["type"]:
        raise HttpError(422, "Создайте отдельную статью другого типа")
    key = fingerprint(data)
    if (
        Entry.objects.filter(family_id=entry.family_id, scope=entry.scope, fingerprint=key)
        .exclude(id=entry.id)
        .exists()
    ):
        raise HttpError(409, "Такое значение уже есть в словаре")
    if entry.data == data:
        return {"version": entry.version}
    Revision.objects.create(entry=entry, version=entry.version, data=entry.data, author=author)
    for assignment in entry.assignments.all():
        invalidate(assignment, entry.data, data)
    entry.data = data
    entry.fingerprint = key
    entry.version += 1
    entry.save()
    for a in entry.assignments.select_related("child"):
        release_additions(a.child)
    return {"version": entry.version}


def archive(assignment, active):
    assignment.active = active
    assignment.save(update_fields=["active"])
    if not active:
        Question.objects.filter(card__assignment=assignment, status="open").update(status="stale")
        Lesson.objects.filter(preview=assignment).update(preview=None)
        from django.db.models import F

        assignment.cards.update(generation=F("generation") + 1)
        release_additions(assignment.child)
    return {"active": active}


def attach(child, entry, source, set_name=""):
    if entry.family_id != child.family_id or entry.scope not in (0, child.pk):
        raise HttpError(404, "Статья недоступна")
    required = source != "child"
    assignment = Assignment.objects.filter(child=child, entry=entry).first()
    if assignment is None and required:
        # Adopt this child's personal assignment in place. Never move their history.
        assignment = (
            Assignment.objects.select_related("entry")
            .filter(child=child, entry__scope=child.id, entry__fingerprint=entry.fingerprint)
            .first()
        )
        if assignment:
            invalidate(assignment, assignment.entry.data, entry.data)
            assignment.entry = entry
    if assignment is None:
        assignment = Assignment.objects.create(
            child=child,
            entry=entry,
            sets=[set_name] if set_name else [],
            source=source,
            required=required,
        )
        Card.objects.bulk_create(
            [
                Card(child=child, assignment=assignment, form=form, direction=direction)
                for form in entry.data["forms"]
                for direction in (("written", "en_ru", "ru_en") if child.adult else ("written",))
            ]
        )
        return assignment, "assigned"
    state = "already_assigned" if assignment.active else "assigned"
    if required:
        if not assignment.required:
            assignment.source = source
        assignment.required = True
        assignment.active = True
        if set_name and set_name not in assignment.sets:
            assignment.sets = [*assignment.sets, set_name]
        assignment.save()
    return assignment, state


def validate_batch(items, children):
    parsed = []
    errors = []
    drafts = set()
    for line, item in enumerate(items, 1):
        try:
            data, draft_id, _ = parse(item)
            draft = None
            if draft_id is not None:
                if len(children) != 1 or draft_id in drafts:
                    raise ValueError("Для черновика нужен один получатель и одна строка")
                draft = Inbox.objects.filter(
                    id=draft_id, child=children[0], resolved=None, kind__in=["draft", "review"]
                ).first()
                if not draft:
                    raise ValueError("Черновик недоступен или уже обработан")
                drafts.add(draft_id)
            parsed.append((line, data, draft))
        except ValueError as err:
            errors.append({"line": line, "reason": str(err)})
    return parsed, errors


def batch(items, children, source, author, set_name="", dry_run=True):
    if not children or len({c.family_id for c in children}) != 1:
        raise HttpError(403, "Выберите профили одной семьи")
    family_id = children[0].family_id
    parsed, errors = validate_batch(items, children)
    report = {
        c.id: {"child_id": c.id, "assigned": 0, "already_assigned": 0, "promoted": 0} for c in children
    }
    summary = {
        "created_entries": 0,
        "children": list(report.values()),
        "errors": errors,
        "rows": [],
        "rejected": len(errors),
    }
    if errors and not dry_run:
        return summary
    seen = set()
    known = set()
    for line, data, draft in parsed:
        key = fingerprint(data)
        entry = Entry.objects.filter(family_id=family_id, fingerprint=key, scope=0).first()
        is_new = key not in known and entry is None
        if is_new:
            summary["created_entries"] += 1
            if not dry_run:
                entry = Entry.objects.create(
                    family_id=family_id, fingerprint=key, data=data, author=author
                )
        known.add(key)
        added = 0
        promoted = 0
        for c in children:
            present = Assignment.objects.filter(child=c, entry__fingerprint=key, active=True).first()
            if present and not present.required and (key, c.id) not in seen:
                report[c.id]["promoted"] += 1
                promoted += 1
            if dry_run:
                status = "already_assigned" if present or (key, c.id) in seen else "assigned"
            else:
                _, status = attach(c, entry, source, clean(set_name))
            seen.add((key, c.id))
            report[c.id][status] += 1
            added += int(status == "assigned")
        if draft and not dry_run:
            draft.resolved = timezone.now()
            draft.save(update_fields=["resolved"])
        summary["rows"].append(
            {
                "line": line,
                "new": is_new,
                "assigned": added,
                "promoted": promoted,
                "existing": len(children) - added,
            }
        )
    return summary


def personal_batch(child, items, author, deferred=False, focus_day=None):
    parsed = []
    errors = []
    hidden = Question.objects.filter(child=child, status="open").exists()
    active = list(Assignment.objects.select_related("entry").filter(child=child, active=True))
    for line, item in enumerate(items, 1):
        try:
            data, _, conflict = parse(item, personal=True)
            if data["ru"] and any(
                normal(a.entry.data["en"]) == normal(data["en"])
                and normal(a.entry.data["ru"]) != normal(data["ru"])
                for a in active
            ):
                if conflict == "ask" and not hidden and not deferred:
                    errors.append(
                        {"line": line, "reason": "У этого слова есть другой перевод", "conflict": True}
                    )
                elif (hidden or deferred) and conflict == "ask":
                    conflict = "review"
            parsed.append((data, conflict))
        except ValueError as err:
            errors.append({"line": line, "reason": str(err)})
    result = {"errors": errors, "added": 0, "drafts": 0, "existing": 0, "review": 0}
    if errors:
        return result
    if hidden:
        # A caller must not be able to probe membership through counts or search.
        Inbox.objects.create(
            child=child,
            kind="waiting",
            data={"items": items, "author": author, "focus_day": str(focus_day) if focus_day else None},
        )
        return {"errors": [], "accepted": len(items)}

    def mark(assignment):
        if (
            focus_day
            and str(focus_day) == timezone.localdate().isoformat()
            and assignment.active
            and (child.daily or getattr(assignment, child.started_field))
        ):
            today.select(child, assignment)
            result["marked"] = result.get("marked", 0) + 1

    for data, mode in parsed:
        if not data["ru"] or mode == "review":
            kind = "draft" if not data["ru"] else "review"
            Inbox.objects.get_or_create(child=child, kind=kind, resolved=None, data=data)
            result["drafts" if kind == "draft" else "review"] += 1
            continue
        key = fingerprint(data)
        entry = (
            Entry.objects.filter(
                Q(scope=0) | Q(scope=child.id), family_id=child.family_id, fingerprint=key
            )
            .order_by("scope")
            .first()
        )
        existing = Assignment.objects.filter(child=child, entry__fingerprint=key).first()
        if existing:
            mark(existing)
            result["existing"] += 1
            continue
        if entry is None:
            entry = Entry.objects.create(
                family_id=child.family_id, fingerprint=key, scope=child.id, data=data, author=author
            )
        assignment, _ = attach(child, entry, "child")
        mark(assignment)
        Inbox.objects.create(child=child, kind="added", data=data, assignment=assignment)
        result["added"] += 1
    return result


def release_additions(child):
    if Question.objects.filter(child=child, status="open").exists():
        return
    for held in Inbox.objects.filter(child=child, kind="waiting", resolved=None).order_by("id"):
        result = personal_batch(
            child,
            held.data["items"],
            held.data["author"],
            deferred=True,
            focus_day=held.data.get("focus_day"),
        )
        if not result["errors"]:
            held.delete()


def word_label(card):
    if not card.last:
        return "Новое" if not card.best else "Проверить снова"
    return policy.LABELS[card.score]


def score_info(assignment, show=True):
    cards = [c for c in assignment.cards.all() if c.direction in assignment.child.directions]
    now = timezone.now()
    value = min(c.score for c in cards)
    lowest = next((c for c in cards if c.score == value and c.failed), min(cards, key=lambda c: c.score))
    return {
        "id": assignment.id,
        "entry_id": assignment.entry_id,
        **(
            assignment.entry.data
            if show
            else {"ru": assignment.entry.data["ru"], "type": assignment.entry.data["type"]}
        ),
        "version": assignment.entry.version,
        "sets": assignment.sets if show else [],
        "required": assignment.required,
        "source": assignment.source,
        "active": assignment.active,
        "introduced": getattr(assignment, assignment.child.started_field),
        "learned": getattr(assignment, assignment.child.learned_field),
        "adult": assignment.child.adult,
        "created": assignment.created,
        "score": value,
        "label": word_label(lowest),
        "due": min((c.due for c in cards if c.due), default=None),
        "cards": [
            {
                "form": c.form,
                "direction": c.direction,
                "score": c.score,
                "best": c.best,
                "label": word_label(c),
                "last": c.last,
                "failed": c.failed,
                "due": c.due,
                "ready": bool(c.due and c.due <= now),
            }
            for c in cards
        ],
    }
