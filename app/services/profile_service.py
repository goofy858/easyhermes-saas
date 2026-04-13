from __future__ import annotations

import json
from typing import Any

from fastapi import HTTPException

from app.config import Settings
from app.db import get_conn
from app.security import EncryptionError, decrypt_text, encrypt_text
from app.services.modal_service import ModalHermesClient


def upsert_user(user_id: str, email: str | None = None) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO users(id, email)
            VALUES(?, ?)
            ON CONFLICT(id) DO UPDATE SET email=COALESCE(excluded.email, users.email)
            """,
            (user_id, email),
        )
        conn.commit()


def save_onboarding_config(
    user_id: str,
    plan: str,
    telegram_bot_token: str,
    llm_provider: str,
    llm_model: str,
    llm_api_key: str,
    extra_env: dict[str, str] | None,
) -> int:
    upsert_user(user_id)

    try:
        encrypted_telegram = encrypt_text(telegram_bot_token)
        encrypted_model = encrypt_text(llm_model)
        encrypted_llm_key = encrypt_text(llm_api_key)
    except EncryptionError as exc:
        raise HTTPException(status_code=500, detail=str(exc))

    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO onboarding_configs(
              user_id, plan, telegram_bot_token, llm_provider, llm_model, llm_api_key, extra_env_json, consumed
            ) VALUES(?, ?, ?, ?, ?, ?, ?, 0)
            """,
            (
                user_id,
                plan,
                encrypted_telegram,
                llm_provider,
                encrypted_model,
                encrypted_llm_key,
                json.dumps(extra_env or {}),
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


def get_onboarding_config(config_id: int, require_unconsumed: bool = True) -> dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM onboarding_configs WHERE id=?", (config_id,)).fetchone()

    if not row:
        raise HTTPException(status_code=404, detail="onboarding config not found")
    consumed = int(row["consumed"]) == 1
    if require_unconsumed and consumed:
        raise HTTPException(status_code=409, detail="onboarding config already consumed")

    return {
        "id": int(row["id"]),
        "user_id": row["user_id"],
        "plan": row["plan"],
        "consumed": consumed,
        "telegram_bot_token": decrypt_text(row["telegram_bot_token"]),
        "llm_provider": row["llm_provider"],
        "llm_model": decrypt_text(row["llm_model"]),
        "llm_api_key": decrypt_text(row["llm_api_key"]),
        "extra_env": json.loads(row["extra_env_json"] or "{}"),
    }


def mark_onboarding_consumed(config_id: int) -> bool:
    """
    Mark onboarding config as consumed and immediately clear encrypted llm_api_key
    to minimize post-provisioning key exposure in DB.
    """
    with get_conn() as conn:
        cur = conn.execute(
            """
            UPDATE onboarding_configs
            SET consumed=1, llm_api_key=''
            WHERE id=? AND consumed=0
            """,
            (config_id,),
        )
        conn.commit()
        return (cur.rowcount or 0) > 0


def _persist_profile_record(
    user_id: str,
    profile_name: str,
    plan: str,
    telegram_bot_link: str | None,
    modal_job_ref: str,
    create_result: dict[str, Any],
) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO profiles(user_id, profile_name, plan, status, telegram_bot_link, modal_job_ref, metadata_json)
            VALUES(?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(profile_name) DO UPDATE SET
              status=excluded.status,
              telegram_bot_link=excluded.telegram_bot_link,
              modal_job_ref=excluded.modal_job_ref,
              metadata_json=excluded.metadata_json,
              updated_at=CURRENT_TIMESTAMP
            """,
            (
                user_id,
                profile_name,
                plan,
                "running",
                telegram_bot_link,
                modal_job_ref,
                json.dumps({"modal": create_result}),
            ),
        )
        conn.commit()


def create_profile_from_inline_config(
    settings: Settings,
    user_id: str,
    plan: str,
    telegram_bot_token: str,
    llm_provider: str,
    llm_model: str,
    llm_api_key: str,
    extra_env: dict[str, str] | None = None,
) -> dict[str, Any]:
    if not telegram_bot_token:
        raise HTTPException(status_code=400, detail="telegram_bot_token is required")
    if not llm_api_key:
        raise HTTPException(status_code=400, detail="llm_api_key is required")

    modal_client = ModalHermesClient(settings)

    create_result = modal_client.create_or_update_profile(
        user_id=user_id,
        telegram_bot_token=telegram_bot_token,
        llm_provider=llm_provider,
        llm_model=llm_model,
        llm_api_key=llm_api_key,
        extra_env=extra_env or {},
    )

    if not create_result.get("ok"):
        raise HTTPException(status_code=500, detail=f"modal create profile failed: {create_result}")

    profile_name = create_result["profile"]
    modal_job_ref = modal_client.start_gateway(profile_name)

    _persist_profile_record(
        user_id=user_id,
        profile_name=profile_name,
        plan=plan,
        telegram_bot_link=create_result.get("telegram_bot_link"),
        modal_job_ref=modal_job_ref,
        create_result=create_result,
    )

    return {
        "user_id": user_id,
        "profile_name": profile_name,
        "plan": plan,
        "status": "running",
        "telegram_bot_link": create_result.get("telegram_bot_link"),
        "modal_job_ref": modal_job_ref,
    }


def create_profile_via_modal(settings: Settings, user_id: str, onboarding_config_id: int) -> dict[str, Any]:
    cfg = get_onboarding_config(onboarding_config_id, require_unconsumed=False)
    if cfg["user_id"] != user_id:
        raise HTTPException(status_code=400, detail="onboarding config does not belong to user")

    # Stripe may retry completed webhook events. If consumed, treat as idempotent.
    if cfg["consumed"]:
        existing = list_profiles_for_user(user_id)
        if existing:
            p = existing[0]
            return {
                "user_id": p["user_id"],
                "profile_name": p["profile_name"],
                "plan": p["plan"],
                "status": p["status"],
                "telegram_bot_link": p["telegram_bot_link"],
                "modal_job_ref": p["modal_job_ref"],
                "reused_existing": True,
            }
        raise HTTPException(status_code=409, detail="onboarding config already consumed")

    result = create_profile_from_inline_config(
        settings=settings,
        user_id=user_id,
        plan=cfg["plan"],
        telegram_bot_token=cfg["telegram_bot_token"],
        llm_provider=cfg["llm_provider"],
        llm_model=cfg["llm_model"],
        llm_api_key=cfg["llm_api_key"],
        extra_env=cfg["extra_env"],
    )

    mark_onboarding_consumed(onboarding_config_id)
    return result


def list_profiles_for_user(user_id: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT user_id, profile_name, plan, status, telegram_bot_link, modal_job_ref, updated_at FROM profiles"
    args: tuple[Any, ...] = ()
    if user_id:
        sql += " WHERE user_id=?"
        args = (user_id,)

    with get_conn() as conn:
        rows = conn.execute(sql, args).fetchall()

    return [
        {
            "user_id": row["user_id"],
            "profile_name": row["profile_name"],
            "plan": row["plan"],
            "status": row["status"],
            "telegram_bot_link": row["telegram_bot_link"],
            "modal_job_ref": row["modal_job_ref"],
            "last_active_at": row["updated_at"],
        }
        for row in rows
    ]


def delete_profile(settings: Settings, profile_name: str) -> dict[str, Any]:
    modal_client = ModalHermesClient(settings)
    delete_result = modal_client.delete_profile(profile_name, settings.allow_profile_hard_delete)

    with get_conn() as conn:
        conn.execute(
            "UPDATE profiles SET status='deleted', updated_at=CURRENT_TIMESTAMP WHERE profile_name=?",
            (profile_name,),
        )
        conn.commit()

    return {"ok": True, "modal": delete_result}


def delete_profiles_for_user(settings: Settings, user_id: str) -> dict[str, Any]:
    profiles = list_profiles_for_user(user_id)
    results = []
    for p in profiles:
        results.append({"profile_name": p["profile_name"], "result": delete_profile(settings, p["profile_name"])})
    return {"ok": True, "count": len(results), "results": results}


def get_profile_status(settings: Settings, profile_name: str) -> dict[str, Any]:
    modal_client = ModalHermesClient(settings)
    modal_status = modal_client.get_profile_status(profile_name)

    with get_conn() as conn:
        row = conn.execute(
            "SELECT user_id, profile_name, plan, status, telegram_bot_link, modal_job_ref, updated_at FROM profiles WHERE profile_name=?",
            (profile_name,),
        ).fetchone()

    if not row:
        raise HTTPException(status_code=404, detail="profile not found")

    return {
        "user_id": row["user_id"],
        "profile_name": row["profile_name"],
        "plan": row["plan"],
        "status": row["status"],
        "telegram_bot_link": row["telegram_bot_link"],
        "modal_job_ref": row["modal_job_ref"],
        "last_active_at": row["updated_at"],
        "modal_status": modal_status,
    }


def get_profile_logs(settings: Settings, user_id: str, limit: int = 50) -> dict[str, Any]:
    profiles = list_profiles_for_user(user_id)
    if not profiles:
        return {"ok": True, "user_id": user_id, "profiles": [], "logs": []}

    modal_client = ModalHermesClient(settings)
    logs: list[dict[str, Any]] = []
    for profile in profiles:
        profile_name = profile["profile_name"]
        try:
            detail = modal_client.get_profile_logs(profile_name=profile_name, limit=limit)
            logs.append({"profile_name": profile_name, "result": detail})
        except Exception as exc:
            logs.append(
                {
                    "profile_name": profile_name,
                    "result": {"ok": False, "error": f"log retrieval failed: {exc}"},
                }
            )

    return {"ok": True, "user_id": user_id, "profiles": profiles, "logs": logs}


def upsert_subscription(
    user_id: str,
    plan: str,
    status: str,
    stripe_customer_id: str | None,
    stripe_subscription_id: str | None,
) -> None:
    with get_conn() as conn:
        existing = None
        if stripe_subscription_id:
            existing = conn.execute(
                "SELECT id FROM subscriptions WHERE stripe_subscription_id=? ORDER BY id DESC LIMIT 1",
                (stripe_subscription_id,),
            ).fetchone()

        if existing:
            conn.execute(
                """
                UPDATE subscriptions
                SET user_id=?, stripe_customer_id=?, plan=?, status=?, updated_at=CURRENT_TIMESTAMP
                WHERE id=?
                """,
                (user_id, stripe_customer_id, plan, status, existing["id"]),
            )
        else:
            conn.execute(
                """
                INSERT INTO subscriptions(user_id, stripe_customer_id, stripe_subscription_id, plan, status)
                VALUES(?, ?, ?, ?, ?)
                """,
                (user_id, stripe_customer_id, stripe_subscription_id, plan, status),
            )
        conn.commit()


def find_user_by_stripe_subscription(stripe_subscription_id: str) -> str | None:
    if not stripe_subscription_id:
        return None
    with get_conn() as conn:
        row = conn.execute(
            "SELECT user_id FROM subscriptions WHERE stripe_subscription_id=? ORDER BY id DESC LIMIT 1",
            (stripe_subscription_id,),
        ).fetchone()
    return row["user_id"] if row else None


def get_latest_subscription_for_user(user_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT user_id, stripe_customer_id, stripe_subscription_id, plan, status, updated_at
            FROM subscriptions WHERE user_id=? ORDER BY id DESC LIMIT 1
            """,
            (user_id,),
        ).fetchone()
    if not row:
        return None
    return {
        "user_id": row["user_id"],
        "stripe_customer_id": row["stripe_customer_id"],
        "stripe_subscription_id": row["stripe_subscription_id"],
        "plan": row["plan"],
        "status": row["status"],
        "updated_at": row["updated_at"],
    }
