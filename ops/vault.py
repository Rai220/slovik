"""Fetch encrypted restore points and restore only to new, isolated destinations."""

import argparse
import base64
import datetime as dt
import hmac
import io
import json
import os
import re
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from trainer import storage

from .configure import Deployment

ROOT = Path(__file__).resolve().parents[1]


def verify(blob, secret):
    data = storage.unseal(blob, secret["VAULT_KEY"])
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "family.sqlite3"
        storage.restore(data, path)
        with closing(storage.connect_ro(path)) as conn:
            counts = {
                name: conn.execute("SELECT COUNT(*) FROM trainer_" + name).fetchone()[0]
                for name in ("family", "child", "assignment", "card", "attempt")
            }
            counts["open_questions"] = conn.execute(
                "SELECT COUNT(*) FROM trainer_question WHERE status='open'"
            ).fetchone()[0]
            if (
                counts["family"] < 1
                or not conn.execute("SELECT 1 FROM trainer_family WHERE id=1").fetchone()
            ):
                raise RuntimeError("Unexpected database")
            schedule = [
                row[0]
                for row in conn.execute("""
                SELECT DISTINCT c.reminder FROM trainer_child c
                JOIN trainer_device d ON d.child_id=c.id JOIN trainer_subscription s ON s.device_id=d.id
                WHERE c.active=1 AND d.revoked=0 AND c.reminder!=''
            """)
            ]
            if conn.execute("SELECT 1 FROM sqlite_master WHERE name='trainer_activitywatch'").fetchone():
                schedule.extend(
                    row[0]
                    for row in conn.execute("""
                    SELECT DISTINCT w.missing_at FROM trainer_activitywatch w
                    JOIN trainer_child c ON c.id=w.recipient_id
                    JOIN trainer_device d ON d.child_id=c.id
                    JOIN trainer_subscription s ON s.device_id=d.id
                    WHERE c.active=1 AND c.adult=1 AND d.revoked=0 AND w.missing_at!=''
                """)
                )
                # A cold restore may precede the first web request. Keep the wake-up
                # signal for queued deliveries, scoped to its original local day.
                schedule.extend(
                    "@" + row[0]
                    for row in conn.execute(
                        "SELECT DISTINCT day FROM trainer_delivery WHERE status='queued' AND kind='studied'"
                    )
                )
        print("Valid SQLite and foreign keys", counts)
        return data, sorted(set(schedule))


def export(name, secret, dest, version=None):
    import modal

    volume = modal.Volume.from_name(name + "-vault")
    all_files = {f.path for f in volume.listdir("/")}
    if version:
        if version not in all_files or not version.endswith(".enc"):
            raise ValueError("Use the exact encrypted filename from list")
    else:
        version = max(v for v in all_files if v.startswith("state-") and v.endswith(".enc"))
    blob = b"".join(volume.read_file(version))
    verify(blob, secret)
    storage.safe_write(dest, blob)
    print("Saved", version, "to", dest)


def restore_local(blob, secret, destination):
    data, _ = verify(blob, secret)
    destination.mkdir(mode=0o700, parents=True, exist_ok=False)
    storage.restore(data, destination / "family.sqlite3")
    storage.safe_write(destination / "vapid.pem", base64.b64decode(secret["VAPID_BASE64"]))
    storage.safe_write(destination / ".development", secret["DJANGO_SECRET_KEY"].encode())
    print("Restored to a new local directory", destination)


def prepare_cloudru(site, backup, recovery_file, parent_file):
    """Prepare a fresh, offline operator directory. Never replace a live installation."""
    from .evolution import KEY_NAMES, private_file

    if site.provider != "cloudru" or site.folder.exists() or site.folder.is_symlink():
        raise ValueError("Configure a new Cloud.ru installation with an empty destination first")
    keys = json.loads(private_file(recovery_file).read_text())
    if not all(isinstance(keys.get(k), str) and keys[k] for k in KEY_NAMES):
        raise ValueError("Incomplete recovery keys")
    parent = private_file(parent_file).read_bytes()
    code = re.sub(r"[\s-]+", "", parent.decode().upper())
    digest = hmac.new(
        keys["DJANGO_SECRET_KEY"].encode(), ("parent:" + code).encode(), "sha256"
    ).hexdigest()
    blob = backup.read_bytes()
    data, _ = verify(blob, keys)
    with closing(sqlite3.connect(":memory:")) as db:
        db.deserialize(data)
        expected = db.execute("SELECT key_digest FROM trainer_family WHERE id=1").fetchone()[0]
        if not expected or not hmac.compare_digest(digest, expected):
            raise ValueError("Parent login and signing key do not match this backup")
    site.folder.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=site.folder.parent) as tmp:
        staging = Path(tmp) / "prepared"
        storage.safe_write(staging / "recovery.json", json.dumps(keys).encode())
        storage.safe_write(staging / "parent-key.txt", parent)
        storage.safe_write(staging / "initial.enc", blob)
        staging.rename(site.folder)
    print("Local recovery files verified. No cloud changes. Follow docs/OPERATIONS.md.")


