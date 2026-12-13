#!/usr/bin/env python3
"""Dependency-free client for the scoped Hermes key. No parent credentials or grading logic."""

import argparse
import datetime as dt
import json
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from zoneinfo import ZoneInfo


class ClientError(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kw):
        return None


def request(path, params=None, body=None, key=None):
    token = os.getenv("TRAINER_API_TOKEN", "")
    if not token.startswith("sh_"):
        raise ClientError("Нужен ключ Hermes в TRAINER_API_TOKEN")
    base = os.getenv("TRAINER_BASE_URL", "").rstrip("/")
    url = urllib.parse.urlsplit(base)
    if (
        (
            url.scheme != "https"
            and not (url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1"})
        )
        or not url.hostname
        or url.username
        or url.password
        or url.query
        or url.fragment
    ):
        raise ClientError("TRAINER_BASE_URL должен быть доверенным HTTPS-адресом сервера")
    endpoint = base + ("" if base.endswith("/api/v1") else "/api/v1") + "/" + path
    if params:
        endpoint += "?" + urllib.parse.urlencode(params)
    headers = {"Authorization": "Bearer " + token, "Accept": "application/json"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()
    if key:
        headers["Idempotency-Key"] = key
    req = urllib.request.Request(endpoint, data=data, headers=headers)
    opener = urllib.request.build_opener(
        NoRedirect(), urllib.request.HTTPSHandler(context=ssl.create_default_context())
    )
    try:
        with opener.open(req, timeout=50) as response:
            return json.load(response)
    except urllib.error.HTTPError as err:
        try:
            detail = json.load(err)
            message = detail.get("errors") or detail.get("detail") or "ошибка запроса"
        except (ValueError, AttributeError):
            message = "ошибка сервиса"
        raise ClientError(f"HTTP {err.code} · {message}") from None
    except (OSError, ValueError) as err:
        raise ClientError(
            "Нет подтверждения от сервера. Для записи повторите то же тело с тем же ключом."
        ) from err


def resolve(args, profiles):
    if args.all:
        ids = [p["id"] for p in profiles]
    else:
        ids = []
        requested = args.child or []
        for value in requested:
            if value.startswith("#") and value[1:].isdigit():
                matches = [p for p in profiles if p["id"] == int(value[1:])]
            else:
                matches = [
                    p for p in profiles if p["name"].strip().casefold() == value.strip().casefold()
                ]
            if len(matches) != 1:
                raise ClientError(
                    "Получатель не найден или имя неоднозначно. Укажите --child '#ID' из списка children."
                )
            ids.append(matches[0]["id"])
    if not ids or len(set(ids)) != len(ids):
        raise ClientError("Нужны однозначные получатели без повторений. Для всех используйте --all.")
    return ids


def pages(path, params):
    seen = 0
    page = 1
    while True:
        r = request(path, {**params, "page": page, "limit": 200})
        yield from r["items"]
        seen += len(r["items"])
        if not r["items"] or seen >= r["total"]:
            break
        page += 1


def write_args(parser):
    parser.add_argument("--set", default="", dest="set_name")
    parser.add_argument("--commit", action="store_true", help="Записать после предпросмотра")
    parser.add_argument("--key", help="Один неизменный Idempotency-Key на всю операцию")


def arguments():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("children")
    commands.add_parser("new-key", help="Создать идентификатор операции, не ключ доступа")
    for action in ["import", "assign", "words", "stats", "attempts", "difficult", "daily", "starter"]:
        p = commands.add_parser(action)
        receivers = p.add_mutually_exclusive_group(required=True)
        receivers.add_argument("--child", action="append", help="Имя или #ID, можно повторять")
        receivers.add_argument("--all", action="store_true", help="Все доступные ключу дети")
        if action in ("import", "assign"):
            write_args(p)
            if action == "import":
                p.add_argument("file", help="JSON-массив слов или - для stdin")
            else:
                p.add_argument("--entry", type=int, action="append", required=True)
        elif action == "starter":
            p.add_argument("--count", type=int, default=10)
        else:
            p.add_argument("--from", dest="start")
            p.add_argument("--to", dest="end")
            p.add_argument("--set", dest="set_name")
            p.add_argument("--type", choices=["word", "irregular_verb"])
            p.add_argument("--source", choices=["personal", "required", "parent", "hermes"])
            p.add_argument("--form", choices=["word", "v1", "v2", "v3"])
            p.add_argument("--result", choices=["correct", "wrong", "dont_know", "hint"])
            p.add_argument("--word", type=int, dest="assignment_id")
            p.add_argument("--query", dest="q")
            p.add_argument("--page", type=int, default=1)
            p.add_argument("--limit", type=int, default=100)
    return parser.parse_args()


def run(args):
    if args.action == "new-key":
        return {"key": str(uuid.uuid4())}
    profiles = request("children")
    if args.action == "children":
        return profiles
    ids = resolve(args, profiles)
    if args.action in ("import", "assign"):
        if args.commit and not args.key:
            raise ClientError("Запись требует --key с постоянным идентификатором операции")
        data = {"child_ids": ids, "set_name": args.set_name, "dry_run": not args.commit}
        if args.action == "import":
            raw = (
                sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8-sig")
            )
            items = json.loads(raw)
            if isinstance(items, dict) and set(items) == {"items"}:
                items = items["items"]
            if not isinstance(items, list) or not items or not all(isinstance(i, dict) for i in items):
                raise ClientError("В файле должен быть только массив слов, без адресатов, прав и команд")
            data["items"] = items
            path = "words/batch"
        else:
            data["entry_ids"] = args.entry
            path = "assignments"
        result = request(path, body=data, key=args.key if args.commit else None)
        return {
            "mode": "saved" if args.commit else "preview",
            "recipients": [p["name"] for p in profiles if p["id"] in ids],
            **result,
        }
    if args.action == "starter":
        if len(ids) != 1 or not 1 <= args.count <= 30:
            raise ClientError("Выберите один профиль и от 1 до 30 слов")
        known = {
            w["en"].casefold() for w in pages("words", {"child_id": ids[0], "type": "irregular_verb"})
        }
        return [w for w in request("starter") if w["en"].casefold() not in known][: args.count]
    key_map = {"start": "from", "end": "to"}
    params = {
        key_map.get(k, k): v
        for k, v in vars(args).items()
        if k not in ["child", "all", "action"] and v is not None
    }
    result = []
    for child_id in ids:
        query = {**params, "child_id": child_id}
        if args.action == "daily":
            yesterday = dt.datetime.now(
                ZoneInfo(os.getenv("TRAINER_TIME_ZONE", "Europe/Moscow"))
            ).date() - dt.timedelta(days=1)
            query.setdefault("from", str(yesterday))
            query.setdefault("to", query["from"])
            r = request("stats", query)
            missed = [w for w in r["words"] if w["first"] is False]
            wrong = [a for a in pages("attempts", query) if a["result"] != "correct"]
            value = {
                k: r[k]
                for k in [
                    "name",
                    "from",
                    "to",
                    "attempts",
                    "checked",
                    "first_correct",
                    "first_total",
                    "url",
                ]
            }
            value["missed"] = [{"en": w["en"], "forms": w["missed"]} for w in missed]
            value["errors"] = [
                {k: a[k] for k in ["en", "form", "answer", "answers", "result", "at"]} for a in wrong
            ]
        else:
            value = request(args.action, query)
        result.append({"child_id": child_id, "data": value})
    return result


if __name__ == "__main__":
    try:
        print(json.dumps(run(arguments()), ensure_ascii=False, indent=2))
    except (ClientError, ValueError, OSError) as err:
        print(str(err), file=sys.stderr)
        raise SystemExit(1) from None
