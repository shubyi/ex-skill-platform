from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_user
from app.db.postgres import get_db
from app.models import User
from app.schemas.auth import (
    CaptchaIssueResponse,
    CaptchaRequiredResponse,
    LoginRequest,
    SignupRequest,
    TokenResponse,
    UserRead,
)
from app.services.auth_service import AuthService
from app.services.captcha_service import CaptchaService

router = APIRouter(prefix="/auth", tags=["auth"])


def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


@router.get("/captcha", response_model=CaptchaIssueResponse)
async def issue_captcha():
    return await CaptchaService().issue()


@router.get("/captcha/required", response_model=CaptchaRequiredResponse)
async def captcha_required(request: Request, email: str | None = None):
    ip = _client_ip(request)
    keys = [f"ip:{ip}"]
    if email:
        keys.append(f"email:{email.lower()}")
    required = await CaptchaService().require_captcha(*keys)
    return {"required": required}


@router.post("/signup")
async def signup(payload: SignupRequest):
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="public signup disabled — accounts are created by administrators",
    )


@router.post("/login", response_model=TokenResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    return await AuthService(db).login(payload, ip=_client_ip(request))


@router.post("/logout")
async def logout():
    # Stateless JWT — client just drops the token. Token revocation list TBD.
    return {"ok": True}


@router.get("/me", response_model=UserRead)
async def me(user: Annotated[User, Depends(get_current_user)]):
    return AuthService.serialize(user)


# Bumping this string forces all users to re-accept the agreement.
BETA_AGREEMENT_CURRENT_VERSION = "1.1"


@router.get("/agreement")
async def get_agreement():
    """Public — current beta agreement version. Frontend compares with
    user.beta_agreement_version to decide whether to show the modal."""
    return {"current_version": BETA_AGREEMENT_CURRENT_VERSION}


@router.post("/agreement/accept")
async def accept_agreement(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    from datetime import datetime, timezone

    user.beta_agreement_version = BETA_AGREEMENT_CURRENT_VERSION
    user.beta_agreement_accepted_at = datetime.now(timezone.utc)
    await db.commit()
    return {
        "ok": True,
        "version": BETA_AGREEMENT_CURRENT_VERSION,
        "accepted_at": user.beta_agreement_accepted_at.isoformat(),
    }
