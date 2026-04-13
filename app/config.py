from __future__ import annotations

import os
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "easyhermes-api"
    app_env: str = Field(default="dev")
    app_host: str = "0.0.0.0"
    app_port: int = 8080

    database_url: str = "sqlite:///data/easyhermes.db"

    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    stripe_price_basic: str = ""
    stripe_price_pro: str = ""

    modal_app_name: str = "easyhermes-modal"
    modal_environment_name: str = "main"

    allow_profile_hard_delete: bool = False
    frontend_base_url: str = "http://localhost:8080"

    # Generate with: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    fernet_key: str = ""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def is_stripe_enabled(self) -> bool:
        return bool(self.stripe_secret_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()


def sqlite_path_from_url(url: str) -> str:
    prefix = "sqlite:///"
    if not url.startswith(prefix):
        raise ValueError("Only sqlite:/// URLs are supported by this scaffold")
    path = url[len(prefix):]
    return os.path.abspath(path)
