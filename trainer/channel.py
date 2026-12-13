"""Short-lived WebSocket retries on the same origin as the HTTP API.

One message, one response. Only a narrow list of replayable operations can use
this channel. The ordinary Django stack (including the persistence barrier) is
the only handler of application data, whichever transport a device chooses.
"""

import asyncio
import gzip
import json
import re

from a2wsgi import WSGIMiddleware
from django.conf import settings

from .transfer import ACCEPT

CHANNEL = "/api/v1/channel"
GET = {"parent/dashboard", "me", "attempts", "words", "catalogue", "starter", "stats", "push"}
POST = {"practice/today", "practice/today/start", "practice/pack", "practice/sync", "parts", "logout"}


def decode(text, origin, host):
    if not text or len(text) > 160_000:
        raise ValueError
    item = json.loads(text)
    if not isinstance(item, dict) or item.keys() - {"path", "token", "body"}:
        raise ValueError
    path = item["path"]
    if not isinstance(path, str) or not isinstance(item["token"], str):
        raise ValueError
    name, _, query = path.partition("?")
    if name not in GET | POST or not re.fullmatch(r"[!-~]{0,4096}", query):
        raise ValueError
    if not re.fullmatch(r"sd_[a-zA-Z0-9_-]{48}", item["token"]):
        raise ValueError
    if name in POST:
        if query or not isinstance(item.get("body"), dict):
            raise ValueError
        body = json.dumps(item["body"], allow_nan=False).encode()
    elif "body" in item:
        raise ValueError
    else:
        body = b""
    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": "POST" if name in POST else "GET",
        "scheme": "https",
        "path": "/api/v1/" + name,
        "query_string": query.encode("ascii"),
        "headers": [
            (b"host", host),
            (b"origin", origin),
            (b"authorization", b"Bearer " + item["token"].encode("ascii")),
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
            (b"accept", ACCEPT.encode()),
            (b"accept-encoding", b"gzip"),
        ],
    }
    return scope, body


async def exchange(http, scope, body):
    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    response = bytearray()
    status = 500
    compressed = False

    async def collect(event):
        nonlocal status, compressed
        if event["type"] == "http.response.start":
            status = event["status"]
            compressed = dict(event["headers"]).get(b"content-encoding") == b"gzip"
        else:
            response.extend(event.get("body", b""))

    await http(scope, receive, collect)
    # Preserve the HTTP status including 401 so the phone can clear a revoked session.
    data = bytes(response) if compressed else gzip.compress(response, compresslevel=5)
    return f"{status:03}".encode() + data


async def socket(http, scope, receive, send):
    if (await receive())["type"] != "websocket.connect":
        return
    headers = dict(scope.get("headers", []))
    origin = headers.get(b"origin", b"")
    host = headers.get(b"host", b"")
    if (
        scope["path"] != CHANNEL
        or scope.get("query_string")
        or not host
        or origin.decode("latin1") not in settings.ORIGINS
    ):
        await send({"type": "websocket.close", "code": 1008})
        return
    await send({"type": "websocket.accept"})
    try:
        event = await asyncio.wait_for(receive(), timeout=4)
        if event["type"] != "websocket.receive":
            return
        request, body = decode(event.get("text"), origin, host)
    except (KeyError, ValueError, TypeError, OverflowError, RecursionError, TimeoutError):
        await send({"type": "websocket.close", "code": 1008})
        return
    response = await exchange(http, request, body)
    try:
        await send({"type": "websocket.send", "bytes": response})
        await send({"type": "websocket.close", "code": 1000})
    except OSError:
        # A client may disconnect after the server committed its operations.
        return


def application(store):
    http = WSGIMiddleware(store, workers=1, send_queue_size=1)

    async def serve(scope, receive, send):
        if scope["type"] == "http":
            await http(scope, receive, send)
        elif scope["type"] == "websocket":
            await socket(http, scope, receive, send)
        elif scope["type"] == "lifespan":
            while True:
                event = await receive()
                if event["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                elif event["type"] == "lifespan.shutdown":
                    await send({"type": "lifespan.shutdown.complete"})
                    return

    return serve
