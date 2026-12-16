"""Create the encrypted first database and local recovery keys before provisioning."""

import base64
import json
import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

from trainer import storage


def make(name, folder):
    with tempfile.TemporaryDirectory() as directory:
        data = Path(directory)
        # Build the first login index with the same key as the deployed application.
        signing_key = secrets.token_urlsafe(56)
        env = {
            **os.environ,
            "TRAINER_DATA": str(data),
            "TRAINER_ENV": "development",
            "DJANGO_SECRET_KEY": signing_key,
        }
        for args in [
            ["migrate", "--no-input"],
            ["init_push"],
            ["setup_parent", "--output", str(folder / "parent-key.txt")],
        ]:
            subprocess.run([sys.executable, "manage.py", *args], check=True, env=env)
        values = {
            "DJANGO_SECRET_KEY": signing_key,
            "VAULT_KEY": secrets.token_urlsafe(32),
            "VAPID_BASE64": base64.b64encode((data / "vapid.pem").read_bytes()).decode(),
            "TICK_AUTH": secrets.token_urlsafe(48),
        }
        # Save recovery materials before the first remote operation.
        storage.safe_write(folder / "recovery.json", json.dumps(values).encode())
        storage.safe_write(
            folder / "initial.enc",
            storage.seal(storage.snapshot(data / "family.sqlite3"), values["VAULT_KEY"]),
        )
