"""Verified, encrypted SQLite snapshots for a single writer and independent backups."""

import base64
import os
import secrets
import sqlite3
import tempfile
import zlib
from contextlib import closing
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

HEADER = b"Slovik-SQLite-v1\0"


def connect_ro(path):
    return sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)


def validate(path):
    with closing(connect_ro(path)) as conn:
        if (
            conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
            or conn.execute("PRAGMA foreign_key_check").fetchall()
        ):
            raise RuntimeError("SQLite integrity check failed")
        conn.execute("SELECT count(*) FROM trainer_family").fetchone()


def snapshot(path):
    with closing(connect_ro(path)) as source, closing(sqlite3.connect(":memory:")) as target:
        source.backup(target, pages=512)
        return target.serialize()


def safe_write(path, data, replace=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.exists() and not replace:
        raise FileExistsError(path)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, prefix=".part-") as f:
        tmp = Path(f.name)
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def restore(data, path, replace=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.exists() and not replace:
        raise FileExistsError(path)
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        candidate = Path(folder) / "verify.sqlite3"
        safe_write(candidate, data)
        validate(candidate)
        if any(Path(str(path) + ext).exists() for ext in ("-wal", "-shm", "-journal")):
            raise RuntimeError("Close SQLite before restore")
        os.replace(candidate, path)


def seal(data, key):
    nonce = secrets.token_bytes(12)
    return (
        HEADER
        + nonce
        + AESGCM(base64.urlsafe_b64decode(key + "=")).encrypt(nonce, zlib.compress(data, 3), HEADER)
    )


def unseal(blob, key):
    if not blob.startswith(HEADER):
        raise ValueError("Unknown backup format")
    body = blob[len(HEADER) :]
    return zlib.decompress(
        AESGCM(base64.urlsafe_b64decode(key + "=")).decrypt(body[:12], body[12:], HEADER)
    )
