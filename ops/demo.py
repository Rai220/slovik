"""Local development lab. Its controller and credentials are excluded from both deployments."""

import argparse
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import webbrowser
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import requests

from ops.e2e import ports, wait

ROOT = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1:8896"
SITE = "http://" + HOST
API = "http://127.0.0.1:8897/api/v1"
DATA = ROOT / "local" / "demo"
PASS = DATA / "parent.key"


class Lab:
    def __init__(self, directory):
        self.web = directory
        self.env = {
            **os.environ,
            "TRAINER_ENV": "development",
            "TRAINER_DATA": str(DATA),
            "FRONTEND_URL": SITE + "/slovik",
            "ALLOWED_ORIGINS": SITE,
            "ALLOWED_HOSTS": "127.0.0.1",
            "SLOVIK_BASE": "/slovik/",
            "SLOVIK_API": API,
            "SLOVIK_DIST": directory + "/slovik",
            "FAMILY_TIME_ZONE": "Europe/Moscow",
        }
        self.api = None
        self.lock = threading.Lock()
        self.parent = None
        self.days = 0
        self.log = (DATA / "lab.log").open("a")

    def run(self, *args):
        subprocess.run([sys.executable, "manage.py", *args], cwd=ROOT, env=self.env, check=True)

    def start(self):
        if self.api is not None and self.api.poll() is None:
            return
        self.api = subprocess.Popen(
            [sys.executable, "-m", "ops.demo", "--worker", str(self.days)],
            cwd=ROOT,
            env=self.env,
            stdout=self.log,
            stderr=self.log,
        )
        wait(API + "/health")

    def stop(self):
        if self.api is not None:
            self.api.terminate()
            self.api.wait(timeout=8)
            self.api = None

    def call(self, path, body=None):
        headers = {"Authorization": "Bearer " + self.parent} if self.parent else {}
        r = requests.request(
            "GET" if body is None else "POST",
            API + path.replace(" ", ""),
            json=body,
            headers=headers,
            timeout=10,
        )
        r.raise_for_status()
        return r.json()

    def prepare(self):
        self.run("migrate", "--no-input")
        if not PASS.exists():
            self.run("setup_parent", "--output", str(PASS))
        self.start()
        self.parent = self.call(
            "/login", {"role": "parent", "device": "Локальный стенд", "code": PASS.read_text().strip()}
        )["token"]
        if not self.call("/children"):
            kids = [self.call("/children", {"name": n}) for n in ["Аня", "Петя"]]
            sample = json.loads((ROOT / "english-trainer" / "examples" / "lesson.json").read_text())
            r = requests.post(
                API + "/words/batch",
                headers={"Authorization": "Bearer " + self.parent, "Idempotency-Key": "demo-initial"},
                json={
                    "items": sample + [{"en": "look after", "ru": "присматривать за кем-либо"}],
                    "child_ids": [k["id"] for k in kids],
                    "dry_run": False,
                    "set_name": "Пример",
                },
                timeout=10,
            )
            r.raise_for_status()
        subprocess.run(
            ["npm", "run", "build"], cwd=ROOT / "web", env=self.env, check=True, stdout=self.log
        )

    def command(self, op, child_id):
        with self.lock:
            result = {}
            if op == "stop":
                self.stop()
            elif op in ["start", "day", "week", "month"]:
                if op != "start":
                    self.stop()
                    self.days += {"day": 1, "week": 7, "month": 30}[op]
                self.start()
            elif op == "connect" and self.api:
                kids = self.call("/children")
                active = next((k for k in kids if k["id"] == child_id), kids[0] if kids else None)
                if active:
                    result["child"] = self.call(f"/children/{active['id']}/code", {})["code"]
                result["parent"] = PASS.read_text().strip()
            result.update(online=self.api is not None, days=self.days)
            if self.api:
                result["kids"] = self.call("/children")
            return result

    def close(self):
        if self.api and self.parent:
            with suppress(requests.RequestException):
                self.call("/logout", {})
        self.stop()
        self.log.close()


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        super().end_headers()

    def do_GET(self):
        if self.headers.get("Host") != HOST:
            self.send_error(403)
            return
        if urlsplit(self.path).path == "/":
            self.path = "/debug.html"
        super().do_GET()

    def do_POST(self):
        if (
            self.headers.get("Host") != HOST
            or self.headers.get("Origin") != SITE
            or self.headers.get("X-Demo-Action") != "1"
            or self.path != "/control"
        ):
            self.send_error(403)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length < 500:
                raise ValueError
            args = json.loads(self.rfile.read(length))
            result = self.server.lab.command(args["op"], args.get("child_id"))
            encoded = json.dumps(result).encode()
        except (ValueError, KeyError, requests.RequestException, RuntimeError):
            self.send_error(409)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--open", action="store_true")
    p.add_argument("--worker", type=int, help=argparse.SUPPRESS)
    args = p.parse_args()
    if args.worker is not None:
        import time_machine
        from django.core.management import execute_from_command_line

        assert Path(os.environ["TRAINER_DATA"]).resolve() == DATA
        os.environ["DJANGO_SETTINGS_MODULE"] = "trainer.settings"
        with time_machine.travel(datetime.now(UTC) + timedelta(days=args.worker), tick=True):
            execute_from_command_line(["manage.py", "runserver", "127.0.0.1:8897", "--noreload"])
        return
    ports(8896, 8897)
    os.umask(0o077)
    DATA.mkdir(parents=True, mode=0o700, exist_ok=True)
    (ROOT / "tmp").mkdir(exist_ok=True)

    def interrupt(*args):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupt)
    with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as directory:
        lab = Lab(directory)
        try:
            lab.prepare()
            (Path(directory) / "debug.html").write_bytes((ROOT / "ops" / "debug.html").read_bytes())
            with ThreadingHTTPServer(
                ("127.0.0.1", 8896), lambda *a, **kw: Handler(*a, directory=directory, **kw)
            ) as server:
                server.lab = lab
                print("Локальный стенд готов", SITE + "/", "· Ctrl+C для остановки", flush=True)
                if args.open:
                    webbrowser.open(SITE + "/")
                server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            lab.close()


if __name__ == "__main__":
    main()
