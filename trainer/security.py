import hashlib
import hmac
import json
import re
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import check_password
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from ninja.errors import HttpError
from ninja.security import HttpBearer

from . import policy
from .models import AccessCode, AgentKey, Child, Device, FailedLogin, Family, Receipt, Subscription

ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"


def digest(text):
    return hmac.new(settings.SECRET_KEY.encode(), text.encode(), "sha256").hexdigest()


def code_text(count):
    return "".join(secrets.choice(ALPHABET) for _ in range(count))


def clean_code(code):
    return re.sub(r"[\s-]+", "", code.upper())


def issue(child):
    AccessCode.objects.filter(child=child).delete()
    code = code_text(8)
    until = timezone.now() + policy.CODE_LIFETIME
    AccessCode.objects.create(child=child, digest=digest(code), expires=until)
    return {"code": f"{code[:4]}-{code[4:]}", "expires": until, "child_id": child.id}


def revoke(devices):
    from .activity import cancel_queue

    cancel_queue(devices)
    Subscription.objects.filter(device__in=devices).delete()
    devices.update(revoked=True)


def login(request, data):
    now = timezone.now()
    address = request.META.get("REMOTE_ADDR", "local")
    if settings.TRUST_PROXY:
        address = request.headers.get("X-Forwarded-For", address).split(",")[-1].strip()
    fp = digest(f"attempt:{address}")
    with transaction.atomic():
        FailedLogin.objects.filter(at__lt=now - timedelta(minutes=10)).delete()
        if FailedLogin.objects.filter(fingerprint=fp).count() >= 10 or FailedLogin.objects.count() >= 60:
            return JsonResponse({"detail": "Слишком много попыток. Подождите 10 минут."}, status=429)
        raw = clean_code(data.code)
        child = None
        family = Family.objects.first()
        valid = False
        if family and data.role == "child" and len(raw) == 8:
            ticket = (
                AccessCode.objects.select_related("child")
                .filter(digest=digest(raw), expires__gt=now, child__active=True)
                .first()
            )
            if ticket:
                child = ticket.child
                ticket.delete()
                valid = True
        elif family and data.role == "parent":
            valid = check_password(raw, family.password)
        if not valid:
            FailedLogin.objects.create(fingerprint=fp)
            return JsonResponse({"detail": "Код неверный или срок его действия истёк."}, status=401)
        FailedLogin.objects.filter(fingerprint=fp).delete()
        token = "sd_" + secrets.token_urlsafe(36)
        device = Device.objects.create(
            family=family,
            child=child,
            digest=digest(token),
            label=data.device.strip() or "Устройство",
            expires=now + policy.DEVICE_LIFETIME,
        )
        return {"token": token, "device_id": device.id, "role": device.role, "child_id": device.child_id}


class Access(HttpBearer):
    def authenticate(self, request, token):
        if len(token) > 128:
            return None
        if token.startswith("sh_"):
            return AgentKey.objects.filter(digest=digest(token), revoked=False).first()
        if not token.startswith("sd_"):
            return None
        device = (
            Device.objects.select_related("child")
            .filter(digest=digest(token), revoked=False, expires__gt=timezone.now())
            .first()
        )
        if not device or (device.child and not device.child.active):
            return None
        if device.seen < timezone.now() - timedelta(minutes=15):
            device.seen = timezone.now()
            device.save(update_fields=["seen"])
        return device


def require(request, *roles):
    actor = request.auth
    if actor.role not in roles:
        raise HttpError(403, "Нет доступа к этому действию")
    return actor


def profiles(request, permission="read"):
    actor = request.auth
    if actor.role == "child":
        return Child.objects.filter(pk=actor.child_id, active=True)
    if actor.role == "hermes":
        if permission and not getattr(actor, permission):
            raise HttpError(403, "У ключа нет нужных прав")
        return actor.children.filter(family_id=actor.family_id, active=True)
    return Child.objects.filter(family_id=actor.family_id, active=True)


def target(request, child_id, permission="read"):
    obj = profiles(request, permission).filter(pk=child_id).first()
    if obj is None:
        raise HttpError(404, "Профиль недоступен")
    return obj


def recipients(request, ids):
    require(request, "parent", "hermes")
    if not ids or len(set(ids)) != len(ids):
        raise HttpError(422, "Выберите детей без повторов")
    found = profiles(request, "write").in_bulk(ids)
    if set(found) != set(ids):
        raise HttpError(403, "Нет доступа ко всем указанным профилям")
    return [found[i] for i in ids]


def principal(request):
    return f"{request.auth.role}:{request.auth.id}"


def once(request, run):
    """Called inside the write transaction, after scope checks, before side effects."""
    key = request.headers.get("Idempotency-Key", "")
    if not re.fullmatch(r"[a-zA-Z0-9._:-]{1,128}", key):
        raise HttpError(400, "Нужен заголовок Idempotency-Key")
    where = {"principal": principal(request), "route": request.path, "key": key}
    payload = json.dumps(
        json.loads(request.body), ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    checksum = hashlib.sha256(payload.encode()).hexdigest()
    old = Receipt.objects.filter(**where).first()
    if old:
        if old.checksum != checksum:
            raise HttpError(409, "Этот ключ уже использован с другим запросом")
        return old.result
    result = run()
    if not result.get("errors"):
        Receipt.objects.create(**where, checksum=checksum, result=result)
    return result
