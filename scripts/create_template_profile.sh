#!/usr/bin/env bash
set -euo pipefail

# Creates template-pro profile once and configures terminal backend = modal.
# Run inside an environment where Hermes CLI is installed.

export HERMES_HOME="${HERMES_HOME:-/root/hermes_data}"
PROFILE="template-pro"
PROFILE_DIR="$HERMES_HOME/profiles/$PROFILE"

if ! hermes profile list | grep -q "$PROFILE"; then
  hermes profile create "$PROFILE"
fi

python - <<'PY'
import os
from pathlib import Path
import yaml

home = Path(os.environ.get("HERMES_HOME", "/root/hermes_data"))
profile = home / "profiles" / "template-pro"
cfg = profile / "config.yaml"

data = {}
if cfg.exists():
    data = yaml.safe_load(cfg.read_text()) or {}

term = data.setdefault("terminal", {})
term["backend"] = "modal"
term["modal"] = {
    "cpu": 2,
    "memory": 4096,
    "disk": 4096,
    "persistent": True,
}

cfg.parent.mkdir(parents=True, exist_ok=True)
cfg.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")

env_file = profile / ".env"
existing = {}
if env_file.exists():
    for line in env_file.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.strip().startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        existing[k.strip()] = v.strip()

existing.setdefault("GATEWAY_ALLOW_ALL_USERS", "false")
existing.setdefault("TELEGRAM_ALLOWED_USERS", "")

env_file.write_text("\n".join(f"{k}={v}" for k, v in sorted(existing.items())) + "\n", encoding="utf-8")
print("template-pro prepared at", profile)
PY

echo "Done: template-pro is ready"
