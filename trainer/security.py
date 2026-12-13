import base64
import hashlib
import hmac
import json
import re
import secrets
from datetime import timedelta
from uuid import uuid4

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from ninja.errors import HttpError
from ninja.security import HttpBearer

from . import policy
from .models import (
    AccessCode,
    AgentKey,
    Child,
    Device,
    FailedLogin,
    Family,
    FamilyInvite,
    Receipt,
    Subscription,
)

ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"


def digest(text):
    return hmac.new(settings.SECRET_KEY.encode(), text.encode(), "sha256").hexdigest()


def code_text(count):
    return "".join(secrets.choice(ALPHABET) for _ in range(count))


def clean_code(code):
    return re.sub(r"[\s-]+", "", code.upper())


def parent_digest(code):
    return digest("parent:" + clean_code(code))


def derived_code(purpose, nonce, length):
    # Independent random nonces allow the issuing parent to retrieve a pending
    # code without retaining plaintext. Login lookup uses a separate HMAC.
    number = int(digest(f"pending:{purpose}:{nonce}"), 16)
    text = ""
    for _ in range(length):
        number, index = divmod(number, len(ALPHABET))
        text += ALPHABET[index]
    return "-".join(text[i : i + 4] for i in range(0, length, 4))


def issue(child):
    while True:
        nonce = uuid4()
        code = derived_code("learner", nonce, 8)
        lookup = digest(clean_code(code))
        if not AccessCode.objects.filter(digest=lookup).exists():
            break
    AccessCode.objects.update_or_create(child=child, defaults={"digest": lookup, "nonce": nonce})
    return {"code": code, "expires": None, "child_id": child.id}


def existing_code(child):
    entry = AccessCode.objects.filter(child=child).first()
    if not entry:
        raise HttpError(404, "Код уже использован или отозван")
    if not entry.nonce:
        raise HttpError(409, "Для кода из предыдущей версии доступна только замена или отзыв")
    code = derived_code("learner", entry.nonce, 8)
    if not hmac.compare_digest(digest(clean_code(code)), entry.digest):
        raise HttpError(409, "Замените код входа")
    return {"code": code, "expires": None, "child_id": child.id}


def invite_digest(code):
    return digest("family-invitation:" + clean_code(code))


def invitation_info(item):
    code = "FAM-" + derived_code("admin", item.pk, 24)
    if not hmac.compare_digest(invite_digest(code), item.digest):
        raise HttpError(404, "Приглашение недоступно")
    return {"id": str(item.pk), "code": code, "link": f"{settings.FRONTEND_URL}/parent/#join={code}"}


def new_invite(parent, note):
    family = Family.objects.create(password=make_password(None))
    item = FamilyInvite(issuer=parent.family, destination=family, note=note.strip())
    item.digest = invite_digest("FAM-" + derived_code("admin", item.pk, 24))
    item.save()
    return invitation_info(item)


def owner(request):
    actor = require(request, "parent")
    if not actor.family.can_invite:
        raise HttpError(403, "Приглашения выдаёт владелец установки")
    return actor


def revoke(devices):
    from .activity import cancel_queue

    cancel_queue(devices)
    Subscription.objects.filter(device__in=devices).delete()
    devices.update(revoked=True)


def throttle(request):
    address = request.META.get("REMOTE_ADDR", "local")
    if settings.TRUST_PROXY:
        address = request.headers.get("X-Forwarded-For", address).split(",")[-1].strip()
    fp = digest(f"attempt:{address}")
    FailedLogin.objects.filter(at__lt=timezone.now() - timedelta(minutes=10)).delete()
    if FailedLogin.objects.filter(fingerprint=fp).count() >= 10 or FailedLogin.objects.count() >= 60:
        raise HttpError(429, "Слишком много попыток. Подождите 10 минут.")
    return fp


def invalid(fp, message):
    FailedLogin.objects.create(fingerprint=fp)
    return JsonResponse({"detail": message}, status=401)


def session_info(device, token):
    return {"token": token, "device_id": device.id, "role": device.role, "child_id": device.child_id}


def login_token(request, role, raw):
    # The device can retry only the exact interrupted login. The nonce never
    # replaces the code, and neither plaintext code nor token is saved here.
    nonce = request.headers.get("Idempotency-Key", "")
    if not re.fullmatch(
        r"login-[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}", nonce
    ):
        return None
    value = f"slovik.login.v1:{role}:{nonce}:{raw}".encode()
    secret = hmac.digest(settings.SECRET_KEY.encode(), value, "sha384")[:36]
    return "sd_" + base64.urlsafe_b64encode(secret).decode("ascii")


