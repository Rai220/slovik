import secrets
from datetime import timedelta
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.db.models import Exists, OuterRef
from django.http import JsonResponse
from django.utils import timezone
from django.utils.crypto import salted_hmac
from ninja import Query
from ninja.errors import HttpError

from . import activity, catalogue, policy, practice, push, reports, schemas, security
from .models import (
    AccessCode,
    AgentKey,
    Assignment,
    Child,
    Device,
    Entry,
    FamilyInvite,
    Inbox,
    Lesson,
    OralCheck,
    Question,
    Subscription,
)
from .openapi import CompactJSON, FamilyAPI
from .security import once, principal, profiles, recipients, require, target

api = FamilyAPI(
    title="Словик · Семейный тренажёр",
    version="1.2.0",
    renderer=CompactJSON(),
    auth=security.Access(),
    docs_url=None,
    description="Используйте Authorization: Bearer. Для записи импорта передавайте Idempotency-Key. Доступ ограничен выданными профилями. Ошибки 400 — формат, 401 — вход, 403 — права, 404 — объект, 409 — конфликт, 422 — поля, 429 — лимит.",
)


def profile_info(c):
    return {
        "adult": c.adult,
        "id": c.id,
        "name": c.name,
        "daily": c.daily,
        "lesson_size": c.lesson_size,
        "reminder": c.reminder,
    }


def reject(errors):
    raise HttpError(422, str(errors))


@api.get("/health", auth=None, tags=["Сервис"])
def health(request):
    return {"ok": True, "version": "1.2"}


@api.post("/login", auth=None, tags=["Доступ"])
def login(request, payload: schemas.Login):
    """Привязать устройство бессрочным одноразовым кодом ученика или личным ключом родителя."""
    return security.login(request, payload)


@api.post("/logout", tags=["Доступ"])
@transaction.atomic
def logout(request):
    device = require(request, "child", "parent")
    security.revoke(Device.objects.filter(pk=device.pk))
    return {"ok": True}


@api.get("/me", tags=["Доступ"])
def me(request):
    d = require(request, "child", "parent")
    meta = {
        "device_id": d.id,
        "role": d.role,
        "timezone": settings.TIME_ZONE,
        "defaults": {
            "daily": policy.NEW_PER_DAY,
            "lesson_size": policy.LESSON_SIZE,
            "reminder": policy.DEFAULT_REMINDER,
        },
    }
    if d.child_id:
        meta["home"] = practice.home(d.child)
    return meta


@api.get("/children", tags=["Профили"])
def children(request):
    require(request, "parent", "hermes")
    return [profile_info(c) for c in profiles(request, None).order_by("id")]


@api.post("/children", tags=["Профили"])
@transaction.atomic
def create_child(request, payload: schemas.Profile):
    parent = require(request, "parent")

    def save():
        child = Child.objects.create(
            family=parent.family, **payload.model_dump(exclude_none=True, exclude={"activity_ids"})
        )
        activity.set_scope(child, payload.activity_ids)
        return profile_info(child)

    return once(request, save) if request.headers.get("Idempotency-Key") else save()


@api.post("/children/{child_id}/settings", tags=["Профили"])
@transaction.atomic
def configure(request, child_id: int, payload: schemas.Profile):
    require(request, "parent")
    child = target(request, child_id)
    if payload.adult is not None and payload.adult != child.adult:
        from .adult import change_mode

        change_mode(child, payload.adult)
    for key, value in payload.model_dump(exclude_none=True, exclude={"activity_ids"}).items():
        setattr(child, key, value)
    child.save()
    activity.set_scope(child, payload.activity_ids)
    return profile_info(child)


