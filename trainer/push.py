import base64
import json
import os
import re
from datetime import timedelta
from urllib.parse import urlsplit

import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from ninja.errors import HttpError
from py_vapid import VapidException
from pywebpush import WebPushException, webpush

from . import activity
from .models import ActivityWatch, Delivery, Device, Subscription
from .practice import queue
from .timing import WINDOW_MINUTES, is_due

# Do not let a device turn the scheduler into a proxy to arbitrary hosts.
HOSTS = {
    "web.push.apple.com",
    "fcm.googleapis.com",
    "updates.push.services.mozilla.com",
    "push.services.mozilla.com",
    "wns2-bl2p.notify.windows.com",
    "push.apple.com",
}


def generate(path):
    key = ec.generate_private_key(ec.SECP256R1())
    encoded = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
        file.write(encoded)


def public_key():
    if not settings.VAPID_FILE.is_file():
        return None
    key = serialization.load_pem_private_key(settings.VAPID_FILE.read_bytes(), password=None)
    value = key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    return base64.urlsafe_b64encode(value).decode().rstrip("=")


def valid_endpoint(endpoint):
    try:
        url = urlsplit(endpoint)
        return url.scheme == "https" and url.netloc in HOSTS and len(url.path) > 1 and not url.fragment
    except ValueError:
        return False


def subscribe(device, data):
    if not public_key():
        raise HttpError(503, "Уведомления не настроены на сервере")
    if not valid_endpoint(data.endpoint):
        raise HttpError(422, "Этот сервис уведомлений пока не поддерживается")
    try:
        if any(
            not re.fullmatch("[A-Za-z0-9_-]{20,100}={0,2}", data.keys[k]) for k in ["p256dh", "auth"]
        ):
            raise ValueError
        if len(base64.urlsafe_b64decode(data.keys["auth"] + "==")) != 16:
            raise ValueError
        ec.EllipticCurvePublicKey.from_encoded_point(
            ec.SECP256R1(), base64.urlsafe_b64decode(data.keys["p256dh"] + "==")
        )
    except (ValueError, KeyError) as exc:
        raise HttpError(422, "Некорректные ключи подписки") from exc
    previous = Subscription.objects.filter(endpoint=data.endpoint).exclude(device=device).first()
    if previous:
        if previous.device.family_id != device.family_id:
            raise HttpError(
                409, "Эта подписка уже используется. Создайте её заново на своём устройстве."
            )
        activity.cancel_queue(Device.objects.filter(id=previous.device_id))
    Subscription.objects.filter(device=device).exclude(endpoint=data.endpoint).delete()
    Subscription.objects.update_or_create(
        endpoint=data.endpoint,
        defaults={"device": device, "keys": {k: data.keys[k] for k in ("auth", "p256dh")}},
    )
    return {"enabled": True}


class NoRedirect(requests.Session):
    def post(self, *args, **kwargs):
        return super().post(*args, allow_redirects=False, **kwargs)


def interested():
    return Subscription.objects.filter(
        device__revoked=False, device__expires__gt=timezone.now(), device__child__active=True
    ).select_related("device__child")


def activity_subscriptions():
    return (
        interested()
        .filter(
            device__child__adult=True,
            device__child__activity_watch__learners__active=True,
        )
        .distinct()
    )


def schedule():
    """Expose only clock times and the presence of today's pending work to Modal."""
    subscriptions = interested()
    hours = set(
        subscriptions.exclude(device__child__reminder="").values_list(
            "device__child__reminder", flat=True
        )
    )
    hours.update(
        ActivityWatch.objects.filter(
            recipient__device__subscription__in=subscriptions,
            recipient__adult=True,
            learners__active=True,
        )
        .exclude(missing_at="")
        .values_list("missing_at", flat=True)
    )
    today = timezone.localdate()
    if Delivery.objects.filter(
        day=today, kind=Delivery.STUDIED, status="queued", device__subscription__in=subscriptions
    ).exists():
        hours.add("@" + today.isoformat())
    return sorted(hours)


def payload(kind, badge=None):
    if kind == Delivery.PERSONAL:
        return {"title": "Словик", "body": "Пора немного позаниматься!", "badge": badge}
    texts = {
        Delivery.STUDIED: "Кто-то из семьи уже позанимался. Нажмите, чтобы узнать, кто и когда.",
        Delivery.MISSING: "Сегодня ещё не все занимались. Проверьте, кому напомнить.",
        "test": "Проверка связи. Уведомления работают!",
    }
    return {"title": "Словик", "body": texts[kind], "kind": kind}


def vapid_subject():
    """py-vapid's strict contact check accepts an HTTPS host without a path."""
    subject = settings.VAPID_SUBJECT
    parsed = urlsplit(subject)
    if parsed.scheme == "https" and parsed.hostname:
        return "https://" + parsed.hostname
    return subject


