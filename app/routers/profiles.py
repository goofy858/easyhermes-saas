from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.config import Settings
from app.dependencies import settings_dep
from app.schemas import OnboardingConfigIn, ProfileCreateIn
from app.services.profile_service import (
    create_profile_via_modal,
    delete_profile,
    get_profile_logs,
    get_profile_status,
    list_profiles_for_user,
    save_onboarding_config,
)

router = APIRouter(prefix="/api/v1/profiles", tags=["profiles"])


@router.post("/onboarding-config")
def create_onboarding_config(payload: OnboardingConfigIn) -> dict:
    config_id = save_onboarding_config(
        user_id=payload.user_id,
        plan=payload.plan,
        telegram_bot_token=payload.telegram_bot_token,
        llm_provider=payload.llm_provider,
        llm_model=payload.llm_model,
        llm_api_key=payload.llm_api_key,
        extra_env=payload.extra_env,
    )
    return {"ok": True, "onboarding_config_id": config_id}


@router.post("/create")
def create_profile(payload: ProfileCreateIn, settings: Settings = Depends(settings_dep)) -> dict:
    return create_profile_via_modal(settings, payload.user_id, payload.onboarding_config_id)


@router.get("")
def list_profiles(user_id: str | None = None) -> dict:
    return {"ok": True, "profiles": list_profiles_for_user(user_id)}


@router.get("/{profile_name}/status")
def profile_status(profile_name: str, settings: Settings = Depends(settings_dep)) -> dict:
    return {"ok": True, "data": get_profile_status(settings, profile_name)}


@router.get("/{user_id}/logs")
def profile_logs(
    user_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    settings: Settings = Depends(settings_dep),
) -> dict:
    return get_profile_logs(settings, user_id, limit)


@router.delete("/{profile_name}")
def remove_profile(profile_name: str, settings: Settings = Depends(settings_dep)) -> dict:
    result = delete_profile(settings, profile_name)
    return {"ok": True, "result": result}
