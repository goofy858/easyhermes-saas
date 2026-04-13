from __future__ import annotations

import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import modal
import yaml

APP_NAME = "easyhermes-modal"
DATA_ROOT = Path("/root/hermes_data")
PROFILES_ROOT = DATA_ROOT / "profiles"
LOGS_ROOT = DATA_ROOT / "logs"
TEMPLATE_PROFILE = "template-pro"

app = modal.App(APP_NAME)

image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("git", "curl")
    .pip_install("hermes-agent>=0.8.0", "pyyaml>=6.0.1", "fastapi>=0.115.0")
)

profiles_volume = modal.Volume.from_name("easyhermes-profiles", create_if_missing=True)


def _run(cmd: list[str], env: dict[str, str] | None = None, timeout: int = 120) -> tuple[int, str]:
    proc = subprocess.run(
        cmd,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    out = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
    return proc.returncode, out.strip()


def _safe_profile_name(user_id: str) -> str:
    name = re.sub(r"[^a-zA-Z0-9_-]", "-", user_id).strip("-_").lower()
    return name[:64] or "user"


def _hermes_env() -> dict[str, str]:
    env = os.environ.copy()
    env["HERMES_HOME"] = str(DATA_ROOT)
    return env


def _profile_dir(profile_name: str) -> Path:
    return PROFILES_ROOT / profile_name


def _profile_log_dir(profile_name: str) -> Path:
    return LOGS_ROOT / profile_name


def _gateway_log_file(profile_name: str) -> Path:
    return _profile_log_dir(profile_name) / "gateway.log"


def _tail_lines(path: Path, limit: int) -> list[str]:
    if limit <= 0 or not path.exists():
        return []
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return lines[-limit:]


def _load_env(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        key, _, value = s.partition("=")
        out[key.strip()] = value.strip()
    return out


def _write_env(path: Path, values: dict[str, str]) -> None:
    lines = [f"{k}={v}" for k, v in sorted(values.items()) if v is not None]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _ensure_terminal_modal(config_path: Path, cpu: float = 2.0, memory_mb: int = 4096, disk_mb: int = 4096) -> None:
    config: dict[str, Any] = {}
    if config_path.exists():
        config = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}

    terminal = config.setdefault("terminal", {})
    terminal["backend"] = "modal"
    terminal["modal"] = {
        "cpu": cpu,
        "memory": memory_mb,
        "disk": disk_mb,
        "persistent": True,
    }

    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(yaml.safe_dump(config, sort_keys=False, allow_unicode=True), encoding="utf-8")


@app.function(
    image=image,
    volumes={str(DATA_ROOT): profiles_volume},
    timeout=60 * 5,
)
def create_template_profile() -> dict[str, Any]:
    """Create template-pro profile once and preconfigure modal terminal backend."""
    PROFILES_ROOT.mkdir(parents=True, exist_ok=True)
    env = _hermes_env()

    profile_path = _profile_dir(TEMPLATE_PROFILE)
    if not profile_path.exists():
        code, output = _run(["hermes", "profile", "create", TEMPLATE_PROFILE], env=env)
        if code != 0:
            return {"ok": False, "error": output}

    _ensure_terminal_modal(profile_path / "config.yaml")

    template_env = _load_env(profile_path / ".env")
    template_env.setdefault("GATEWAY_ALLOW_ALL_USERS", "false")
    template_env.setdefault("TELEGRAM_ALLOWED_USERS", "")
    _write_env(profile_path / ".env", template_env)

    profiles_volume.commit()
    return {"ok": True, "profile": TEMPLATE_PROFILE}


@app.function(
    image=image,
    volumes={str(DATA_ROOT): profiles_volume},
    timeout=60 * 5,
)
def create_or_update_profile(
    user_id: str,
    telegram_bot_token: str,
    llm_provider: str,
    llm_model: str,
    llm_api_key: str,
    extra_env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """
    Create a dedicated profile by cloning template-pro and inject tenant secrets.
    """
    if not telegram_bot_token or not llm_api_key:
        return {"ok": False, "error": "telegram_bot_token and llm_api_key are required"}

    extra_env = extra_env or {}
    profile_name = _safe_profile_name(user_id)
    profile_path = _profile_dir(profile_name)

    env = _hermes_env()
    PROFILES_ROOT.mkdir(parents=True, exist_ok=True)

    if not _profile_dir(TEMPLATE_PROFILE).exists():
        code, output = _run(["hermes", "profile", "create", TEMPLATE_PROFILE], env=env)
        if code != 0:
            return {"ok": False, "error": output}
        _ensure_terminal_modal(_profile_dir(TEMPLATE_PROFILE) / "config.yaml")

    if not profile_path.exists():
        code, output = _run(["hermes", "profile", "create", profile_name, "--clone", TEMPLATE_PROFILE], env=env)
        if code != 0:
            return {"ok": False, "error": output}

    profile_env = _load_env(profile_path / ".env")
    profile_env.update(
        {
            "TELEGRAM_BOT_TOKEN": telegram_bot_token,
            "LLM_MODEL": llm_model,
            "GATEWAY_ALLOW_ALL_USERS": "false",
        }
    )

    provider_key_map = {
        "openrouter": "OPENROUTER_API_KEY",
        "anthropic": "ANTHROPIC_API_KEY",
        "openai": "OPENAI_API_KEY",
        "google": "GEMINI_API_KEY",
    }
    provider_key = provider_key_map.get(llm_provider.lower(), "OPENROUTER_API_KEY")
    profile_env[provider_key] = llm_api_key

    for k, v in extra_env.items():
        if k and v is not None:
            profile_env[k] = str(v)

    _write_env(profile_path / ".env", profile_env)
    _ensure_terminal_modal(profile_path / "config.yaml")

    bot_link = None
    if re.match(r"^\d+:[A-Za-z0-9_-]+$", telegram_bot_token):
        # Token does not include username. Return generic setup tip link.
        bot_link = "https://t.me/BotFather"

    profiles_volume.commit()
    return {
        "ok": True,
        "profile": profile_name,
        "profile_path": str(profile_path),
        "telegram_bot_link": bot_link,
    }


@app.function(
    image=image,
    volumes={str(DATA_ROOT): profiles_volume},
    timeout=60 * 60 * 24,
    keep_warm=1,
)
def run_profile_gateway(profile_name: str) -> dict[str, Any]:
    """Long-running gateway worker for one profile with persistent log capture."""
    env = _hermes_env()
    log_file = _gateway_log_file(profile_name)
    log_file.parent.mkdir(parents=True, exist_ok=True)

    cmd = ["hermes", "-p", profile_name, "gateway", "start"]
    start_ts = datetime.now(timezone.utc).isoformat()

    with log_file.open("a", encoding="utf-8") as fp:
        fp.write(f"[{start_ts}] starting gateway for profile={profile_name}\n")
        fp.flush()

        proc = subprocess.Popen(
            cmd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )

        try:
            if proc.stdout is not None:
                for line in proc.stdout:
                    ts = datetime.now(timezone.utc).isoformat()
                    fp.write(f"[{ts}] {line.rstrip()}\n")
                    fp.flush()
            code = proc.wait(timeout=60 * 60 * 24)
        except subprocess.TimeoutExpired:
            proc.kill()
            code = 124
            fp.write(f"[{datetime.now(timezone.utc).isoformat()}] gateway timeout reached\n")
        except Exception as exc:
            proc.kill()
            code = 1
            fp.write(f"[{datetime.now(timezone.utc).isoformat()}] gateway runtime error: {exc}\n")

        fp.write(f"[{datetime.now(timezone.utc).isoformat()}] gateway stopped code={code}\n")

    profiles_volume.commit()
    return {"ok": code == 0, "profile": profile_name, "exit_code": code, "log_path": str(log_file)}


@app.function(
    image=image,
    volumes={str(DATA_ROOT): profiles_volume},
    timeout=60,
)
def list_profiles() -> dict[str, Any]:
    profiles = []
    if PROFILES_ROOT.exists():
        for p in sorted(PROFILES_ROOT.iterdir()):
            if p.is_dir():
                profiles.append({"name": p.name, "path": str(p)})
    return {"ok": True, "profiles": profiles}


@app.function(
    image=image,
    volumes={str(DATA_ROOT): profiles_volume},
    timeout=60,
)
def get_profile_status(profile_name: str) -> dict[str, Any]:
    profile_path = _profile_dir(profile_name)
    if not profile_path.exists():
        return {"ok": False, "error": "profile not found"}

    env_vars = _load_env(profile_path / ".env")
    config = {}
    cfg_path = profile_path / "config.yaml"
    if cfg_path.exists():
        config = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}

    return {
        "ok": True,
        "profile": profile_name,
        "has_telegram": bool(env_vars.get("TELEGRAM_BOT_TOKEN")),
        "model": env_vars.get("LLM_MODEL", ""),
        "terminal_backend": (config.get("terminal") or {}).get("backend", "unknown"),
    }


@app.function(
    image=image,
    volumes={str(DATA_ROOT): profiles_volume},
    timeout=60,
)
def get_profile_logs(profile_name: str, limit: int = 50) -> dict[str, Any]:
    profile_path = _profile_dir(profile_name)
    if not profile_path.exists():
        return {"ok": False, "error": "profile not found"}

    safe_limit = max(1, min(int(limit or 50), 200))
    gateway_file = _gateway_log_file(profile_name)
    gateway_lines = _tail_lines(gateway_file, safe_limit)

    env = _hermes_env()
    hermes_code, hermes_output = _run(
        ["hermes", "-p", profile_name, "logs", "--limit", str(safe_limit)],
        env=env,
        timeout=45,
    )
    hermes_lines = hermes_output.splitlines()[-safe_limit:] if hermes_output else []

    return {
        "ok": True,
        "profile": profile_name,
        "limit": safe_limit,
        "gateway_log_path": str(gateway_file),
        "gateway_lines": gateway_lines,
        "hermes_logs_ok": hermes_code == 0,
        "hermes_lines": hermes_lines,
    }


@app.function(
    image=image,
    volumes={str(DATA_ROOT): profiles_volume},
    timeout=60,
)
def delete_profile(profile_name: str, hard_delete: bool = False) -> dict[str, Any]:
    profile_path = _profile_dir(profile_name)
    log_dir = _profile_log_dir(profile_name)

    if not profile_path.exists() and not log_dir.exists():
        return {"ok": True, "deleted": False, "reason": "not_found"}

    if not hard_delete:
        archived = _profile_dir("_archived")
        archived.mkdir(parents=True, exist_ok=True)
        if profile_path.exists():
            target = archived / profile_name
            if target.exists():
                shutil.rmtree(target)
            shutil.move(str(profile_path), str(target))

        archived_logs = LOGS_ROOT / "_archived"
        archived_logs.mkdir(parents=True, exist_ok=True)
        if log_dir.exists():
            log_target = archived_logs / profile_name
            if log_target.exists():
                shutil.rmtree(log_target)
            shutil.move(str(log_dir), str(log_target))
    else:
        if profile_path.exists():
            shutil.rmtree(profile_path)
        if log_dir.exists():
            shutil.rmtree(log_dir)

    profiles_volume.commit()
    return {"ok": True, "deleted": True}


@app.function(
    image=image,
    volumes={str(DATA_ROOT): profiles_volume},
)
@modal.asgi_app()
def profile_control_asgi():
    """Optional lightweight control plane inside Modal."""
    from fastapi import FastAPI

    api = FastAPI(title="EasyHermes Modal Control", version="1.0")

    @api.get("/health")
    def health():
        return {"ok": True}

    @api.get("/profiles")
    def profiles_endpoint():
        if not PROFILES_ROOT.exists():
            return {"profiles": []}
        return {"profiles": [p.name for p in PROFILES_ROOT.iterdir() if p.is_dir()]}

    return api
