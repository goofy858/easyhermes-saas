from __future__ import annotations

from fastapi import APIRouter

from app.schemas import UserUpsert
from app.services.profile_service import upsert_user

router = APIRouter(prefix="/api/v1/users", tags=["users"])


@router.post("/upsert")
def user_upsert(payload: UserUpsert) -> dict:
    upsert_user(payload.user_id, payload.email)
    return {"ok": True, "user_id": payload.user_id}