def send(subscription, message, ttl=3600, *, provider_result=None):
    """Keep push payloads generic even with the lock screen visible."""
    try:
        with NoRedirect() as session:
            response = webpush(
                subscription_info={"endpoint": subscription.endpoint, "keys": subscription.keys},
                data=json.dumps(message, ensure_ascii=False),
                vapid_private_key=str(settings.VAPID_FILE),
                vapid_claims={"sub": vapid_subject()},
                ttl=ttl,
                timeout=7,
                requests_session=session,
                headers={"Urgency": "normal"},
            )
        if provider_result is not None and isinstance(response.status_code, int):
            provider_result["provider_status"] = response.status_code
        return "sent"
    except (WebPushException, VapidException, requests.RequestException, ValueError) as err:
        if getattr(getattr(err, "response", None), "status_code", None) in (404, 410):
            with transaction.atomic():
                activity.cancel_queue(Device.objects.filter(id=subscription.device_id))
                Subscription.objects.filter(
                    id=subscription.id, device_id=subscription.device_id
                ).delete()
            return "expired"
        return "failed"


def test_device(device):
    """Send one fixed, content-free check to a verified device. Never accept a URL."""
    with transaction.atomic():
        sub = Subscription.objects.filter(device=device).first()
        if not sub:
            raise HttpError(409, "Сначала включите уведомления на этом устройстве")
        now = timezone.now()
        if sub.last_test and sub.last_test > now - timedelta(minutes=1):
            raise HttpError(429, "Повторная проверка будет доступна через минуту")
        sub.last_test = now
        sub.save(update_fields=["last_test"])
    details = {}
    status = send(sub, payload("test"), ttl=120, provider_result=details)
    if status == "expired":
        raise HttpError(409, "Подписка устарела. Включите уведомления снова.")
    if status != "sent":
        raise HttpError(502, "Сервис уведомлений не принял сообщение. Повторите позже.")
    return {"status": "sent", **details}


def claim(subscription, kind, day, learner_id=None, *, window=WINDOW_MINUTES):
    """Use a durable, per-device claim before making a non-idempotent external call."""
    with transaction.atomic():
        device = subscription.device
        if not interested().filter(pk=subscription.pk, device=device).exists():
            return None
        query = dict(device=device, day=day, kind=kind, learner_id=learner_id)
        if kind == Delivery.STUDIED:
            waiting = Delivery.objects.filter(**query, status="queued")
            authorized = ActivityWatch.objects.filter(
                recipient=device.child,
                recipient__adult=True,
                first_answer=True,
                learners__id=learner_id,
                learners__active=True,
                learners__family_id=device.family_id,
            ).exists()
            if not authorized or learner_id == device.child_id:
                waiting.update(status="cancelled")
                return None
            if waiting.update(status="pending") != 1:
                return None
            return Delivery.objects.get(**query)
        if kind == Delivery.MISSING:
            # Recheck at delivery, including answers synced from other devices.
            state = activity.today(device.child)
            if (
                not state
                or not is_due(state["missing_at"], timezone.localtime(), window)
                or all(row["first_at"] for row in state["people"])
            ):
                return None
        delivery, created = Delivery.objects.get_or_create(**query)
        return delivery if created else None


def send_due(checkpoint=lambda: None, *, window=WINDOW_MINUTES, studied_only=False):
    """Send each category independently, including family alerts on the recipient's rest days."""
    now = timezone.localtime()
    today = now.date()
    report = {"sent": 0, "failed": 0, "expired": 0}
    Delivery.objects.filter(status="queued", day__lt=today).update(status="cancelled")
    for subscription in list(interested()):
        device = subscription.device
        child = device.child
        tasks = []
        if not studied_only and is_due(child.reminder, now, window):
            dues, new, budget, _ = queue(child, now)
            badge = dues.values("assignment_id").distinct().count() + min(new.count(), budget)
            if badge:
                tasks.append((Delivery.PERSONAL, None, badge))
        watch = activity.watch_for(child)
        if watch:
            tasks.extend(
                (Delivery.STUDIED, learner, None)
                for learner in Delivery.objects.filter(
                    device=device, day=today, kind=Delivery.STUDIED, status="queued"
                ).values_list("learner_id", flat=True)
            )
            if not studied_only and is_due(watch.missing_at, now, window):
                tasks.append((Delivery.MISSING, None, None))
        for kind, learner, badge in tasks:
            delivery = claim(subscription, kind, today, learner, window=window)
            if not delivery:
                continue
            checkpoint()
            ttl = min(3600, max(1, int((activity.day_bounds(now)[1] - now).total_seconds())))
            delivery.status = send(subscription, payload(kind, badge), ttl=ttl)
            report[delivery.status] += 1
            delivery.save(update_fields=["status"])
            if delivery.status == "expired":
                break
    return report