@api.post("/children/{child_id}/disable", tags=["Профили"])
@transaction.atomic
def disable_child(request, child_id: int, payload: schemas.Archive):
    parent = require(request, "parent")
    child = Child.objects.filter(family=parent.family, pk=child_id).first()
    if not child:
        raise HttpError(404, "Профиль недоступен")
    child.active = payload.active
    child.save()
    if not child.active:
        activity.suspend(child)
        security.revoke(Device.objects.filter(child=child))
        AccessCode.objects.filter(child=child).delete()
    return {"active": child.active}


@api.post("/children/{child_id}/code", tags=["Доступ"])
@transaction.atomic
def pair(request, child_id: int):
    require(request, "parent")
    return security.issue(target(request, child_id))


@api.get("/children/{child_id}/code", tags=["Доступ"])
def read_code(request, child_id: int):
    require(request, "parent")
    return security.existing_code(target(request, child_id))


@api.post("/children/{child_id}/code/revoke", tags=["Доступ"])
@transaction.atomic
def cancel_code(request, child_id: int):
    """Отменить неиспользованный код, не завершая уже открытые сеансы."""
    require(request, "parent")
    AccessCode.objects.filter(child=target(request, child_id)).delete()
    return {"ok": True}


@api.post("/children/{child_id}/discard-empty", tags=["Профили"])
@transaction.atomic
def discard_empty(request, child_id: int, payload: schemas.EmptyProfile):
    """Удалить только отключённый пустой профиль, созданный по ошибке."""
    parent = require(request, "parent")
    child = Child.objects.filter(
        pk=child_id, active=False, family_id=parent.family_id, name=payload.name
    ).first()
    if not child:
        raise HttpError(404, "Профиль недоступен")
    if (
        child.assignments.exists()
        or child.inbox.exists()
        or child.device_set.filter(revoked=False).exists()
        or Entry.objects.filter(family_id=parent.family_id, scope=child.id).exists()
        or child.lesson_set.exists()
        or child.oralcheck_set.exists()
        or child.attempt_set.exists()
        or child.question_set.exists()
        or child.card_set.exists()
    ):
        raise HttpError(409, "Профиль содержит данные и останется приостановленным")
    child.delete()
    return {"ok": True}


@api.get("/family-invites", tags=["Семьи"])
def pending_invites(request):
    """Только ещё не использованные приглашения. Действующие семьи не перечисляются."""
    actor = security.owner(request)
    return list(actor.family.pending_invitations.order_by("-created").values("id", "note", "created"))


@api.post("/family-invites", tags=["Семьи"])
@transaction.atomic
def create_family(request, payload: schemas.NewFamilyInvite):
    """Создать отдельную семью с одноразовым приглашением без срока действия."""
    return security.new_invite(security.owner(request), payload.note)


@api.get("/family-invites/{invite_id}/link", tags=["Семьи"])
def pending_link(request, invite_id: UUID):
    actor = security.owner(request)
    pending = actor.family.pending_invitations.filter(
        pk=invite_id, destination__key_digest__isnull=True
    ).first()
    if not pending:
        raise HttpError(404, "Приглашение уже использовано или отозвано")
    return security.invitation_info(pending)


@api.post("/family-invites/{invite_id}/cancel", tags=["Семьи"])
@transaction.atomic
def cancel_invite(request, invite_id: UUID):
    parent = security.owner(request)
    pending = (
        FamilyInvite.objects.select_related("destination")
        .filter(pk=invite_id, issuer_id=parent.family_id, destination__key_digest__isnull=True)
        .first()
    )
    if not pending:
        raise HttpError(404, "Неиспользованное приглашение не найдено")
    pending.destination.delete()
    return {"ok": True}


@api.post("/family-invites/check", auth=None, tags=["Семьи"])
@transaction.atomic
def check_invite(request, payload: schemas.InspectFamilyInvite):
    """Проверить приглашение без активации или выдачи чьих-либо данных."""
    fp = security.throttle(request)
    if not FamilyInvite.objects.filter(
        digest=security.invite_digest(payload.invite), destination__key_digest__isnull=True
    ).exists():
        return security.invalid(
            fp,
            "Приглашение отозвано, уже использовано или неверно. Для повторного входа используйте личный ключ.",
        )
    return {"valid": True}


