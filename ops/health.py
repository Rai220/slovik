"""Production readback with the local parent credential. Never creates children or words."""

import sys
import time

import requests

from .configure import Deployment


def main():
    cfg = Deployment.read()
    base = cfg.api + "/"
    s = requests.Session()
    s.headers["Origin"] = cfg.origin

    def call(path, body=None, status=200, headers=None):
        t = time.monotonic()
        response = s.request(
            "GET" if body is None else "POST",
            base + path,
            json=body,
            timeout=65,
            headers=headers,
            allow_redirects=False,
        )
        print(path.split("?")[0], response.status_code, round(time.monotonic() - t, 2), flush=True)
        assert response.status_code == status
        if status == 403:
            assert not response.headers.get("access-control-allow-origin")
        else:
            assert response.headers.get("access-control-allow-origin") == s.headers["Origin"]
            assert "no-store" in response.headers["cache-control"]
        return response.json()

    assert call("health")["ok"]
    call("children", status=401)
    call("health", status=403, headers={"Origin": "https://unrelated.test"})
    s.headers["Authorization"] = (
        "Bearer "
        + call(
            "login",
            {
                "role": "parent",
                "code": (cfg.folder / "parent-key.txt").read_text().strip(),
                "device": "Проверка установки",
            },
        )["token"]
    )
    try:
        profiles = call("parent/state")["profiles"]
        keys = call("keys")
        count = len(call("catalogue"))
        verbs = len(call("starter"))
        assert verbs == 30
        print(
            "Profiles",
            len(profiles),
            "active agent keys",
            len(keys),
            "shared entries",
            count,
            "starter",
            verbs,
        )
        if "--empty" in sys.argv:
            assert not profiles and not keys and not count
    finally:
        call("logout", {})
    call("children", status=401)


if __name__ == "__main__":
    main()
