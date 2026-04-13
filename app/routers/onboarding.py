from __future__ import annotations

import stripe
from fastapi import APIRouter, Depends, HTTPException

from app.config import Settings
from app.dependencies import settings_dep
from app.schemas import OnboardingSubmitIn
from app.services.profile_service import save_onboarding_config, upsert_user

router = APIRouter(prefix="/api/v1/onboarding", tags=["onboarding"])


def _infer_provider_from_model(model: str) -> str:
    m = (model or "").lower()
    if m.startswith("anthropic/"):
        return "anthropic"
    if m.startswith("openai/"):
        return "openai"
    if m.startswith("google/") or "gemini" in m:
        return "google"
    return "openrouter"


def _price_for_plan(settings: Settings, plan: str) -> str:
    if plan == "basic":
        return settings.stripe_price_basic
    if plan == "pro":
        return settings.stripe_price_pro
    raise HTTPException(status_code=400, detail="unsupported plan")


@router.post("/submit")
def submit_onboarding(payload: OnboardingSubmitIn, settings: Settings = Depends(settings_dep)) -> dict:
    if not settings.is_stripe_enabled:
        raise HTTPException(status_code=400, detail="stripe is not configured")

    user_id = payload.email.lower()
    llm_provider = _infer_provider_from_model(payload.default_model)
    llm_key = payload.default_llm_key or ""

    upsert_user(user_id=user_id, email=payload.email)

    onboarding_config_id = save_onboarding_config(
        user_id=user_id,
        plan=payload.plan,
        telegram_bot_token=payload.telegram_bot_token,
        llm_provider=llm_provider,
        llm_model=payload.default_model,
        llm_api_key=llm_key,
        extra_env={},
    )

    stripe.api_key = settings.stripe_secret_key
    price_id = _price_for_plan(settings, payload.plan)
    if not price_id:
        raise HTTPException(status_code=400, detail=f"missing Stripe price for plan={payload.plan}")

    base = settings.frontend_base_url.rstrip("/")
    success_url = payload.success_url or f"{base}/frontend/index.html?view=success&session_id={{CHECKOUT_SESSION_ID}}"
    cancel_url = payload.cancel_url or f"{base}/frontend/index.html?view=cancel"

    # Security: only store onboarding_config_id in Stripe metadata.
    session = stripe.checkout.Session.create(
        mode="subscription",
        success_url=success_url,
        cancel_url=cancel_url,
        line_items=[{"price": price_id, "quantity": 1}],
        customer_email=payload.email,
        client_reference_id=user_id,
        metadata={
            "user_id": user_id,
            "plan": payload.plan,
            "onboarding_config_id": str(onboarding_config_id),
        },
    )

    return {
        "ok": True,
        "user_id": user_id,
        "onboarding_config_id": onboarding_config_id,
        "checkout_url": session.url,
        "session_id": session.id,
    }
