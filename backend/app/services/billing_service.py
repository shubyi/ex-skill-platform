from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import BillingAccount, BillingLedger, User
from app.services.runtime_settings import effective_settings


class InsufficientCreditsError(HTTPException):
    def __init__(self, action: str, needed: int, balance: int):
        super().__init__(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail={
                "error": "insufficient_credits",
                "action": action,
                "needed": needed,
                "balance": balance,
            },
        )


class BillingService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def ensure_account(self, user: User) -> BillingAccount:
        result = await self.db.execute(
            select(BillingAccount).where(BillingAccount.user_id == user.id)
        )
        account = result.scalar_one_or_none()
        if account:
            return account

        settings = await effective_settings(self.db)
        initial = settings.default_signup_credits
        account = BillingAccount(
            user_id=user.id,
            plan=user.plan or "free",
            credits_remaining=initial,
            credits_total=initial,
        )
        self.db.add(account)
        await self.db.flush()
        if initial > 0:
            self.db.add(
                BillingLedger(
                    user_id=user.id,
                    action="signup_grant",
                    credits_delta=initial,
                    balance_after=initial,
                    reason="signup default credits",
                )
            )
            await self.db.flush()
        return account

    async def get_account(self, user_id) -> BillingAccount | None:
        result = await self.db.execute(
            select(BillingAccount).where(BillingAccount.user_id == user_id)
        )
        return result.scalar_one_or_none()

    async def consume(
        self,
        user_id,
        action: str,
        credits: int,
        character_id=None,
        reason: str | None = None,
    ) -> BillingAccount:
        if credits <= 0:
            raise ValueError("credits must be positive")
        account = await self.get_account(user_id)
        if not account:
            raise InsufficientCreditsError(action, credits, 0)
        if account.credits_remaining < credits:
            raise InsufficientCreditsError(action, credits, account.credits_remaining)
        account.credits_remaining -= credits
        await self.db.flush()
        self.db.add(
            BillingLedger(
                user_id=user_id,
                character_id=character_id,
                action=action,
                credits_delta=-credits,
                balance_after=account.credits_remaining,
                reason=reason,
            )
        )
        await self.db.flush()
        return account

    async def topup(
        self,
        user_id,
        credits: int,
        reason: str | None = "manual topup",
    ) -> BillingAccount:
        if credits <= 0:
            raise ValueError("credits must be positive")
        account = await self.get_account(user_id)
        if not account:
            raise HTTPException(404, "billing account not found")
        account.credits_remaining += credits
        account.credits_total += credits
        await self.db.flush()
        self.db.add(
            BillingLedger(
                user_id=user_id,
                action="topup",
                credits_delta=credits,
                balance_after=account.credits_remaining,
                reason=reason,
            )
        )
        await self.db.flush()
        return account

    async def list_ledger(self, user_id, limit: int = 100) -> list[BillingLedger]:
        result = await self.db.execute(
            select(BillingLedger)
            .where(BillingLedger.user_id == user_id)
            .order_by(BillingLedger.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())