@api.post("/family-invites/activate", auth=None, tags=["Семьи"])
def activate_family(request, payload: schemas.ActivateFamily):
    """Привязать ключ нового администратора. Необходим выданный владельцем код."""
    return security.activate(request, payload)


@api.get("/devices", tags=["Доступ"])
def devices(request):
    parent = require(request, "parent")
    rows = Device.objects.filter(
        family=parent.family, revoked=False, expires__gt=timezone.now()
    ).annotate(family_push=Exists(push.activity_subscriptions().filter(device_id=OuterRef("pk"))))
    return {
        "devices": list(
            rows.values("id", "child_id", "label", "seen", "created", "expires", "family_push")
        ),
        "disabled": list(Child.objects.filter(family=parent.family, active=False).values("id", "name")),
    }


@api.post("/devices/{device_id}/push-test", tags=["Уведомления"])
def family_push_test(request, device_id: int):
    """Родитель может проверить подписку получателя семейных уведомлений."""
    parent = require(request, "parent")
    subscription = (
        push.activity_subscriptions()
        .filter(device__family_id=parent.family_id, device_id=device_id)
        .first()
    )
    if not subscription:
        raise HttpError(404, "Семейные уведомления на этом устройстве недоступны")
    return push.test_device(subscription.device)


@api.post("/devices/{device_id}/revoke", tags=["Доступ"])
@transaction.atomic
def revoke(request, device_id: int):
    parent = require(request, "parent")
    security.revoke(Device.objects.filter(family=parent.family, pk=device_id))
    return {"ok": True}


@api.get("/keys", tags=["Hermes"])
def keys(request):
    parent = require(request, "parent")
    return [
        {
            "id": key.id,
            "name": key.name,
            "child_ids": list(
                key.children.filter(family_id=parent.family_id).values_list("id", flat=True)
            ),
            "read": key.read,
            "write": key.write,
            "created": key.created,
        }
        for key in AgentKey.objects.filter(family=parent.family, revoked=False)
    ]


@api.post("/keys", tags=["Hermes"])
@transaction.atomic
def create_key(request, payload: schemas.Key):
    parent = require(request, "parent")
    kids = recipients(request, payload.child_ids)
    if not (payload.read or payload.write) or not payload.name.strip():
        raise HttpError(422, "Укажите название и хотя бы одно право")
    token = "sh_" + secrets.token_urlsafe(36)
    key = AgentKey.objects.create(
        family=parent.family,
        digest=security.digest(token),
        name=payload.name,
        read=payload.read,
        write=payload.write,
    )
    key.children.set(kids)
    return {"id": key.id, "token": token}


@api.post("/keys/{key_id}/revoke", tags=["Hermes"])
@transaction.atomic
def revoke_key(request, key_id: int):
    parent = require(request, "parent")
    AgentKey.objects.filter(family=parent.family, id=key_id).update(revoked=True)
    return {"ok": True}


def batch_result(request, payload, kids, items):
    def run():
        return catalogue.batch(
            items, kids, request.auth.role, principal(request), payload.set_name, payload.dry_run
        )

    result = run() if payload.dry_run else once(request, run)
    if result["errors"] and not payload.dry_run:
        return JsonResponse(result, status=422)
    return result


@api.post("/words/batch", tags=["Словарь"])
@transaction.atomic
def batch(request, payload: schemas.Batch):
    """Предпросмотр без изменений по умолчанию. Для dry_run=false обязателен Idempotency-Key."""
    return batch_result(request, payload, recipients(request, payload.child_ids), payload.items)


def raw_item(data):
    result = {k: v for k, v in data.items() if k != "infinitive"}
    if result["type"] == "word":
        result["answers"] = result.pop("forms")["word"][1:]
        if data.get("infinitive"):
            result["en"] = "to " + result["en"]
    return result


