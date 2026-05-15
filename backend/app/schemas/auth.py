from pydantic import BaseModel, EmailStr, Field


class SignupRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=6, max_length=128)
    display_name: str | None = Field(default=None, max_length=120)
    captcha_id: str | None = None
    captcha_answer: str | None = None


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    captcha_id: str | None = None
    captcha_answer: str | None = None


class CaptchaIssueResponse(BaseModel):
    captcha_id: str
    image: str
    expires_in: int


class CaptchaRequiredResponse(BaseModel):
    required: bool


class UserRead(BaseModel):
    id: str
    email: str | None
    display_name: str | None
    avatar_url: str | None
    status: str
    plan: str
    role: str = "user"
    beta_agreement_version: str | None = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserRead
