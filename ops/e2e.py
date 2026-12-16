"""Disposable signed-in browser tests. Never connects to the live deployment."""

import contextlib
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def ports(*numbers):
    for port in numbers:
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", port))


def cmd(args, env, cwd=ROOT):
    subprocess.run(args, env=env, cwd=cwd, check=True)


def wait(url):
    for _ in range(70):
        try:
            with urllib.request.urlopen(url, timeout=1) as r:
                if r.status == 200:
                    return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("Failed to start " + url)


@contextlib.contextmanager
def servers(env, log):
    with open(log, "w") as f:
        api = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "trainer.wsgi:local_application",
                "--factory",
                "--host",
                "127.0.0.1",
                "--port",
                "8296",
                "--ws",
                "websockets-sansio",
            ],
            cwd=ROOT,
            env=env,
            stdout=f,
            stderr=f,
        )
        site = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "http.server",
                "4296",
                "--bind",
                "127.0.0.1",
                "--directory",
                str(Path(env["SLOVIK_DIST"]).parent),
            ],
            cwd=ROOT / "web",
            env=env,
            stdout=f,
            stderr=f,
        )
        try:
            wait(env["TEST_API"] + "health")
            wait(env["TEST_PAGE"])
            yield
        finally:
            for process in [api, site]:
                process.terminate()
                process.wait(timeout=10)


def main():
    ports(8296, 4296)
    (ROOT / "tmp").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as tmp:
        project = os.getenv("TEST_PROJECT", "slovik")
        if not re.fullmatch("[A-Za-z0-9_-]+", project):
            raise ValueError("Bad TEST_PROJECT")
        url = f"http://127.0.0.1:4296/{project}/"
        api = "http://127.0.0.1:8296/api/v1"
        env = {
            **os.environ,
            "TRAINER_ENV": "development",
            "TRAINER_DATA": tmp,
            "FRONTEND_URL": url.rstrip("/"),
            "ALLOWED_ORIGINS": "http://127.0.0.1:4296",
            "ALLOWED_HOSTS": "127.0.0.1",
            "SLOVIK_BASE": f"/{project}/",
            "SLOVIK_API": api,
            "SLOVIK_LOCAL_CHANNEL": "1",
            "SLOVIK_DIST": tmp + f"/site/{project}",
            "TEST_KEY": tmp + "/parent",
            "TEST_API": api + "/",
            "TEST_PAGE_ROOT": url,
            "TEST_PAGE": url + "child/",
        }
        for args in [
            ["migrate", "--no-input"],
            ["init_push"],
            ["setup_parent", "--output", env["TEST_KEY"]],
        ]:
            cmd([sys.executable, "manage.py", *args], env)
        cmd(["npm", "run", "build"], env, ROOT / "web")
        with servers(env, ROOT / "tmp" / "http-e2e.log"):
            for name in [
                "family",
                "child",
                "adult",
                "resume",
                "activity",
                "households",
                "pack",
                "channel",
                "extra",
                "today",
                "updates",
            ]:
                cmd(["node", f"tests/{name}.mjs"], env, ROOT / "web")


if __name__ == "__main__":
    main()
