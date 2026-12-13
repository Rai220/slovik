"""Family status is a narrow parent-granted permission, not a side effect of adult mode."""

from datetime import timedelta

from django.db.models import Min
from django.utils import timezone
from ninja.errors import HttpError

from . import policy
from .models import ActivityWatch, Attempt, Child, Delivery, Device


def day_bounds(now):
    start = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
    return start, start + timedelta(days=1)


def learner_scope(recipient):
    return (
        Child.objects.filter(
            family_id=recipient.family_id,
            active=True,
            activity_watchers__recipient=recipient,
        )
        .exclude(pk=recipient.pk)
        .order_by("id")
    )


def watch_for(recipient):
    if not recipient.active or not recipient.adult:
        return None
    return ActivityWatch.objects.filter(recipient=recipient).first()


def cancel_queue(devices):
    Delivery.objects.filter(device__in=devices, kind=Delivery.STUDIED, status="queued").update(
        status="cancelled"
    )


def set_scope(recipient, ids):
    """Only parent handlers may call this. Omitted scope preserves existing permissions."""
    if ids is None and recipient.adult:
        return
    ids = ids or []
    if ids and not recipient.adult:
        raise HttpError(422, "Получать семейные уведомления может только взрослый профиль")
    selected = Child.objects.filter(family_id=recipient.family_id, active=True, pk__in=ids).exclude(
        pk=recipient.pk
    )
    if selected.count() != len(ids):
        raise HttpError(422, "Выберите другие активные профили без повторов")
    waiting = Delivery.objects.filter(device__child=recipient, status="queued", kind=Delivery.STUDIED)
    waiting.exclude(learner_id__in=ids).update(status="cancelled")
    if not ids:
        ActivityWatch.objects.filter(recipient=recipient).delete()
        return
    watch, _ = ActivityWatch.objects.get_or_create(recipient=recipient)
    watch.learners.set(selected)


def suspend(child):
    """Do not carry observers or subscriptions across a profile suspension."""
    set_scope(child, [])
    for watch in list(child.activity_watchers.all()):
        watch.learners.remove(child)
        if not watch.learners.exists():
            watch.delete()
    Delivery.objects.filter(learner=child, status="queued").update(status="cancelled")


def update_options(recipient, options):
    watch = watch_for(recipient)
    if not watch or not learner_scope(recipient).exists():
        raise HttpError(403, "Сначала родитель должен выбрать профили для уведомлений")
    watch.first_answer = options.first_answer
    watch.missing_at = options.missing_at
    watch.save(update_fields=["first_answer", "missing_at"])
    if not watch.first_answer:
        cancel_queue(Device.objects.filter(child=recipient))


def today(recipient, now=None):
    """Return first times only, never the answers, marks or login identifiers."""
    watch = watch_for(recipient)
    if not watch:
        return None
    start, end = day_bounds(now or timezone.now())
    learners = list(learner_scope(recipient).only("id", "name"))
    if not learners:
        return None
    times = dict(
        Attempt.objects.filter(child_id__in=[c.id for c in learners], at__gte=start, at__lt=end)
        .values("child_id")
        .annotate(first=Min("at"))
        .values_list("child_id", "first")
    )
    return {
        "day": start.date().isoformat(),
        "first_answer": watch.first_answer,
        "missing_at": watch.missing_at,
        "default_time": policy.DEFAULT_FAMILY_CHECK,
        "people": [{"name": c.name, "first_at": times.get(c.id)} for c in learners],
    }


def record_first(attempt):
    """Runs inside the grading transaction. No network calls on the learner's path."""
    start, end = day_bounds(timezone.now())
    if not start <= attempt.at < end or not attempt.child.active:
        return
    if (
        Attempt.objects.filter(child_id=attempt.child_id, at__gte=start, at__lt=end)
        .exclude(pk=attempt.pk)
        .exists()
    ):
        return
    recipients = Device.objects.filter(
        family_id=attempt.child.family_id,
        child__family_id=attempt.child.family_id,
        child__activity_watch__learners=attempt.child,
        child__activity_watch__first_answer=True,
        child__active=True,
        child__adult=True,
        revoked=False,
        expires__gt=timezone.now(),
        subscription__isnull=False,
    ).exclude(child_id=attempt.child_id)
    for device in recipients.distinct():
        Delivery.objects.get_or_create(
            device=device,
            day=start.date(),
            kind=Delivery.STUDIED,
            learner_id=attempt.child_id,
            defaults={"status": "queued"},
        )
