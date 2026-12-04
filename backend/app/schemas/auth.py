"""Authentication request/response schemas.

Only the three self-service roles can be registered through the public API.
``admin`` accounts are deliberately excluded here: administrator provisioning is
an operational concern, not a public sign-up path.
"""

from typing import Any, Literal

from pydantic import EmailStr, Field, field_validator, model_validator

from app.schemas.common import ORMModel, Timestamped

PUBLIC_ROLES = ("individual", "company", "lawyer")
PublicRole = Literal["individual", "company", "lawyer"]


class RegisterRequest(ORMModel):
    role: PublicRole
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=1, max_length=255)

    # Company accounts
    organization_name: str | None = Field(default=None, max_length=255)

    # Lawyer professional details
    bar_registration_number: str | None = Field(default=None, max_length=128)
    jurisdiction: str | None = Field(default=None, max_length=128)
    years_experience: int | None = Field(default=None, ge=0, le=80)
    practice_areas: list[str] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list)
    location: str | None = Field(default=None, max_length=128)
    bio: str | None = Field(default=None, max_length=4000)

    @field_validator("full_name", mode="before")
    @classmethod
    def clean_full_name(cls, v: Any) -> Any:
        if isinstance(v, str):
            v = v.strip()
            if not v:
                raise ValueError("Full name is required.")
        return v

    @field_validator("practice_areas", "languages", mode="before")
    @classmethod
    def parse_str_or_list(cls, v: Any) -> list[str]:
        if v is None:
            return []
        if isinstance(v, str):
            return [part.strip() for part in v.split(",") if part.strip()]
        if isinstance(v, (list, tuple, set)):
            return [str(part).strip() for part in v if str(part).strip()]
        return v

    @field_validator(
        "location",
        "bio",
        "jurisdiction",
        "organization_name",
        "bar_registration_number",
        mode="before",
    )
    @classmethod
    def empty_str_to_none(cls, v: Any) -> Any:
        if isinstance(v, str) and not v.strip():
            return None
        if isinstance(v, str):
            return v.strip()
        return v

    @field_validator("years_experience", mode="before")
    @classmethod
    def parse_years_experience(cls, v: Any) -> Any:
        if v is None or v == "":
            return None
        return v

    @model_validator(mode="after")
    def validate_role_fields(self) -> "RegisterRequest":
        if self.role == "company" and not (self.organization_name or "").strip():
            raise ValueError("Organization name is required for company accounts.")
        if self.role == "lawyer":
            if not (self.bar_registration_number or "").strip():
                raise ValueError("Bar registration number is required for lawyer accounts.")
        return self


class LoginRequest(ORMModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class PasswordChangeRequest(ORMModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class AdminLoginRequest(ORMModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class PasswordResetRequest(ORMModel):
    email: EmailStr


class PasswordResetConfirm(ORMModel):
    email: EmailStr
    code: str = Field(pattern=r"^\s*\d{6}\s*$")
    new_password: str = Field(min_length=8, max_length=128)


class MessageResponse(ORMModel):
    message: str


class AuthUser(ORMModel, Timestamped):
    id: int
    email: EmailStr
    username: str
    full_name: str | None
    role: str
    organization_name: str | None
    is_active: bool
    company_id: int | None = None
    company_role: str | None = None
    account_status: str = "APPROVED"
    account_review_note: str | None = None
    must_change_password: bool = False


class TokenResponse(ORMModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: AuthUser


__all__ = [
    "PUBLIC_ROLES",
    "AdminLoginRequest",
    "AuthUser",
    "LoginRequest",
    "MessageResponse",
    "PasswordChangeRequest",
    "PasswordResetConfirm",
    "PasswordResetRequest",
    "PublicRole",
    "RegisterRequest",
    "TokenResponse",
]
