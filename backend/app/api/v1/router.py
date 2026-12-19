"""Version 1 route registry."""

from fastapi import APIRouter

from app.api.v1.health import router as health_router
from app.api.v1.operations import router as operations_router

router = APIRouter()
router.include_router(health_router)
router.include_router(operations_router)