def restore_modal(blob, secret, new_name):
    if not re.fullmatch(r"[a-z][a-z0-9-]{2,35}", new_name):
        raise ValueError("Use a new lower-case name")
    _, schedule = verify(blob, secret)
    folder = ROOT / "local" / new_name
    if folder.exists():
        raise ValueError("A local configuration with this name already exists")
    name = new_name + "-vault"
    import modal

    modal.Volume.objects.create(name, version=2, allow_existing=False)
    target = modal.Volume.from_name(name)
    filename = "state-00000000000000000000-restored.enc"
    with target.batch_upload() as b:
        b.put_file(io.BytesIO(blob), "/" + filename)
        b.put_file(io.BytesIO(json.dumps(schedule).encode()), "/schedule.json")
    if b"".join(target.read_file(filename)) != blob:
        raise RuntimeError("Readback differs")
    modal.Secret.objects.create(new_name + "-keys", secret, allow_existing=False)
    storage.safe_write(folder / "recovery.json", json.dumps(secret).encode())
    print("Restored to new Modal volume", name, "with no running deployment")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--name")
    parser.add_argument("--recovery", type=Path)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("list")
    get = sub.add_parser("export")
    get.add_argument("--out", type=Path)
    get.add_argument("--version")
    local = sub.add_parser("restore-local")
    local.add_argument("file", type=Path)
    local.add_argument("destination", type=Path)
    prepare = sub.add_parser("prepare-cloudru")
    prepare.add_argument("file", type=Path)
    prepare.add_argument("--parent-key", type=Path, required=True)
    remote = sub.add_parser("restore-modal")
    remote.add_argument("file", type=Path)
    remote.add_argument("new_name")
    args = parser.parse_args()
    if args.action == "prepare-cloudru":
        if not args.recovery or args.name:
            parser.error("Use --recovery and the new Cloud.ru .env.deploy for prepare-cloudru")
        prepare_cloudru(Deployment.read(), args.file, args.recovery, args.parent_key)
        return
    if not args.name:
        cfg = Deployment.read()
        args.name = cfg.name
        os.environ.update(cfg.variables())
        if cfg.provider == "cloudru" and args.action in ("list", "export"):
            from .evolution import Control, private_file

            ctl = Control(cfg.name)
            if args.action == "list":
                for name in ctl.prefix_objects("production"):
                    if name.endswith(".enc"):
                        print(name.removeprefix("production/"))
            else:
                keys = json.loads(private_file(args.recovery).read_text()) if args.recovery else None
                ctl.backup(version=args.version, destination=args.out, keys=keys)
            return
    if not re.fullmatch(r"[a-z][a-z0-9-]{1,33}[a-z0-9]", args.name):
        parser.error("Invalid application name")
    if args.action == "list":
        import modal

        for f in sorted(modal.Volume.from_name(args.name + "-vault").listdir("/"), key=lambda v: v.path):
            if f.path.endswith(".enc"):
                print(f.path, f.size)
        return
    recovery = args.recovery or ROOT / "local" / args.name / "recovery.json"
    secret = json.loads(recovery.read_text())
    if args.action == "export":
        stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
        export(
            args.name,
            secret,
            args.out or ROOT / "local" / "backups" / f"{args.name}-{stamp}.enc",
            args.version,
        )
    elif args.action == "restore-local":
        restore_local(args.file.read_bytes(), secret, args.destination)
    elif args.action == "restore-modal":
        restore_modal(args.file.read_bytes(), secret, args.new_name)


if __name__ == "__main__":
    main()
