"""Verify GitHub's source, deployment SHA and every HTTPS resource against the local release."""

import argparse
import hashlib
import time
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from urllib.parse import urlsplit

import requests

from .configure import BRANCH, Deployment, gh_info
from .pages import assets, git, valid_source


def check(name_file, *, base):
    name, file = name_file
    target = base + "/" + name.removesuffix("index.html")
    try:
        r = requests.get(target, allow_redirects=False, timeout=20)
        if r.status_code != 200:
            return f"{name} HTTP {r.status_code}"
        if hashlib.sha256(r.content).digest() != hashlib.sha256(file.read_bytes()).digest():
            return f"{name} contents differ"
        if name.endswith("sw.js") and "javascript" not in r.headers.get("content-type", ""):
            return f"{name} invalid worker MIME"
    except requests.RequestException as exc:
        return f"{name} {type(exc).__name__}"
    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--wait", type=int, default=0, help="Сколько секунд ждать обновления Pages")
    args = parser.parse_args()
    cfg = Deployment.read()
    dist = assets(cfg)
    if git("branch", "--show-current") != BRANCH:
        raise SystemExit("Не найдена рабочая копия gh-pages")
    head = git("rev-parse", "HEAD")
    stop = time.monotonic() + args.wait
    while True:
        info = gh_info(f"repos/{cfg.repo}/pages")
        latest = gh_info(f"repos/{cfg.repo}/pages/builds/latest") or {}
        if not info or not valid_source(info):
            raise SystemExit("Проверьте источник Pages")
        actual = urlsplit(info["html_url"])
        if "https://" + actual.netloc + actual.path.rstrip("/") != cfg.frontend:
            raise SystemExit("Адрес Pages отличается от SLOVIK_FRONTEND: " + info["html_url"])
        print("Pages", head[:12], latest.get("status"), "HTTPS", info["https_enforced"], flush=True)
        if info["https_enforced"] and latest.get("commit") == head and latest.get("status") == "built":
            with ThreadPoolExecutor(max_workers=4) as pool:
                errors = list(filter(None, pool.map(partial(check, base=cfg.frontend), dist.items())))
            print(f"{len(dist) - len(errors)}/{len(dist)} identical HTTPS resources", flush=True)
            if not errors:
                print(cfg.frontend + "/parent/", cfg.frontend + "/child/", sep="\n")
                return
            print(*errors[:8], sep="\n")
        if time.monotonic() >= stop:
            raise SystemExit("Обновление не подтверждено. Проверьте сборку Pages и повторите проверку.")
        time.sleep(min(12, max(0, stop - time.monotonic())))


if __name__ == "__main__":
    main()
