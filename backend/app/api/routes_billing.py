from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_admin, get_current_user
from app.db.postgres import get_db
from app.models import User
from app.schemas.api import TopupRequest
from app.services.billing_service import BillingService

router = APIRouter(prefix="/me/billing", tags=["billing"])


@router.get("")
async def my_billing(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    account = await BillingService(db).ensure_account(user)
    await db.commit()
    return {
        "plan": account.plan,
        "credits_remaining": account.credits_remaining,
        "credits_total": account.credits_total,
        "last_topup_at": account.last_topup_at.isoformat() if account.last_topup_at else None,
    }


@router.get("/ledger")
async def my_ledger(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = 100,
):
    rows = await BillingService(db).list_ledger(user.id, limit=limit)
    return [
        {
            "id": str(r.id),
            "action": r.action,
            "credits_delta": r.credits_delta,
            "balance_after": r.balance_after,
            "reason": r.reason,
            "character_id": str(r.character_id) if r.character_id else None,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


@router.post("/topup")
async def topup(
    payload: TopupRequest,
    admin: Annotated[User, Depends(get_current_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    target_id = UUID(payload.user_id)
    target = await db.get(User, target_id)
    if not target:
        raise HTTPException(404, "user not found")
    service = BillingService(db)
    await service.ensure_account(target)
    account = await service.topup(target_id, payload.credits, reason=payload.reason or "admin topup")
    await db.commit()
    return {"credits_remaining": account.credits_remaining}