@api.post("/assignments", tags=["Словарь"])
@transaction.atomic
def assign(request, payload: schemas.Assign):
    kids = recipients(request, payload.child_ids)
    entries = Entry.objects.filter(family_id=request.auth.family_id, scope=0).in_bulk(payload.entry_ids)
    if len(entries) != len(set(payload.entry_ids)):
        raise HttpError(404, "Статья недоступна")
    return batch_result(request, payload, kids, [raw_item(entries[i].data) for i in payload.entry_ids])


@api.get("/catalogue", tags=["Словарь"])
def catalogue_list(request):
    require(request, "parent")
    return [
        {"id": entry.id, "scope": entry.scope, **entry.data, "version": entry.version}
        for entry in Entry.objects.filter(family_id=request.auth.family_id, scope=0).order_by("-created")
    ]


@api.post("/entries/{entry_id}", tags=["Словарь"])
@transaction.atomic
def edit(request, entry_id: int, payload: schemas.Word):
    require(request, "parent")
    entry = Entry.objects.filter(family_id=request.auth.family_id, pk=entry_id).first()
    if not entry:
        raise HttpError(404, "Статья недоступна")
    try:
        return catalogue.edit_entry(entry, payload, principal(request))
    except ValueError as err:
        raise HttpError(422, str(err)) from err


@api.post("/assignments/{assignment_id}/active", tags=["Словарь"])
@transaction.atomic
def set_active(request, assignment_id: int, payload: schemas.Archive):
    parent = require(request, "parent")
    obj = Assignment.objects.filter(pk=assignment_id, child__family=parent.family).first()
    if not obj:
        raise HttpError(404, "Назначение недоступно")
    return catalogue.archive(obj, payload.active)


@api.post("/personal", tags=["Словарь"])
@transaction.atomic
def personal(request, payload: schemas.Personal):
    child = require(request, "child").child

    def add():
        return catalogue.personal_batch(
            child, payload.items, principal(request), focus_day=payload.today
        )

    result = once(request, add)
    if not result["errors"] and Question.objects.filter(child=child, status="open").exists():
        return {"errors": [], "accepted": len(payload.items)}
    return result


@api.post("/personal/flag", tags=["Словарь"])
@transaction.atomic
def flag(request, payload: schemas.Flag):
    child = require(request, "child").child
    a = child.assignments.filter(id=payload.assignment_id, active=True).first()
    if not a:
        raise HttpError(404, "Слово недоступно")
    Inbox.objects.create(child=child, kind="error", assignment=a, data={"message": payload.message})
    return {"ok": True}


@api.get("/inbox", tags=["Словарь"])
def inbox(request):
    require(request, "parent")
    return [
        {
            "id": n.id,
            "child_id": n.child_id,
            "kind": n.kind,
            "data": n.data,
            "assignment_id": n.assignment_id,
            "entry_id": n.assignment.entry_id if n.assignment_id else None,
            "word": n.assignment.entry.data if n.assignment_id else None,
            "created": n.created,
        }
        for n in Inbox.objects.select_related("assignment__entry")
        .filter(child__in=profiles(request), resolved=None)
        .exclude(kind="waiting")
        .order_by("-created")
    ]


@api.post("/inbox/{item_id}/resolve", tags=["Словарь"])
@transaction.atomic
def resolve(request, item_id: int):
    require(request, "parent")
    Inbox.objects.filter(child__in=profiles(request), pk=item_id, resolved=None).exclude(
        kind="waiting"
    ).update(resolved=timezone.now())
    return {"ok": True}


