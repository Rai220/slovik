"""Cloud test of both directions, correction, idempotent retry and the signed reminder entry point."""

import hmac
import json
import time

import requests

from .smoke_modal import call, cfg, folder


def main():
    import modal

    state = json.loads((folder / "smoke.json").read_text())
    parent = state["p"]
    cid = state["ids"][1]
    student = state["children"][1]
    children = call("children", parent)
    profile = next(c for c in children if c["id"] == cid)
    profile.pop("id")
    call(f"children/{cid}/settings", parent, {**profile, "adult": True})
    first = call("practice/next", student, {})
    assert first["kind"] == "adult" and "back" not in first
    first_answer = {"question_id": first["question_id"], "choice": "know"}
    reply = call("practice/adult/reveal", student, first_answer)
    assert "back" in reply
    assert reply == call("practice/next", student, {})
    correction = {"question_id": first["question_id"], "mistake": True}
    other = call("practice/adult/confirm", student, correction)
    assert other == call("practice/adult/confirm", student, correction)
    assert other["kind"] == "adult"
    reply = call(
        "practice/adult/reveal", student, {"question_id": other["question_id"], "choice": "dont_know"}
    )
    assert reply["back"]
    report = call("stats?child_id=" + str(cid), parent)
    assert report["counts"]["wrong"] == report["counts"]["dont_know"] == 1
    print("Remote self check: one corrected and one unknown answer", flush=True)
    secret = json.loads((folder / "recovery.json").read_text())["TICK_AUTH"]
    timestamp = str(int(time.time()))
    sig = hmac.new(secret.encode(), ("tick." + timestamp).encode(), "sha256").hexdigest()
    url = "https://" + cfg.host + "/internal/tick"
    assert requests.post(url, json={}, timeout=60).status_code == 404
    r = requests.post(url, json={}, headers={"X-Slovik-Tick": timestamp + "." + sig}, timeout=60)
    assert r.status_code == 200 and r.json() == {"sent": 0, "failed": 0, "expired": 0}
    result = modal.Function.from_name(cfg.name, "reminders").remote()
    assert result is None or result["sent"] == 0
    print("Signed tick and actual reminder function passed without any real device subscriptions")


if __name__ == "__main__":
    main()
