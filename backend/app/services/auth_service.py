from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import create_access_token, hash_password, verify_password
from app.models import User
from app.schemas.auth import LoginRequest, SignupRequest, TokenResponse, UserRead
from app.services.captcha_service import CaptchaService


def _serialize_user(user: User) -> UserRead:
    return UserRead(
        id=str(user.id),
        email=user.email,
        display_name=user.display_name,
        avatar_url=user.avatar_url,
        status=user.status,
        plan=user.plan,
        role=getattr(user, "role", "user"),
        beta_agreement_version=getattr(user, "beta_agreement_version", None),
    )


def _token_response(user: User) -> TokenResponse:
    settings = get_settings()
    token = create_access_token(
        str(user.id),
        extra={"plan": user.plan, "role": getattr(user, "role", "user")},
    )
    return TokenResponse(
        access_token=token,
        expires_in=settings.jwt_expire_minutes * 60,
        user=_serialize_user(user),
    )


def _captcha_failure(detail: str = "captcha required") -> HTTPException:
    # 428 Precondition Required — frontend distinguishes this to show captcha
    return HTTPException(
        status_code=status.HTTP_428_PRECONDITION_REQUIRED,
        detail=detail,
    )


class AuthService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.captcha = CaptchaService()

    async def _enforce_captcha(
        self,
        ip: str,
        email: str,
        captcha_id: str | None,
        captcha_answer: str | None,
    ) -> None:
        ip_key = f"ip:{ip}"
        email_key = f"email:{email.lower()}"
        required = await self.captcha.require_captcha(ip_key, email_key)
        if not required:
            return
        if not captcha_id or not captcha_answer:
            raise _captcha_failure("captcha required")
        ok = await self.captcha.verify(captcha_id, captcha_answer)
        if not ok:
            raise _captcha_failure("captcha incorrect or expired")

    async def signup(self, payload: SignupRequest, ip: str = "unknown") -> TokenResponse:
        await self._enforce_captcha(ip, payload.email, payload.captcha_id, payload.captcha_answer)

        existing = await self.db.execute(select(User).where(User.email == payload.email))
        if existing.scalar_one_or_none():
            await self.captcha.record_failure(f"ip:{ip}")
            await self.captcha.record_failure(f"email:{payload.email.lower()}")
            raise HTTPException(status.HTTP_409_CONFLICT, "email already registered")

        user = User(
            email=payload.email,
            password_hash=hash_password(payload.password),
            display_name=payload.display_name or payload.email.split("@")[0],
        )
        self.db.add(user)
        await self.db.flush()

        from app.services.billing_service import BillingService

        await BillingService(self.db).ensure_account(user)
        await self.db.commit()
        await self.db.refresh(user)

        await self.captcha.reset_failures(f"ip:{ip}")
        await self.captcha.reset_failures(f"email:{payload.email.lower()}")
        return _token_response(user)

    async def login(self, payload: LoginRequest, ip: str = "unknown") -> TokenResponse:
        await self._enforce_captcha(ip, payload.email, payload.captcha_id, payload.captcha_answer)

        result = await self.db.execute(select(User).where(User.email == payload.email))
        user = result.scalar_one_or_none()
        if not user or not verify_password(payload.password, user.password_hash or ""):
            await self.captcha.record_failure(f"ip:{ip}")
            await self.captcha.record_failure(f"email:{payload.email.lower()}")
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid email or password")
        if user.status != "active":
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"user status: {user.status}")

        await self.captcha.reset_failures(f"ip:{ip}")
        await self.captcha.reset_failures(f"email:{payload.email.lower()}")
        return _token_response(user)

    @staticmethod
    def serialize(user: User) -> UserRead:
        return _serialize_user(user)
