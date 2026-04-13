# EasyHermes SaaS (Hermes Profiles + Modal + Stripe)

This repo extends the Hermes Railway template into a multi-tenant SaaS control plane.

## What was added

- `modal_hermes.py`: Modal runtime for Hermes profile lifecycle.
- `app/main.py`: FastAPI API entrypoint.
- `app/routers/*`: users / profiles / billing endpoints.
- `app/services/*`: Modal orchestration and profile provisioning logic.
- `scripts/create_template_profile.sh`: template profile bootstrap.

## 1) Modal setup

### Create volume

```bash
modal volume create easyhermes-profiles
```

### Create secret (optional for shared env)

```bash
modal secret create easyhermes-secrets \
  OPENROUTER_API_KEY=dummy \
  TELEGRAM_BOT_TOKEN=dummy
```

### Deploy modal app

```bash
modal deploy modal_hermes.py
```

## 2) FastAPI local run

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\\Scripts\\activate
pip install -r requirements.txt
cp .env.example .env       # Windows: copy .env.example .env
uvicorn app.main:app --host 0.0.0.0 --port 8080 --reload
```

Health check: `GET /health`

## 3) Stripe flow

1. User submits onboarding config (`POST /api/v1/profiles/onboarding-config`).
2. Frontend creates checkout session (`POST /api/v1/billing/checkout-session`).
3. Stripe sends `checkout.session.completed` webhook.
4. Backend calls Modal to:
   - clone profile from `template-pro`
   - inject user telegram + llm keys into profile `.env`
   - enforce `terminal.backend: modal`
   - start `hermes -p <profile> gateway start`

## 4) Railway / Render deployment

- Deploy this API service (Docker or buildpack).
- Configure env vars from `.env.example`.
- Ensure Modal token is configured in runtime (`modal token new` locally, or mount Modal auth in deploy image/secret).
- Point Stripe webhook to: `https://<your-api-domain>/api/v1/billing/webhook`

## 5) Recommended `config.yaml` terminal snippet

```yaml
terminal:
  backend: modal
  modal:
    cpu: 2
    memory: 4096
    disk: 4096
    persistent: true
```

## 6) Security notes

- Never share profile directories between users.
- Each user gets one profile under `/root/hermes_data/profiles/<user_id>`.
- Store raw API keys only in per-profile `.env`; prefer secrets manager/KMS at scale.
- Run containers as non-root where possible, and apply seccomp/cap-drop policies.
- Use webhook signature verification (`STRIPE_WEBHOOK_SECRET`).

## 7) Scale notes

- Profile creation is idempotent (`create_or_update_profile`).
- Keep profile metadata in DB, but profile runtime state lives in Modal volume + worker calls.
- Future channels (Discord/Slack) can be added via `extra_env` without changing storage model.
