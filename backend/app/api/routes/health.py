from fastapi import APIRouter

from app.core.config import get_settings
from app.services import llm

router = APIRouter(tags=["health"])


@router.get("/health")
async def health() -> dict:
    return {
        "status": "ok",
        "app": get_settings().app_name,
        "llm_mode": llm.provider() or "offline",  # bedrock | anthropic | offline
        "models": llm.models(),  # per agent role
    }
