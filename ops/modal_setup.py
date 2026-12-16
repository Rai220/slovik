"""One-time bootstrap for legacy Modal installations."""

import argparse
import io
import json
import os
import re
from pathlib import Path

from .bootstrap import make


def setup(name, folder, resume):
    import modal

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