@api.post("/personal/{assignment_id}/reveal", tags=["Словарь"])
@transaction.atomic
def reveal(request, assignment_id: int):
    child = require(request, "child").child
    if Question.objects.filter(child=child, status="open").exists():
        raise HttpError(409, "Сначала завершите вопрос. Подсказка сбросит балл этой формы.")
    obj = child.assignments.filter(id=assignment_id, active=True).select_related("entry").first()
    if not obj:
        raise HttpError(404, "Слово недоступно")
    obj.cards.update(exposure=timezone.now())
    return catalogue.score_info(obj)


@api.post("/practice/next", tags=["Занятия"])
@transaction.atomic
def advance(request, payload: schemas.Advance):
    """Вернуть открытый вопрос или начать новый. После знакомства передайте ack_intro."""
    child = require(request, "child").child
    return practice.advance(child, payload.ack_intro)


@api.post("/practice/answer", tags=["Занятия"])
@transaction.atomic
def answer(request, payload: schemas.Answer):
    """Один вопрос, одна попытка. Повтор идентичного ответа безопасен."""
    child = require(request, "child").child
    if child.adult:
        raise HttpError(409, "Профиль перешёл во взрослый режим. Обновите занятие.")
    return practice.answer(child, payload)


@api.get("/practice/reserve", tags=["Занятия"])
def reserve(request):
    return practice.reserve(require(request, "child").child)


@api.post("/practice/finish", tags=["Занятия"])
@transaction.atomic
def finish(request):
    child = require(request, "child").child
    if Question.objects.filter(child=child, status="open").exists():
        raise HttpError(409, "Сначала завершите вопрос")
    lesson = Lesson.objects.filter(child=child, finished=None).first()
    if not lesson:
        lesson = Lesson.objects.filter(child=child).order_by("-id").first() or practice.session_for(
            child
        )
    return practice.summary(lesson)


@api.get("/words", tags=["Словарь"])
def words(request, filters: Query[schemas.Filters]):
    """Назначения, формы, наборы, рейтинги и черновики. Ребёнок открывает эталон отдельно."""
    child = target(request, filters.child_id)
    return reports.words(child, filters, request.auth.role == "child")


@api.get("/stats", tags=["Прогресс"])
def stats(request, filters: Query[schemas.Filters]):
    """Календарные дни, обе границы включены. Даты в формате YYYY-MM-DD."""
    require(request, "parent", "hermes")
    return reports.report(target(request, filters.child_id), filters)


@api.get("/attempts", tags=["Прогресс"])
def attempts(request, filters: Query[schemas.Filters]):
    require(request, "parent", "hermes")
    return reports.history(target(request, filters.child_id), filters)


@api.get("/difficult", tags=["Прогресс"])
def difficult(request, filters: Query[schemas.Filters]):
    require(request, "parent", "hermes")
    return reports.page(reports.report(target(request, filters.child_id), filters)["difficult"], filters)


@api.post("/children/{child_id}/oral", tags=["Проверка"])
@transaction.atomic
def oral(request, child_id: int):
    parent = require(request, "parent")
    return reports.sample(target(request, child_id), parent)


@api.get("/children/{child_id}/oral", tags=["Проверка"])
def oral_history(request, child_id: int):
    require(request, "parent")
    return list(
        OralCheck.objects.filter(child=target(request, child_id), finished__isnull=False)
        .order_by("-finished")
        .values("id", "finished", "items", "results")[:20]
    )


@api.post("/oral/{check_id}", tags=["Проверка"])
@transaction.atomic
def oral_finish(request, check_id: int, payload: schemas.OralResults):
    parent = require(request, "parent")
    check = OralCheck.objects.filter(pk=check_id, parent=parent).first()
    if not check:
        raise HttpError(404, "Проверка недоступна")
    return reports.save_oral(check, payload.results)


@api.get("/push", tags=["Уведомления"])
def push_config(request):
    device = require(request, "child")
    return {
        "key": push.public_key(),
        "enabled": Subscription.objects.filter(device=device).exists(),
        "reminder": device.child.reminder,
    }


@api.post("/push", tags=["Уведомления"])
@transaction.atomic
def subscribe(request, payload: schemas.Push):
    return push.subscribe(require(request, "child"), payload)


