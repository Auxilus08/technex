"""Contract tests for the backend foundation.

These tests use a small direct ASGI harness so they do not depend on the
installed Starlette test-client adapter. The harness also verifies that the
application can complete a real in-process request/response cycle.
"""

import asyncio
from collections.abc import MutableMapping
from typing import Any, cast

from app.api.router import router as api_router
from app.api.v1.health import HealthResponse, health_check
from app.api.v1.health import router as health_router
from app.api.v1.router import router as v1_router
from app.main import app


async def _asgi_request(
    *, origin: str | None = None
) -> tuple[list[MutableMapping[str, Any]], list[dict[str, Any]]]:
    messages: list[MutableMapping[str, Any]] = []
    request_messages = [
        {"type": "http.request", "body": b"", "more_body": False},
    ]

    async def receive() -> MutableMapping[str, Any]:
        return request_messages.pop(0)

    async def send(message: MutableMapping[str, Any]) -> None:
        messages.append(message)

    headers = [(b"host", b"testserver")]
    if origin is not None:
        headers.append((b"origin", origin.encode()))
    scope: dict[str, Any] = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/api/v1/health",
        "raw_path": b"/api/v1/health",
        "query_string": b"",
        "headers": headers,
        "server": ("testserver", 80),
        "client": ("testclient", 123),
        "root_path": "",
    }
    await app(scope, receive, send)
    return messages, request_messages


def test_health_endpoint() -> None:
    response = asyncio.run(health_check())

    assert response.model_dump() == {"status": "ok", "service": "fleet-api"}


def test_versioned_health_route_is_registered() -> None:
    assert len(app.routes) == 5

    api_inclusion = cast(Any, api_router.routes[0])
    v1_inclusion = cast(Any, v1_router.routes[0])
    health_route = cast(Any, health_router.routes[0])

    assert api_inclusion.include_context.prefix == "/v1"
    assert v1_inclusion.include_context.prefix == ""
    assert health_route.path == "/health"
    assert health_route.methods == {"GET"}
    assert health_route.response_model is HealthResponse


def test_api_router_is_included_under_configured_api_prefix() -> None:
    included_router = cast(
        Any, next(route for route in app.routes if hasattr(route, "include_context"))
    )

    assert included_router.include_context.prefix == "/api"
    assert included_router.original_router is api_router


def test_health_completes_in_process_asgi_request() -> None:
    messages, _ = asyncio.run(_asgi_request())

    assert messages[0]["type"] == "http.response.start"
    assert messages[0]["status"] == 200
    assert messages[1] == {
        "type": "http.response.body",
        "body": b'{"status":"ok","service":"fleet-api"}',
    }


def test_health_applies_configured_cors_header() -> None:
    messages, _ = asyncio.run(_asgi_request(origin="http://localhost:5173"))

    response_headers = dict(messages[0]["headers"])
    assert response_headers[b"access-control-allow-origin"] == b"http://localhost:5173"
    assert response_headers[b"access-control-allow-credentials"] == b"true"
