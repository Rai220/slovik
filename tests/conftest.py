import uuid
from pathlib import Path

import pytest
from django.contrib.auth.hashers import make_password
from django.test import Client

from trainer.models import Family
from trainer.security import code_text


def pytest_configure(config):
    (Path(__file__).parents[1] / "tmp").mkdir(exist_ok=True)


class API:
    def __init__(self, token=""):
        self.client = Client()
        self.headers = {"Authorization": "Bearer " + token} if token else {}

    def get(self, path, status=200):
        r = self.client.get("/api/v1/" + path, headers=self.headers)
        assert r.status_code == status, (path, r.status_code, r.content[:400])
        return r.json()

    def post(self, path, data=None, status=200, key=None):
        headers = self.headers.copy()
        if key is not False:
            headers["Idempotency-Key"] = key or str(uuid.uuid4())
        r = self.client.post(
            "/api/v1/" + path,
            data if data is not None else {},
            content_type="application/json",
            headers=headers,
        )
        assert r.status_code == status, (path, r.status_code, r.content[:400])
        return r.json()

    def add(self, ids, items, **opts):
        return self.post("words/batch", {"items": items, "child_ids": ids, "dry_run": False, **opts})

    def connect(self, child_id):
        code = self.post(f"children/{child_id}/code")["code"]
        return API(API().post("login", {"role": "child", "code": code})["token"])

    def next(self, **fields):
        return self.post("practice/next", fields)

    def question(self):
        q = self.next()
        for _ in range(20):
            if q["kind"] != "intro":
                return q
            q = self.next(ack_intro=q["intro_id"])
        raise AssertionError("Too many introductions")

    def answer(self, q, answer=None, action="answer", status=200):
        body = {"question_id": q["question_id"], "action": action}
        if answer is not None:
            body["answer"] = answer
        if "ticket" in q:
            body["ticket"] = q["ticket"]
        return self.post("practice/answer", body, status)


@pytest.fixture
def parent(settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
    key = code_text(24)
    Family.objects.create(id=1, password=make_password(key))
    return API(API().post("login", {"role": "parent", "code": key})["token"])


@pytest.fixture
def family(parent):
    a, b = [parent.post("children", {"name": n})["id"] for n in ("Миша", "Вика")]
    return parent, a, b, parent.connect(a), parent.connect(b)


WHEEL = {"en": "wheel", "ru": "колесо"}
GO = {
    "type": "irregular_verb",
    "en": "go",
    "ru": "идти, ехать",
    "forms": {"v1": ["go"], "v2": ["went"], "v3": ["gone"]},
    "prompts": {"v2": "Yesterday I ___ to school.", "v3": "She has already ___ home."},
}
