from fastapi import APIRouter, Depends

from app.config import Settings, get_settings

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health")
def health_check(settings: Settings = Depends(get_settings)) -> dict:
    return {
        "status": "ok",
        "app": settings.app_name,
        "gemini_configured": bool(
            settings.gemini_api_key and settings.gemini_api_key != "sua_chave_gemini_aqui"
        ),
        "smtp_configured": settings.is_smtp_configured,
        "scheduler_enabled": settings.scheduler_enabled,
    }
