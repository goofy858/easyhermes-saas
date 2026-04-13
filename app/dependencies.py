from __future__ import annotations

import os

from fastapi import Depends

from app.config import Settings, get_settings


def settings_dep() -> Settings:
    return get_settings()


def stripe_enabled(settings: Settings = Depends(settings_dep)) -> bool:
    return bool(settings.stripe_secret_key)


def getenv_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.lower() in ("1", "true", "yes", "on")
