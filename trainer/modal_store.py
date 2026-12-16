"""Only instantiated inside the one Modal web worker. SQLite never runs on a shared mount."""

import base64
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
from .gateway import tick_signature as tick_signature


class Store(Gateway):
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
