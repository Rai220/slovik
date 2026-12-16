"""Single-writer Cloud.ru Container Apps storage on an S3-mounted, private bucket.

SQLite and the VAPID file live only on the local, ephemeral filesystem. The bucket
only receives encrypted, immutable objects. No rename or append on the mount.
"""

import asyncio
import base64
import hmac
import json
import os
import secrets
import threading
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.db import connections
from django.utils import timezone

from . import push, storage
from .gateway import Gateway
from .models import Delivery
from .revisions import DAILY, ordered_states

# Only successful, authenticated app activity can supplement the external clock.
ACTIVE_ROUTES = frozenset(
    {
        "/api/v1/me",
        "/api/v1/parent/dashboard",
        "/api/v1/practice/pack",
        "/api/v1/practice/sync",
        "/api/v1/practice/answer",
    }
)


def clock_token(key):
    return hmac.new(key.encode(), b"slovik-clock-v1", "sha256").hexdigest()


class CloudStore(Gateway):
    @classmethod
    def from_environment(cls, app):
        prefix = os.environ["SLOVIK_ARCHIVE"]
        if prefix not in ("probe", "production"):
            raise ValueError("Unsupported storage prefix")
        return cls(Path("/vault") / prefix, app, live=prefix == "production")

    def __init__(self, mount, app, *, live=False):
        self.mount = Path(mount)
        self.app = app
        self.live = live
        self.path = Path(settings.DATABASES["default"]["NAME"])
        self.mutex = threading.Lock()
        self.key = os.environ["VAULT_KEY"]
        self.failed = False
        self.pending = None
        self.notifications = False
        self.check_due = False
        self.checked_minute = None
        self.backup_day = None
        self.head = self.states()[-1]
        self.revision = int(self.head.split("-")[1])
        storage.restore(
            storage.unseal((self.mount / self.head).read_bytes(), self.key), self.path, replace=True
        )
        storage.safe_write(
            settings.VAPID_FILE,
            base64.b64decode(os.environ["VAPID_BASE64"], validate=True),
            replace=True,
        )
        self.mtime = self.path.stat().st_mtime_ns
        call_command("migrate", interactive=False, verbosity=0)
        connections.close_all()
        self.flush()

    def states(self):
        return ordered_states(os.listdir(self.mount))

    def publish(self, name, blob):
        destination = self.mount / name
        if name not in os.listdir(self.mount):
            with destination.open("wb") as output:
                output.write(blob)
                output.flush()
                os.fsync(output.fileno())
        if destination.read_bytes() != blob:
            raise OSError("Encrypted snapshot readback differs")

    def flush(self):
        mtime = self.path.stat().st_mtime_ns
        today = timezone.localdate()
        changed = self.mtime != mtime
        if not self.failed and not changed and self.backup_day == today:
            return
        try:
            if changed and not self.pending:
                name = f"state-{self.revision + 1:020d}-{secrets.token_hex(8)}.enc"
                self.pending = (name, storage.seal(storage.snapshot(self.path), self.key), mtime)
            if self.pending:
                name, blob, mtime = self.pending
                before = [f for f in self.states() if f != name]
                if not before or before[-1] != self.head:
                    raise RuntimeError("The bucket changed under this writer")
                self.publish(name, blob)
                after = self.states()
                if after[-1] != name:
                    raise RuntimeError("Published state is not the only newest object")
                self.head = name
                self.revision += 1
                self.mtime = mtime
                self.pending = None
            # Never remove a fallback until a later state has been confirmed.
            for old in self.states()[:-4]:
                (self.mount / old).unlink(missing_ok=True)
            if self.backup_day != today:
                daily = f"backup-{today}.enc"
                names = os.listdir(self.mount)
                if daily not in names:
                    self.publish(daily, (self.mount / self.head).read_bytes())
                for old in sorted(n for n in names if DAILY.fullmatch(n) and n != daily)[:-20]:
                    (self.mount / old).unlink(missing_ok=True)
                self.backup_day = today
            self.failed = False
            if changed and self.live:
                self.notifications = Delivery.objects.filter(
                    status="queued", kind=Delivery.STUDIED, day=today
                ).exists()
        except Exception:
            self.failed = True
            raise

    def dispatch(self, environ):
        reply = super().dispatch(environ)
        if (
            self.live
            and environ["PATH_INFO"] in ACTIVE_ROUTES
            and reply[0].startswith("200 ")
            and environ.get("HTTP_AUTHORIZATION", "").startswith("Bearer sd_")
            and self.checked_minute != timezone.now().replace(second=0, microsecond=0)
        ):
            self.check_due = True
        return reply

    def check_schedule(self):
        minute = timezone.now().replace(second=0, microsecond=0)
        result = push.send_due(self.flush, window=60)
        self.checked_minute = minute
        self.check_due = False
        return result

    def tick(self, environ):
        # The scheduled HTTPS request uses a single-purpose credential, not a
        # cloud account key. An operator may also sign a short-lived request.
        token = environ.get("HTTP_X_SLOVIK_CLOCK", "")
        valid = token.isascii() and hmac.compare_digest(token, clock_token(os.environ["TICK_AUTH"]))
        if not valid or environ["REQUEST_METHOD"] != "POST":
            if not self.live:
                return "404 Not Found", b"{}"
            return super().tick(environ)
        if not self.live or environ.get("HTTP_X_SLOVIK_CHECK") == "1":
            return "200 OK", b'{"probe":true}'
        # Scheduled jobs can arrive late. The per-device, per-day claim is durable.
        return "200 OK", json.dumps(self.check_schedule()).encode()

    def deliver_activity(self):
        with self.mutex:
            try:
                if not self.failed and (self.notifications or self.check_due):
                    self.notifications = False
                    if self.check_due:
                        self.check_schedule()
                    else:
                        push.send_due(self.flush, studied_only=True)
                    self.flush()
            finally:
                connections.close_all()

    def asgi(self):
        from .channel import application

        http = application(self)

        async def serve(scope, receive, send):
            await http(scope, receive, send)
            # Do not hold up the answer receipt. Deliver after the response,
            # with the same lock and durable claim used by scheduled checks.
            if scope["type"] in {"http", "websocket"} and (self.notifications or self.check_due):
                await asyncio.to_thread(self.deliver_activity)

        return serve
