"""Health endpoint for process and routing checks."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text

from app.db.session import make_session_factory

router = APIRouter(tags=["health"])
SessionFactory = make_session_factory()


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


@router.get("/health/ready", summary="Check API and database readiness")
def readiness_check() -> dict[str, str]:
    """Check process and configured database connectivity."""
    with SessionFactory() as session:
        session.execute(text("SELECT 1"))
    return {"status": "ready", "database": "ok"}
