"""One-time bootstrap. Tokens never travel as command arguments or into the image."""

import argparse
import base64
import io
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

import modal

from trainer import storage


def make(name, folder):
    with tempfile.TemporaryDirectory() as directory:
        data = Path(directory)
        # Build the first login index with the same key that Modal will use.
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


def setup(name, folder, resume):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not resume:
        if any(folder.iterdir()):
            raise SystemExit("Local configuration exists. Use --resume only for interrupted setup.")
        make(name, folder)
    values = json.loads((folder / "recovery.json").read_text())
    volume_name = name + "-vault"
    modal.Volume.objects.create(volume_name, version=2, allow_existing=resume)
    volume = modal.Volume.from_name(volume_name)
    files = volume.listdir("/")
    initial = "state-00000000000000000000-initial.enc"
    blob = (folder / "initial.enc").read_bytes()
    if not files:
        with volume.batch_upload() as batch:
            batch.put_file(io.BytesIO(blob), "/" + initial)
            batch.put_file(io.BytesIO(b"[]"), "/schedule.json")
    elif not resume or any(x.path.startswith("state-") and x.path != initial for x in files):
        raise SystemExit("Existing volume. Refusing to reinitialize it.")
    if b"".join(volume.read_file(initial)) != blob:
        raise SystemExit("Different initial database. Aborting.")
    modal.Secret.objects.create(name + "-keys", values, allow_existing=resume)
    print("Provisioned", name, "with no children or words. Parent key file:", folder / "parent-key.txt")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", required=True)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z][a-z0-9-]{1,33}[a-z0-9]", args.name):
        parser.error("Invalid app name")
    os.umask(0o077)
    setup(args.name, Path("local") / args.name, args.resume)
