"""In-process tests for configuration and safe API error contracts."""

import asyncio
import json
from collections.abc import Callable
from typing import Any, cast

from app.core.config import Settings
from app.main import app
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import Request


def _request(*, request_id: str | None = None) -> Request:
    headers: list[tuple[bytes, bytes]] = []
    if request_id is not None:
        headers.append((b"x-request-id", request_id.encode()))
    scope: dict[str, Any] = {
        "type": "http",
        "method": "GET",
        "path": "/api/v1/health",
        "raw_path": b"/api/v1/health",
        "query_string": b"",
        "headers": headers,
    }
    return Request(scope)


def _json_body(response: JSONResponse) -> dict[str, Any]:
    body = response.body
    assert isinstance(body, bytes)
    return cast(dict[str, Any], json.loads(body.decode("utf-8")))


def _handler(exception_type: type[Exception]) -> Callable[..., Any]:
    return app.exception_handlers[exception_type]


def test_settings_parse_json_cors_origins(monkeypatch: Any) -> None:
    monkeypatch.setenv("APP_NAME", "Contract Test API")
    monkeypatch.setenv("DEBUG", "true")
    monkeypatch.setenv("CORS_ORIGINS", '["https://dashboard.example", "http://localhost:3000"]')

    settings = Settings()

    assert settings.app_name == "Contract Test API"
    assert settings.debug is True
    assert settings.cors_origins == (
        "https://dashboard.example",
        "http://localhost:3000",
    )


def test_validation_errors_use_stable_envelope() -> None:
    exception = RequestValidationError(
        [
            {
                "type": "missing",
                "loc": ("body", "vehicle_id"),
                "msg": "Field required",
                "input": {},
            }
        ]
    )
    response = asyncio.run(
        _handler(RequestValidationError)(_request(request_id="req-123"), exception)
    )

    assert response.status_code == 422
    assert _json_body(response) == {
        "error": {
            "code": "VALIDATION_ERROR",
            "message": "Request validation failed.",
            "details": [{"field": "body.vehicle_id", "reason": "Field required"}],
            "request_id": "req-123",
        }
    }


def test_http_errors_do_not_expose_structured_details() -> None:
    exception = StarletteHTTPException(
        status_code=404,
        detail=cast(Any, {"internal": "database table name"}),
    )
    response = asyncio.run(_handler(StarletteHTTPException)(_request(), exception))

    assert response.status_code == 404
    assert _json_body(response) == {
        "error": {
            "code": "HTTP_ERROR",
            "message": "The request could not be completed.",
            "details": None,
            "request_id": _json_body(response)["error"]["request_id"],
        }
    }


def test_unexpected_errors_are_redacted_and_have_request_id() -> None:
    response = asyncio.run(
        _handler(Exception)(_request(request_id="a" * 200), RuntimeError("secret detail"))
    )
    body = _json_body(response)

    assert response.status_code == 500
    assert body["error"]["code"] == "INTERNAL_ERROR"
    assert body["error"]["message"] == "An unexpected error occurred."
    assert body["error"]["details"] is None
    assert body["error"]["request_id"] == "a" * 128
    assert "secret detail" not in response.body.decode("utf-8")