def start_device(family, child, label, fp, token=None):
    FailedLogin.objects.filter(fingerprint=fp).delete()
    token = token or "sd_" + secrets.token_urlsafe(36)
    device = Device.objects.create(
        family=family,
        child=child,
        digest=digest(token),
        label=label.strip() or "Устройство",
        expires=timezone.now() + policy.DEVICE_LIFETIME,
    )
    return session_info(device, token)


def parent_by_key(raw):
    if len(raw) != 24:
        return None
    lookup = parent_digest(raw)
    family = Family.objects.filter(key_digest=lookup).first()
    if not family:
        # Before separate families, only family #1 existed. Its lookup is populated
        # on the first successful login without needing a plaintext key or rotation.
        family = Family.objects.filter(pk=1, key_digest__isnull=True).first()
    if not family or not check_password(raw, family.password):
        return None
    if not family.key_digest:
        family.key_digest = lookup
        family.save(update_fields=["key_digest"])
    return family


@transaction.atomic
def activate(request, data):
    fp = throttle(request)
    invite = (
        FamilyInvite.objects.select_related("destination")
        .filter(digest=invite_digest(data.invite), destination__key_digest__isnull=True)
        .first()
    )
    if not invite:
        return invalid(
            fp,
            "Приглашение не найдено, отозвано или уже использовано. Если вы сохранили ключ, войдите с ним.",
        )
    raw = clean_code(data.key)
    if (
        not re.fullmatch(f"[{ALPHABET}]{{24}}", raw)
        or len(set(raw)) < 5
        or raw == clean_code(data.invite).removeprefix("FAM")
        or parent_by_key(raw)
    ):
        return invalid(fp, "Не удалось принять ключ. Создайте новый в этом браузере.")
    family = invite.destination
    # SQLite uses BEGIN IMMEDIATE. The consumed token is deleted in the same
    # transaction as the key assignment and first session.
    affected = Family.objects.filter(id=family.pk, key_digest__isnull=True).update(
        password=make_password(raw), key_digest=parent_digest(raw)
    )
    if affected != 1:
        raise HttpError(409, "Приглашение уже использовано")
    invite.delete()
    return start_device(family, None, data.device, fp)


@transaction.atomic
def login(request, data):
    fp = throttle(request)
    raw = clean_code(data.code)
    token = login_token(request, data.role, raw)
    if token:
        original = Device.objects.select_related("child").filter(digest=digest(token)).first()
        if original:
            now = timezone.now()
            if (
                not original.revoked
                and original.role == data.role
                and original.expires > now
                and original.created > now - timedelta(hours=1)
                and (
                    not original.child
                    or (original.child.active and original.child.family_id == original.family_id)
                )
            ):
                return session_info(original, token)
            return invalid(fp, "Этот вход уже закрыт. Начните заново.")
    if data.role == "child" and len(raw) == 8:
        ticket = (
            AccessCode.objects.select_related("child__family")
            .filter(digest=digest(raw), child__active=True)
            .first()
        )
        if ticket:
            child = ticket.child
            consumed = AccessCode.objects.filter(pk=ticket.pk, digest=ticket.digest).delete()[0]
            if consumed == 1:
                return start_device(child.family, child, data.device, fp, token)
    elif data.role == "parent":
        family = parent_by_key(raw)
        if family:
            return start_device(family, None, data.device, fp, token)
    return invalid(
        fp,
        "Код неверный, уже использован или заменён."
        if data.role == "child"
        else "Родительский ключ неверный.",
    )


class Access(HttpBearer):
    def authenticate(self, request, token):
        if len(token) > 128:
            return None
        if token.startswith("sh_"):
            return AgentKey.objects.filter(digest=digest(token), revoked=False).first()
        if not token.startswith("sd_"):
            return None
        device = (
            Device.objects.select_related("child", "family")
            .filter(digest=digest(token), revoked=False, expires__gt=timezone.now())
            .first()
        )
        if not device or (
            device.child and (not device.child.active or device.child.family_id != device.family_id)
        ):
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
        return Child.objects.filter(pk=actor.child_id, family_id=actor.family_id, active=True)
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
