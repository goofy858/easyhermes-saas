from __future__ import annotations

from pydantic import BaseModel, EmailStr, Field


class UserUpsert(BaseModel):
    user_id: str = Field(min_length=3, max_length=128)
    email: EmailStr | None = None


class OnboardingConfigIn(BaseModel):
    user_id: str = Field(min_length=3)
    plan: str = Field(pattern="^(basic|pro)$")
    telegram_bot_token: str = Field(min_length=10)
    llm_provider: str = Field(min_length=2)
    llm_model: str = Field(min_length=2)
    llm_api_key: str = Field(min_length=8)
    extra_env: dict[str, str] | None = None


class OnboardingSubmitIn(BaseModel):
    email: EmailStr
    plan: str = Field(pattern="^(basic|pro)$")
    telegram_bot_token: str = Field(min_length=10)
    default_llm_key: str | None = None
    default_model: str = "anthropic/claude-sonnet-4"
    success_url: str | None = None
    cancel_url: str | None = None


class CheckoutSessionIn(BaseModel):
    user_id: str
    plan: str = Field(pattern="^(basic|pro)$")
    onboarding_config_id: int
    success_url: str
    cancel_url: str


class ProfileCreateIn(BaseModel):
    user_id: str
    onboarding_config_id: int


class BillingCancelIn(BaseModel):
    user_id: str


class ProfileOut(BaseModel):
    user_id: str
    profile_name: str
    plan: str
    status: str
    telegram_bot_link: str | None = None
    modal_job_ref: str | None = None


class StripeWebhookAck(BaseModel):
    ok: bool
    event_type: str
