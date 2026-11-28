from fastapi import APIRouter

from app.core.config import get_settings

router = APIRouter(tags=["health"])


@router.get("/health")
async def health() -> dict:
    settings = get_settings()
    return {
        "status": "ok",
        "app": settings.app_name,
        "llm_mode": "claude" if settings.llm_enabled else "offline",
        "model": settings.llm_model if settings.llm_enabled else None,
    }
