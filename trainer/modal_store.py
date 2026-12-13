"""Only instantiated inside the one Modal web worker. SQLite never runs on a shared mount."""

import base64
import hmac
import json
import os
import secrets
import threading
import time
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.db import connections
from django.utils import timezone

from . import push, storage


def tick_signature(key, timestamp):
    return hmac.new(key.encode(), ("tick." + str(timestamp)).encode(), "sha256").hexdigest()


class Store:
    def __init__(self, volume, mount, app):
        self.volume = volume
        self.mount = Path(mount)
        self.app = app
        self.path = Path(settings.DATABASES["default"]["NAME"])
        self.mutex = threading.Lock()
        self.key = os.environ["VAULT_KEY"]
        self.failed = False
        self.volume.reload()
        files = sorted(self.mount.glob("state-*.enc"))
        if not files:
            raise RuntimeError("Uninitialized vault. Bootstrap it explicitly.")
        versions = [int(path.name.split("-")[1]) for path in files]
        if len(set(versions)) != len(versions):
            raise RuntimeError("More than one writer detected. Inspect snapshots before starting.")
        self.revision = versions[-1]
        self.head = files[-1]
        self.states = files
        self.backup_day = None
        self.schedule = (self.mount / "schedule.json").read_bytes()
        storage.restore(storage.unseal(self.head.read_bytes(), self.key), self.path, replace=True)
        storage.safe_write(
            settings.VAPID_FILE, base64.b64decode(os.environ["VAPID_BASE64"]), replace=True
        )
        self.mtime = self.path.stat().st_mtime_ns
        call_command("migrate", interactive=False, verbosity=0)
        connections.close_all()
        self.flush()

    def publish(self, path, blob):
        tmp = self.mount / (".part-" + secrets.token_hex(12))
        with tmp.open("xb") as file:
            file.write(blob)
        os.replace(tmp, path)

    def flush(self):
        mtime = self.path.stat().st_mtime_ns
        today = timezone.localdate()
        changed = self.mtime != mtime
        if not self.failed and not changed and self.backup_day == today:
            return
        try:
            if changed:
                self.revision += 1
                path = self.mount / f"state-{self.revision:020d}-{secrets.token_hex(6)}.enc"
                self.publish(path, storage.seal(storage.snapshot(self.path), self.key))
                self.head = path
                self.states.append(path)
                while len(self.states) > 4:
                    self.states[0].unlink(missing_ok=True)
                    self.states.pop(0)
            # Also refresh at cold start, including after a vault restore.
            schedule = json.dumps(push.schedule()).encode()
            if schedule != self.schedule:
                self.publish(self.mount / "schedule.json", schedule)
                self.schedule = schedule
            if self.backup_day != today:
                day = self.mount / f"backup-{today}.enc"
                if not day.is_file():
                    self.publish(day, self.head.read_bytes())
                    for old in sorted(self.mount.glob("backup-*.enc"))[:-21]:
                        old.unlink()
                self.backup_day = today
            self.volume.commit()
            self.mtime = mtime
            self.failed = False
        except Exception:
            self.failed = True
            raise

    def tick(self, environ):
        header = environ.get("HTTP_X_SLOVIK_TICK", "")
        ts, _, sig = header.partition(".")
        valid = hmac.compare_digest(tick_signature(os.environ["TICK_AUTH"], ts), sig)
        if (
            environ["REQUEST_METHOD"] != "POST"
            or not valid
            or len(ts) != 10
            or not ts.isascii()
            or not ts.isdigit()
            or abs(time.time() - int(ts)) > 120
        ):
            return "404 Not Found", b"{}"
        return "200 OK", json.dumps(push.send_due(self.flush)).encode()

    def dispatch(self, environ):
        if environ["PATH_INFO"] == "/internal/tick":
            status, body = self.tick(environ)
            return status, [("Content-Type", "application/json"), ("Cache-Control", "no-store")], body
        headers = []

        def capture(status, items, exc_info=None):
            headers.extend((status, items))

        response = self.app(environ, capture)
        try:
            body = b"".join(response)
        finally:
            response.close()
        return headers[0], headers[1], body

    def __call__(self, environ, start_response):
        with self.mutex:
            try:
                # Retry a failed barrier before admitting any read or write. A retry of
                # a submitted question is resolved by its unique ID on the server.
                if self.failed:
                    self.flush()
                status, headers, body = self.dispatch(environ)
                self.flush()
            except Exception:
                if not self.failed:
                    raise
                status = "503 Service Unavailable"
                headers = [
                    ("Cache-Control", "no-store"),
                    ("Content-Type", "application/json"),
                    ("Retry-After", "5"),
                ]
                origin = environ.get("HTTP_ORIGIN")
                if origin in settings.ORIGINS:
                    headers.append(("Access-Control-Allow-Origin", origin))
                body = b'{"detail":"Storage unavailable"}'
            finally:
                connections.close_all()
            start_response(status, headers)
            return [body]
