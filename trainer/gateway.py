"""Serialise application calls, including every durable notification claim."""

import hmac
import json
import os
import time

from django.conf import settings
from django.db import connections

from . import push


def tick_signature(key, timestamp):
    return hmac.new(key.encode(), ("tick." + str(timestamp)).encode(), "sha256").hexdigest()


class Gateway:
    def tick(self, environ):
        header = environ.get("HTTP_X_SLOVIK_TICK", "")
        ts, _, sig = header.partition(".")
        valid = sig.isascii() and hmac.compare_digest(tick_signature(os.environ["TICK_AUTH"], ts), sig)
        if (
            environ["REQUEST_METHOD"] != "POST"
            or not valid
            or len(ts) != 10
            or not ts.isascii()
            or not ts.isdigit()
            or abs(time.time() - int(ts)) > 120
        ):
            return "404 Not Found", b"{}"
        return "200 OK", json.dumps(push.send_due(self.flush)).encode()

    def dispatch(self, environ):
        if environ["PATH_INFO"] == "/internal/tick":
            status, body = self.tick(environ)
            return status, [("Content-Type", "application/json"), ("Cache-Control", "no-store")], body
        headers = []

        def capture(status, items, exc_info=None):
            headers.extend((status, items))

        response = self.app(environ, capture)
        try:
            body = b"".join(response)
        finally:
            response.close()
        return headers[0], headers[1], body

    def __call__(self, environ, start_response):
        with self.mutex:
            try:
                # Retry a failed barrier before admitting any read or write. A retry of
                # a submitted question is resolved by its unique ID on the server.
                if self.failed:
                    self.flush()
                status, headers, body = self.dispatch(environ)
                self.flush()
            except Exception:
                if not self.failed:
                    raise
                status = "503 Service Unavailable"
                headers = [
                    ("Cache-Control", "no-store"),
                    ("Content-Type", "application/json"),
                    ("Retry-After", "5"),
                ]
                origin = environ.get("HTTP_ORIGIN")
                if origin in settings.ORIGINS:
                    headers.append(("Access-Control-Allow-Origin", origin))
                body = b'{"detail":"Storage unavailable"}'
            finally:
                connections.close_all()
            start_response(status, headers)
            return [body]
