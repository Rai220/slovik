"""Document the common transport and the response shapes used by the Hermes client."""

from ninja import NinjaAPI
from ninja.renderers import JSONRenderer


class CompactJSON(JSONRenderer):
    json_dumps_params = {"ensure_ascii": False, "separators": (",", ":")}


ERRORS = {
    400: "Не удалось разобрать JSON или отсутствует обязательный Idempotency-Key",
    401: "Неверный код, истёкшая сессия или отозванный ключ",
    403: "Недостаточно прав на действие или хотя бы один профиль",
    404: "Ресурс не существует либо недоступен этому профилю",
    409: "Закрытый вопрос, новая версия карточки или другое тело с тем же ключом",
    415: "Для изменений нужен Content-Type application/json",
    422: "Проверьте поля. Пакет с ошибками не записан",
    429: "Повторите вход через 10 минут",
    503: "Хранилище временно недоступно. Повторите запрос с тем же идентификатором",
}
BATCH = {
    "created_entries": 2,
    "children": [
        {"child_id": 12, "assigned": 2, "already_assigned": 0, "promoted": 0},
        {"child_id": 19, "assigned": 2, "already_assigned": 0, "promoted": 0},
    ],
    "errors": [],
    "rejected": 0,
    "rows": [
        {"line": 1, "new": True, "assigned": 2, "existing": 0, "promoted": 0},
        {"line": 2, "new": True, "assigned": 2, "existing": 0, "promoted": 0},
    ],
}
EXAMPLES = {
    "/children": [{"id": 12, "name": "Аня", "daily": 5, "lesson_size": 10, "reminder": "18:00"}],
    "/words/batch": BATCH,
    "/assignments": {
        **BATCH,
        "created_entries": 0,
        "rows": [{**row, "new": False} for row in BATCH["rows"]],
    },
    "/practice/next": {
        "kind": "question",
        "question_id": "12345678-1234-1234-1234-123456789012",
        "type": "irregular_verb",
        "form": "v3",
        "prompt": "Идти, ехать",
        "gap": "She has already ___ home.",
        "remaining_in_session": 4,
    },
    "/practice/answer": {
        "kind": "feedback",
        "question_id": "12345678-1234-1234-1234-123456789012",
        "correct": False,
        "form": "v3",
        "answers": ["gone"],
        "answer": "went",
        "score": 0,
        "result": "wrong",
        "due": "2026-12-16T10:11:12+00:00",
    },
    "/stats": {
        "child_id": 12,
        "from": "2026-12-16",
        "to": "2026-12-16",
        "checked": 3,
        "attempts": 5,
        "first_correct": 1,
        "first_total": 3,
        "counts": {"correct": 3, "wrong": 1, "dont_know": 1, "hint": 0},
    },
    "/attempts": {
        "page": 1,
        "limit": 100,
        "total": 1,
        "items": [
            {
                "id": 44,
                "form": "v3",
                "answer": "went",
                "answers": ["gone"],
                "result": "wrong",
                "at": "2026-12-16T10:00:00+00:00",
            }
        ],
    },
    "/words": {
        "page": 1,
        "limit": 100,
        "total": 1,
        "items": [
            {
                "id": 1,
                "entry_id": 7,
                "en": "wheel",
                "ru": "колесо",
                "forms": {"word": ["wheel"]},
                "sets": ["Lesson 5"],
                "score": 1,
            }
        ],
        "drafts": [],
    },
    "/difficult": {
        "page": 1,
        "limit": 100,
        "total": 1,
        "items": [
            {"id": 2, "en": "go", "form": "v3", "failures": 1, "attempts": 2, "last_miss": "went"}
        ],
    },
}


class FamilyAPI(NinjaAPI):
    def get_openapi_schema(self, *, path_prefix=None, path_params=None):
        result = super().get_openapi_schema(path_prefix=path_prefix, path_params=path_params)
        result["components"]["schemas"]["Problem"] = {
            "type": "object",
            "properties": {
                "detail": {
                    "oneOf": [{"type": "string"}, {"type": "array", "items": {"type": "object"}}]
                },
                "errors": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"line": {"type": "integer"}, "reason": {"type": "string"}},
                    },
                },
            },
        }
        for full, methods in result["paths"].items():
            route = full.removeprefix(path_prefix or "/api/v1")
            for method, operation in methods.items():
                responses = operation["responses"]
                codes = [401, 403, 404, 422, 503]
                if method == "post":
                    codes.extend([400, 409, 415])
                if route == "/login":
                    codes.append(429)
                for code in codes:
                    example = {"detail": ERRORS[code]}
                    if route == "/words/batch" and code == 422:
                        example = {
                            "errors": [{"line": 2, "reason": "Укажите перевод"}],
                            "created_entries": 0,
                        }
                    responses[code] = {
                        "description": ERRORS[code],
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/Problem"},
                                "example": example,
                            }
                        },
                    }
                if method == "post" and route in (
                    "/personal",
                    "/words/batch",
                    "/assignments",
                    "/children",
                ):
                    operation.setdefault("parameters", []).append(
                        {
                            "name": "Idempotency-Key",
                            "in": "header",
                            "required": route == "/personal",
                            "schema": {"type": "string", "maxLength": 128},
                            "example": "lesson-5-2026-12-16-v1",
                            "description": "Неизменный ключ операции. Обязателен для /personal и для импорта или назначения с dry_run=false. Повтор разрешён только с тем же телом.",
                        }
                    )
                if route in EXAMPLES and not (route == "/children" and method == "post"):
                    responses[200]["content"] = {"application/json": {"example": EXAMPLES[route]}}
        return result
