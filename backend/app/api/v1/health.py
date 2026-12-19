"""Health endpoint for process and routing checks."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    """Minimal liveness response."""

    status: Literal["ok"]
    service: str


@router.get("/health", response_model=HealthResponse, summary="Check API health")
async def health_check() -> HealthResponse:
    """Return a process-level liveness response.

    Dependency readiness is intentionally not checked here because the backend
    foundation does not own database or provider integrations yet.
    """

    return HealthResponse(status="ok", service="fleet-api")
