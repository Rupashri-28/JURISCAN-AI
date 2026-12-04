"""Self-service registration, login and session endpoints.

Passwords are hashed with PBKDF2 (stdlib) and sessions are signed HMAC tokens
(see :mod:`app.core.security`). The role assigned to an account is taken solely
from the validated registration payload on the public allow-list; ``admin`` can
never be self-selected. Authorization checks elsewhere trust the token, never
any client-supplied role hint.

Brute-force protection: both endpoints are rate limited per client IP (see
:mod:`app.core.ratelimit`), and a login for an unknown account still runs a
full PBKDF2 cycle so response timing cannot be used to enumerate registered
addresses.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import AuthenticatedUser, DbSession
from app.config import settings
from app.core.exceptions import (
    AppError,
    ConflictError,
    ForbiddenError,
    TooManyRequestsError,
    UnauthorizedError,
    ValidationFailed,
)
from app.core.ratelimit import SlidingWindowRateLimiter
from app.core.security import create_access_token, hash_password, verify_password
from app.models import Company, LawyerProfile, User
from app.schemas.auth import (
    AdminLoginRequest,
    AuthUser,
    LoginRequest,
    MessageResponse,
    PasswordChangeRequest,
    PasswordResetConfirm,
    PasswordResetRequest,
    RegisterRequest,
    TokenResponse,
)
from app.services.account_access import initial_account_status
from app.services.admin import ADMIN_USERNAME, record_admin_action
from app.services.email import can_send_email
from app.services.password_reset import (
    InvalidResetCode,
    confirm_password_reset,
    request_password_reset,
)
from app.services.users import normalize_email, revoke_user_sessions, unique_username

router = APIRouter(prefix="/auth", tags=["auth"])

# A syntactically valid PBKDF2 hash of a random, unguessable, unrecorded
# secret. It is verified (and always fails) for logins against unknown
# accounts so that the response time cannot reveal whether an email is
# registered. It is never accepted as a credential and matches no password.
_DUMMY_HASH = (
    "pbkdf2_sha256$240000$UCP8bIBnunOvBSFYVpl3uQ$"
    "w_VdzuQK3uK57NFI0tS-KyyqZPCK9JLC7P2-sRaNdU0"
)


def _auth_limits() -> tuple[int, float]:
    return (
        settings.auth_rate_limit_max_requests,
        settings.auth_rate_limit_window_seconds,
    )


_auth_rate_limiter = SlidingWindowRateLimiter(_auth_limits)


def auth_rate_limit(request: Request) -> None:
    """Dependency: reject clients that hammer the auth endpoints.

    Keyed by the connecting client IP (never ``X-Forwarded-For``). Behind a
    reverse proxy all proxied clients share one bucket unless the proxy is
    configured to pass the real client address at the connection level.
    """

    client = request.client
    key = client.host if client else "unknown"
    decision = _auth_rate_limiter.check(key)
    if not decision.allowed:
        raise TooManyRequestsError(
            "Too many attempts. Please wait before trying again.",
            code="rate_limited",
            headers={"Retry-After": str(decision.retry_after_seconds)},
        )


def _token_response(user: User) -> dict:
    ttl = settings.access_token_ttl_seconds
    token = create_access_token(
        user.id,
        secret=settings.secret_key,
        ttl_seconds=ttl,
        token_version=user.token_version,
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": ttl,
        "user": user,
    }


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(auth_rate_limit)],
)
def register(db: DbSession, payload: RegisterRequest) -> dict:
    email = normalize_email(payload.email)
    existing = db.scalar(select(User.id).where(func.lower(User.email) == email))
    if existing is not None:
        raise ConflictError(
            "An account with this email already exists.", code="email_taken"
        )

    organization_name = (
        payload.organization_name.strip()
        if payload.organization_name and payload.organization_name.strip()
        else None
    )
    user = User(
        email=email,
        username=unique_username(db, email),
        full_name=payload.full_name.strip(),
        hashed_password=hash_password(payload.password),
        organization_name=organization_name,
        role=payload.role,
        is_active=True,
        # Lawyer and company sign-ups wait for a platform admin's approval.
        account_status=initial_account_status(payload.role),
    )
    if payload.role == "company":
        company = Company(name=organization_name or payload.full_name.strip())
        db.add(company)
        db.flush()
        user.company_id = company.id
        user.company_role = "COMPANY_ADMIN"
    db.add(user)
    db.flush()

    if payload.role == "lawyer":
        profile = LawyerProfile(
            user_id=user.id,
            bar_registration_number=payload.bar_registration_number.strip()
            if payload.bar_registration_number
            else None,
            jurisdiction=payload.jurisdiction.strip() if payload.jurisdiction else None,
            years_experience=payload.years_experience,
            practice_areas=[area.strip() for area in (payload.practice_areas or []) if area.strip()],
            languages=[lang.strip() for lang in (payload.languages or []) if lang.strip()],
            location=payload.location.strip() if payload.location else None,
            bio=payload.bio.strip() if payload.bio else None,
        )
        db.add(profile)

    # Create the account and its lawyer profile in one transaction so a failure
    # cannot leave a half-registered user behind.
    try:
        db.commit()
    except IntegrityError:
        # Two registrations raced between the duplicate check above and the
        # INSERT (duplicate email, or two emails deriving the same username).
        # Surface a retryable conflict instead of an internal error.
        db.rollback()
        raise ConflictError(
            "Registration could not be completed because of a concurrent sign-up. "
            "Please try again.",
            code="registration_conflict",
        )
    db.refresh(user)
    return _token_response(user)


@router.post(
    "/login",
    response_model=TokenResponse,
    dependencies=[Depends(auth_rate_limit)],
)
def login(db: DbSession, payload: LoginRequest) -> dict:
    email = normalize_email(payload.email)
    user = db.scalar(select(User).where(func.lower(User.email) == email))
    if user is None:
        # Burn a full PBKDF2 cycle so an unknown email costs the same as a
        # wrong password for a known one; timing cannot enumerate accounts.
        verify_password(payload.password, _DUMMY_HASH)
    # A single generic message avoids revealing whether an email is registered.
    if user is None or not verify_password(payload.password, user.hashed_password):
        raise UnauthorizedError(
            "Invalid email or password.", code="invalid_credentials"
        )
    if not user.is_active:
        raise ForbiddenError("This account is disabled.", code="account_disabled")
    if user.role == "admin":
        # The platform admin has its own sign-in (username ADMIN).
        raise ForbiddenError(
            "Administrators sign in on the admin sign-in page.",
            code="admin_login_required",
        )
    return _token_response(user)


@router.post(
    "/admin/login",
    response_model=TokenResponse,
    dependencies=[Depends(auth_rate_limit)],
)
def admin_login(db: DbSession, payload: AdminLoginRequest) -> dict:
    """Dedicated sign-in for the platform admin account (username ``ADMIN``)."""

    user = None
    if payload.username.strip().upper() == ADMIN_USERNAME:
        user = db.scalar(
            select(User).where(User.username == ADMIN_USERNAME, User.role == "admin")
        )
    if user is None:
        verify_password(payload.password, _DUMMY_HASH)
    if user is None or not verify_password(payload.password, user.hashed_password):
        raise UnauthorizedError(
            "Invalid username or password.", code="invalid_credentials"
        )
    if not user.is_active:
        raise ForbiddenError("This account is disabled.", code="account_disabled")
    record_admin_action(db, user, "admin.login", target=user)
    db.commit()
    db.refresh(user)
    return _token_response(user)


@router.post(
    "/password-reset/request",
    response_model=MessageResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(auth_rate_limit)],
)
def password_reset_request(db: DbSession, payload: PasswordResetRequest) -> dict:
    """Email a one-time reset code. The response never reveals whether the
    address is registered."""

    if not can_send_email():
        raise AppError(
            "Password reset by email is not available right now.",
            code="email_unavailable",
            status_code=503,
        )
    request_password_reset(db, payload.email)
    return {
        "message": "If an account exists for that email, a reset code has been sent."
    }


@router.post(
    "/password-reset/confirm",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(auth_rate_limit)],
)
def password_reset_confirm(db: DbSession, payload: PasswordResetConfirm) -> Response:
    """Set a new password with a reset code and sign out every session."""

    try:
        confirm_password_reset(
            db, payload.email, payload.code.strip(), payload.new_password
        )
    except InvalidResetCode:
        raise ValidationFailed(
            "The reset code is invalid or has expired. Request a new code.",
            code="invalid_reset_code",
        ) from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(db: DbSession, user: AuthenticatedUser) -> Response:
    """Revoke every session for the authenticated account server-side.

    Incrementing ``token_version`` invalidates the token used for this request
    and all other sessions (including other browsers/tabs) immediately. A
    client-side localStorage clear is never treated as logout by itself.
    """

    revoke_user_sessions(db, user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/change-password",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(auth_rate_limit)],
)
def change_password(
    db: DbSession, user: AuthenticatedUser, payload: PasswordChangeRequest
) -> Response:
    """Change the account password and revoke all previously issued sessions."""

    if not verify_password(payload.current_password, user.hashed_password):
        raise UnauthorizedError(
            "Current password is incorrect.", code="invalid_current_password"
        )
    if payload.new_password == payload.current_password:
        raise ValidationFailed(
            "Choose a new password that differs from the current one.",
            code="password_unchanged",
        )
    user.hashed_password = hash_password(payload.new_password)
    user.must_change_password = False
    if user.role == "admin":
        record_admin_action(db, user, "admin.password_changed", target=user)
    # Revoking after the password update commits both changes atomically.
    revoke_user_sessions(db, user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=AuthUser)
def read_current_user(user: AuthenticatedUser) -> User:
    return user


__all__ = ["router"]
