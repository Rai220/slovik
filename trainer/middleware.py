from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.utils.cache import patch_vary_headers

from .transfer import bounded


class Boundary:
    """The API never accepts ambient authentication, including cookies."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.get_host()
        origin = request.headers.get("Origin")
        if origin and origin not in settings.ORIGINS:
            return JsonResponse({"detail": "Источник запрещён"}, status=403)
        if request.method == "OPTIONS":
            response = HttpResponse(status=204)
            response["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
            response["Access-Control-Allow-Headers"] = "Accept, Authorization, Content-Type, Idempotency-Key"
            response["Access-Control-Max-Age"] = "600"
        elif request.method not in ("GET", "HEAD") and request.content_type != "application/json":
            response = JsonResponse({"detail": "Нужен JSON"}, status=415)
        else:
            response = bounded(request, self.get_response(request))
        if origin:
            response["Access-Control-Allow-Origin"] = origin
        response["Cache-Control"] = "no-store, private"
        response["Content-Security-Policy"] = (
            "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
        )
        patch_vary_headers(response, ["Origin"])
        return response