@api.post("/push/disable", tags=["Уведомления"])
@transaction.atomic
def unsubscribe(request):
    device = require(request, "child")
    activity.cancel_queue(Device.objects.filter(pk=device.pk))
    Subscription.objects.filter(device=device).delete()
    return {"enabled": False}


@api.post("/push/test", tags=["Уведомления"])
def push_test(request):
    return push.test_device(require(request, "child"))


@api.post("/push/activity", tags=["Уведомления"])
@transaction.atomic
def activity_options(request, payload: schemas.ActivityOptions):
    """Получатель меняет только время и виды уведомлений. Доступ открывает родитель."""
    device = require(request, "child")
    activity.update_options(device.child, payload)
    return activity.today(device.child)


@api.get("/practice/state", tags=["Занятия"])
def child_state(request, with_activity: bool = False):
    """Optional family status is for display only. Exclude it from local offline storage."""
    return learner_state(require(request, "child").child, with_activity, legacy=True)


def learner_state(child, with_activity, legacy=False):
    question = None
    if legacy and not child.adult:
        question = Question.objects.filter(child=child, status="open").select_related("lesson").first()
    assignments = (
        child.assignments.filter(active=True)
        .select_related("entry")
        .prefetch_related("cards")
        .order_by("-created")
    )
    return {
        "home": practice.home(child),
        **({"activity": activity.today(child)} if with_activity else {}),
        "timezone": settings.TIME_ZONE,
        "question": practice.public_question(question) if question and not child.adult else None,
        "reserve": practice.reserve(child) if legacy else [],
        "words": [catalogue.score_info(a, False) for a in assignments],
    }


@api.get("/parent/state", tags=["Профили"])
def parent_state(request):
    parent = require(request, "parent")
    return {
        "profiles": [
            {
                **profile_info(c),
                "has_code": c.has_code,
                "activity_ids": list(activity.learner_scope(c).values_list("id", flat=True))
                if c.adult
                else [],
            }
            for c in profiles(request)
            .annotate(has_code=Exists(AccessCode.objects.filter(child_id=OuterRef("pk"))))
            .order_by("id")
        ],
        "can_invite": parent.family.can_invite,
        "inbox": inbox(request),
        "timezone": settings.TIME_ZONE,
        "device_id": parent.id,
        "defaults": {
            "daily": policy.NEW_PER_DAY,
            "lesson_size": policy.LESSON_SIZE,
            "reminder": policy.DEFAULT_REMINDER,
        },
        "today": timezone.localdate().isoformat(),
    }


@api.get("/family", tags=["Прогресс"])
def family_report(request, filters: Query[schemas.Filters]):
    """Сводка по всем активным детям либо по выбранному профилю (0 – все)."""
    require(request, "parent")
    kids = (
        profiles(request).order_by("id") if not filters.child_id else [target(request, filters.child_id)]
    )
    return [reports.report(c, filters) for c in kids]


@api.get("/starter", tags=["Словарь"])
def starter(request):
    require(request, "parent", "hermes")
    if request.auth.role == "hermes" and not request.auth.write:
        raise HttpError(403, "Нужно право импорта")
    from .starter import starter_words

    return starter_words()


@api.post("/practice/adult/reveal", tags=["Самопроверка"])
@transaction.atomic
def adult_reveal(request, payload: schemas.RevealChoice):
    """Сохранить предварительный выбор и показать перевод. Расписание ещё не меняется."""
    from .adult import reveal

    return reveal(require(request, "child").child, payload)


@api.post("/practice/adult/confirm", tags=["Самопроверка"])
@transaction.atomic
def adult_confirm(request, payload: schemas.ConfirmChoice):
    """Подтвердить ответ или отметить ошибку. Один пересчёт FSRS и следующий вопрос."""
    from .adult import confirm

    return confirm(require(request, "child").child, payload)


