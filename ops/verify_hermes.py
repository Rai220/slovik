"""Run the shipped skill through HTTPS on the disposable two-profile lab only."""

import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

import requests

from .smoke_modal import cfg, folder

BASE = "https://" + cfg.host
SKILL = Path("english-trainer")


def main():
    session = json.loads((folder / "smoke.json").read_text())
    auth = {"Authorization": "Bearer " + session["p"]}
    r = requests.post(
        BASE + "/api/v1/keys",
        json={"name": "Disposable test", "child_ids": session["ids"], "read": True, "write": True},
        headers=auth,
        timeout=60,
    )
    r.raise_for_status()
    data = r.json()

    def run(*args):
        env = {**os.environ, "TRAINER_BASE_URL": BASE, "TRAINER_API_TOKEN": data["token"]}
        result = subprocess.run(
            [sys.executable, "scripts/trainer.py", *args],
            cwd=SKILL,
            capture_output=True,
            env=env,
            text=True,
            timeout=100,
        )
        if result.returncode:
            raise RuntimeError(result.stderr)
        return json.loads(result.stdout)

    try:
        assert [p["id"] for p in run("children")] == session["ids"]
        print("Allowed recipients: 2", flush=True)
        args = [
            "import",
            "examples/lesson.json",
            "--child",
            "Миша",
            "--child",
            "Вика",
            "--set",
            "Lesson 5",
        ]
        preview = run(*args)
        print("Preview", preview["created_entries"], preview["children"], flush=True)
        once = args + ["--commit", "--key", str(uuid.uuid4())]
        result = run(*once)
        assert result == run(*once)
        assert preview["created_entries"] == result["created_entries"]
        print("Import replay OK", result["children"], flush=True)
        report = run("daily", "--all", "--from", "2000-01-01", "--to", "2099-12-31")
        assert len(report) == 2 and sum(row["data"]["attempts"] for row in report) >= 1
        print("Two reports", [(row["child_id"], row["data"]["attempts"]) for row in report], flush=True)
        assert len(run("starter", "--child", "Миша", "--count", "10")) == 10
        print("10 missing verbs selected", flush=True)
    finally:
        end = requests.post(
            BASE + f"/api/v1/keys/{data['id']}/revoke", json={}, headers=auth, timeout=60
        )
        end.raise_for_status()
        assert (
            requests.get(
                BASE + "/api/v1/children",
                headers={"Authorization": "Bearer " + data["token"]},
                timeout=60,
            ).status_code
            == 401
        )
        print("Revoked key returned HTTP 401")


if __name__ == "__main__":
    main()
