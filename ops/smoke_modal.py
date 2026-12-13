"""Exercise a *disposable lab* only. No test-data path to the family deployment."""

import json
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from time import monotonic

import requests

from trainer.storage import safe_write

from .configure import Deployment

cfg = Deployment.read()
if not cfg.name.endswith("-lab") or not cfg.host.split(".")[0].endswith("--" + cfg.name):
    raise RuntimeError("Only for a dedicated deployment with an app name ending in -lab")
os.environ.update(cfg.variables())
NAME = cfg.name
folder = cfg.folder
base = cfg.api + "/"


def call(path, token="", body=None, status=200, same=None):
    headers = {"Origin": cfg.origin, "Idempotency-Key": same or str(uuid.uuid4())}
    if token:
        headers["Authorization"] = "Bearer " + token
    t = monotonic()
    r = requests.request(
        "GET" if body is None else "POST",
        base + path,
        json=body,
        headers=headers,
        timeout=70,
        allow_redirects=False,
    )
    print(path.split("?")[0], r.status_code, round(monotonic() - t, 2), "s", flush=True)
    if r.status_code != status:
        raise RuntimeError(f"Unexpected status {r.status_code} {path.split('?')[0]}")
    assert r.headers["access-control-allow-origin"] == headers["Origin"]
    assert "no-store" in r.headers["cache-control"]
    return r.json()


def start():
    p = call("login", body={"role": "parent", "code": (folder / "parent-key.txt").read_text().strip()})[
        "token"
    ]
    ids = [
        call("children", p, {"name": n}, same="lab-" + str(i))["id"]
        for i, n in enumerate(["Миша", "Вика"])
    ]
    children = []
    for cid in ids:
        code = call(f"children/{cid}/code", p, {})["code"]
        children.append(call("login", body={"role": "child", "code": code})["token"])
    one, two = children
    items = [
        {"en": "wheel", "ru": "колесо"},
        {
            "type": "irregular_verb",
            "en": "go",
            "ru": "идти",
            "forms": {"v1": ["go"], "v2": ["went"], "v3": ["gone"]},
        },
    ]
    call("words/batch", p, {"child_ids": ids, "items": items, "dry_run": False}, same="lab-words")
    assert call("me", one)["home"]["total"] == 2
    assert call("me", two)["home"]["total"] == 2
    call("words?child_id=" + str(ids[0]), two, status=404)
    q = call("practice/next", one, {})
    while q["kind"] == "intro":
        q = call("practice/next", one, {"ack_intro": q["intro_id"]})
    body = {
        "question_id": q["question_id"],
        "action": "answer",
        "answer": {"word": "wheel", "v1": "go", "v2": "went", "v3": "gone"}[q["form"]],
    }
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: call("practice/answer", one, body), range(2)))
    assert results[0] == results[1] and results[0]["score"] == 1
    q = call("practice/next", one, {})
    assert q["kind"] == "question"
    data = {"p": p, "ids": ids, "children": children, "q": q}
    safe_write(folder / "smoke.json", json.dumps(data).encode())
    verify(data)


def verify(data):
    p = data["p"]
    ids = data["ids"]
    one, two = data["children"]
    assert call("practice/next", one, {}) == data["q"]
    assert call("stats?child_id=" + str(ids[0]), p)["attempts"] == 1
    assert call("stats?child_id=" + str(ids[1]), p)["attempts"] == 0
    print("PASS: two profiles, independent histories, open question, single grade")


if __name__ == "__main__":
    if (folder / "smoke.json").exists():
        verify(json.loads((folder / "smoke.json").read_text()))
    else:
        start()