@api.get("/parent/dashboard", tags=["Профили"])
def dashboard(request, filters: Query[schemas.Dashboard]):
    """One round trip per screen. Do not transport the full dictionary for the home counters."""
    parent = require(request, "parent")
    family = parent_state(request)
    data = {"family": family, "reports": [], "sets": []}
    if filters.view == "access":
        family["access"] = {
            **devices(request),
            "keys": keys(request),
            "invites": pending_invites(request) if parent.family.can_invite else [],
        }
        return data
    if filters.view == "edit":
        return data
    if filters.period != "custom":
        today = timezone.localdate()
        filters.start = today - timedelta(days={"today": 0, "week": 6, "month": 29}[filters.period])
        filters.end = today
    elif not filters.start or not filters.end:
        raise HttpError(422, "Укажите обе границы периода")
    if filters.child_id and not any(c["id"] == filters.child_id for c in family["profiles"]):
        raise HttpError(404, "Профиль недоступен")
    summaries = family_report(request, filters)
    data["sets"] = sorted(
        {label for report in summaries for word in report["words"] for label in word["sets"]}
    )
    if filters.view == "home":
        for report in summaries:
            report.update(words=[], difficult=[], daily={})
    data["reports"] = summaries
    if filters.compact:
        # An entry can be assigned to multiple children. Send its text just once,
        # keeping grades, forms in progress, sets and history per assignment.
        articles = {}
        for report in summaries:
            for word in report["words"]:
                article = {key: word.pop(key) for key in reports.ARTICLE_FIELDS if key in word}
                articles[word["entry_id"]] = article
        data["articles"] = articles
        revision = salted_hmac(
            "slovik.dashboard.v1",
            api.renderer.render(request, data, response_status=200),
            algorithm="sha256",
        ).hexdigest()[:32]
        if revision == filters.known:
            return {"unchanged": True}
        data["revision"] = revision
    return data


@api.post("/practice/pack", tags=["Занятия"])
@transaction.atomic
def practice_pack(request, payload: schemas.PackOptions | None = None):
    """План подхода и эталоны своего профиля. Загрузка не даёт баллов и не расходует лимит."""
    from . import packets

    child = require(request, "child").child
    plan = packets.build(child, more=bool(payload and payload.more))
    return {**learner_state(child, with_activity=True), "pack": plan}


@api.post("/practice/today", tags=["Занятия"])
@transaction.atomic
def today_selection(request, payload: schemas.TodaySelection):
    """Поставить или снять отметку в собственном словаре и вернуть текущий подход."""
    from . import packets, today

    child = require(request, "child").child
    today.toggle(child, payload)
    plan = packets.build(child, more=True)
    return {**learner_state(child, with_activity=True), "pack": plan}


@api.post("/practice/today/start", tags=["Занятия"])
@transaction.atomic
def switch_to_today(request, payload: schemas.SwitchToToday):
    """Закончить текущий подход по явному выбору ученика, не теряя принятых ответов."""
    from . import packets, today

    child = require(request, "child").child
    today.switch(child, payload)
    plan = packets.build(child, more=True)
    if not plan or not plan.get("options", {}).get("today"):
        raise HttpError(409, "Обнови словарь и проверь свой список на сегодня.")
    return {**learner_state(child, with_activity=True), "pack": plan}


@api.post("/practice/sync", tags=["Занятия"])
@transaction.atomic
def practice_sync(request, payload: schemas.PackSync):
    """Проверить ответы одной транзакцией. Повтор той же пачки не меняет оценки."""
    from . import packets

    return packets.sync(require(request, "child").child, payload)


@api.post("/parts", tags=["Сервис"])
def response_part(request, payload: schemas.Part):
    """Часть одного большого ответа. Нужна исходная сессия устройства."""
    from .transfer import part

    return part(require(request, "parent", "child"), payload.key, payload.index)
