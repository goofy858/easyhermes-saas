from __future__ import annotations

from typing import Any

import modal

from app.config import Settings


class ModalHermesClient:
    def __init__(self, settings: Settings):
        self.settings = settings

    def _fn(self, function_name: str):
        return modal.Function.from_name(
            self.settings.modal_app_name,
            function_name,
            environment_name=self.settings.modal_environment_name,
        )

    def create_or_update_profile(self, **kwargs) -> dict[str, Any]:
        fn = self._fn("create_or_update_profile")
        return fn.remote(**kwargs)

    def start_gateway(self, profile_name: str) -> str:
        fn = self._fn("run_profile_gateway")
        call = fn.spawn(profile_name)
        return call.object_id

    def list_profiles(self) -> dict[str, Any]:
        fn = self._fn("list_profiles")
        return fn.remote()

    def get_profile_status(self, profile_name: str) -> dict[str, Any]:
        fn = self._fn("get_profile_status")
        return fn.remote(profile_name)

    def get_profile_logs(self, profile_name: str, limit: int = 50) -> dict[str, Any]:
        fn = self._fn("get_profile_logs")
        return fn.remote(profile_name, limit)

    def delete_profile(self, profile_name: str, hard_delete: bool) -> dict[str, Any]:
        fn = self._fn("delete_profile")
        return fn.remote(profile_name, hard_delete)

    def create_template_profile(self) -> dict[str, Any]:
        fn = self._fn("create_template_profile")
        return fn.remote()
