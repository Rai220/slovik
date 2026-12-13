"""Optional transport for large responses on links that stall mid-download.

Small responses remain normal JSON. Only the same authenticated device can
resume an immutable response. No keys or parameters containing text in URLs.
The short-lived buffer lives only in the single API process, never on disk.
"""

import base64
import gzip
import secrets

from django.core.cache.backends.locmem import LocMemCache
from django.http import JsonResponse
from django.utils.cache import patch_vary_headers
from ninja.errors import HttpError

ACCEPT = "application/vnd.slovik.parts+json"
LIMIT = 14 * 1024
PART = 10 * 1024  # space for base64 and the JSON envelope
buffers = LocMemCache("slovik-parts", {"MAX_ENTRIES": 24})
ROUTES = {
    "/api/v1/" + path
    for path in (
        "parent/dashboard",
        "practice/pack",
        "practice/today",
        "practice/today/start",
        "practice/sync",
        "words",
        "attempts",
        "catalogue",
        "starter",
        "stats",
    )
}


def bounded(request, response):
    if request.path_info not in ROUTES or response.status_code != 200:
        return response
    patch_vary_headers(response, ["Accept"])
    if (
        len(response.content) <= LIMIT
        or ACCEPT not in request.headers.get("Accept", "")
        or getattr(getattr(request, "auth", None), "role", "") not in ("parent", "child")
    ):
        return response
    data = response.content
    if not response.has_header("Content-Encoding"):
        data = gzip.compress(data, compresslevel=5)
    elif response["Content-Encoding"] != "gzip":
        return response
    count = (len(data) + PART - 1) // PART
    if count > 256:
        return response
    key = secrets.token_hex(16)
    if count > 1:
        buffers.set(f"{request.auth.id}:{key}", data, timeout=90)
    result = JsonResponse(
        {"_parts": key, "count": count, "data": base64.b64encode(data[:PART]).decode("ascii")}
    )
    patch_vary_headers(result, ["Accept", "Accept-Encoding"])
    return result


def part(device, key, index):
    data = buffers.get(f"{device.id}:{key}")
    if not data or index * PART >= len(data):
        raise HttpError(410, "Время загрузки вышло. Обновите данные.")
    return {"data": base64.b64encode(data[index * PART : (index + 1) * PART]).decode("ascii")}
