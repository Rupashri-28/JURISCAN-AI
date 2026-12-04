"""Email OTP password reset, change password, and the removed video mode."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api import auth as auth_api
from app.config import settings
from app.core.database import SessionLocal
from app.core.security import hash_password
from app.models import PasswordResetCode, User
from app.services import password_reset

PASSWORD = "original-pass-123"
NEW_PASSWORD = "brand-new-pass-456"


@pytest.fixture
def outbox(monkeypatch):
    """Capture reset emails instead of sending them."""

    sent: list[dict] = []
    monkeypatch.setattr(auth_api, "can_send_email", lambda: True)
    monkeypatch.setattr(
        password_reset,
        "send_email",
        lambda to, subject, body: sent.append({"to": to, "subject": subject, "body": body}),
    )
    return sent


def _code(message: dict) -> str:
    return next(word.rstrip(".") for word in message["body"].split() if word.rstrip(".").isdigit())


def _register(client: TestClient, email: str) -> str:
    response = client.post(
        "/api/auth/register",
        json={"email": email, "password": PASSWORD, "full_name": "Reset User", "role": "individual"},
    )
    assert response.status_code == 201, response.text
    return response.json()["access_token"]


def _confirm(client, email, code, password=NEW_PASSWORD):
    return client.post(
        "/api/auth/password-reset/confirm",
        json={"email": email, "code": code, "new_password": password},
    )


def _login(client, email, password):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def test_reset_flow_end_to_end_revokes_sessions(client, outbox):
    token = _register(client, "reset-me@example.com")
    response = client.post("/api/auth/password-reset/request", json={"email": "Reset-Me@example.com"})
    assert response.status_code == 202
    assert len(outbox) == 1 and outbox[0]["to"] == "reset-me@example.com"
    code = _code(outbox[0])
    assert len(code) == 6

    with SessionLocal() as db:
        stored = db.scalar(select(PasswordResetCode))
        assert code not in stored.code_hash  # only a salted hash is stored

    assert _confirm(client, "reset-me@example.com", code).status_code == 204
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    assert _login(client, "reset-me@example.com", PASSWORD).status_code == 401
    assert _login(client, "reset-me@example.com", NEW_PASSWORD).status_code == 200
    # Single use.
    again = _confirm(client, "reset-me@example.com", code, "another-pass-789")
    assert again.status_code == 422
    assert again.json()["error"]["code"] == "invalid_reset_code"


def test_unknown_email_gets_identical_response_and_no_email(client, outbox):
    _register(client, "known@example.com")
    known = client.post("/api/auth/password-reset/request", json={"email": "known@example.com"})
    unknown = client.post("/api/auth/password-reset/request", json={"email": "nobody@example.com"})
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()
    assert [message["to"] for message in outbox] == ["known@example.com"]
    assert _confirm(client, "nobody@example.com", "123456").status_code == 422


def test_wrong_codes_exhaust_the_code(client, outbox, monkeypatch):
    monkeypatch.setattr(settings, "password_reset_max_attempts", 3)
    _register(client, "guess@example.com")
    client.post("/api/auth/password-reset/request", json={"email": "guess@example.com"})
    code = _code(outbox[0])
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(3):
        assert _confirm(client, "guess@example.com", wrong).status_code == 422
    # The real code no longer works once attempts are exhausted.
    assert _confirm(client, "guess@example.com", code).status_code == 422
    assert _login(client, "guess@example.com", PASSWORD).status_code == 200


def test_expired_code_is_rejected(client, outbox):
    _register(client, "late@example.com")
    client.post("/api/auth/password-reset/request", json={"email": "late@example.com"})
    with SessionLocal() as db:
        record = db.scalar(select(PasswordResetCode))
        record.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
    assert _confirm(client, "late@example.com", _code(outbox[0])).status_code == 422


def test_new_code_supersedes_old_and_requests_are_throttled(client, outbox):
    _register(client, "twice@example.com")
    client.post("/api/auth/password-reset/request", json={"email": "twice@example.com"})
    client.post("/api/auth/password-reset/request", json={"email": "twice@example.com"})
    assert len(outbox) == 1  # second request inside a minute is throttled

    with SessionLocal() as db:
        first = db.scalar(select(PasswordResetCode))
        first.created_at = datetime.now(timezone.utc) - timedelta(minutes=2)
        db.commit()
    client.post("/api/auth/password-reset/request", json={"email": "twice@example.com"})
    assert len(outbox) == 2
    old_code, new_code = _code(outbox[0]), _code(outbox[1])
    if old_code != new_code:
        assert _confirm(client, "twice@example.com", old_code).status_code == 422
    assert _confirm(client, "twice@example.com", new_code).status_code == 204


def test_admin_accounts_cannot_use_email_reset(client, outbox):
    with SessionLocal() as db:
        db.add(
            User(
                email="admin-reset@example.com",
                username="ADMIN",
                role="admin",
                hashed_password=hash_password(PASSWORD),
            )
        )
        db.commit()
    assert client.post(
        "/api/auth/password-reset/request", json={"email": "admin-reset@example.com"}
    ).status_code == 202
    assert outbox == []


def test_reset_is_unavailable_without_email_outside_development(client, monkeypatch):
    monkeypatch.setattr(settings, "smtp_host", "")
    monkeypatch.setattr(settings, "app_env", "production")
    response = client.post("/api/auth/password-reset/request", json={"email": "x@example.com"})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "email_unavailable"


def test_development_without_smtp_logs_the_code(client, monkeypatch, caplog):
    from app.services import email as email_service

    monkeypatch.setattr(settings, "smtp_host", "")
    monkeypatch.setattr(settings, "app_env", "development")
    logged: list[str] = []
    monkeypatch.setattr(
        email_service.logger, "warning", lambda message, *args: logged.append(message % args)
    )
    _register(client, "devlog@example.com")
    assert client.post(
        "/api/auth/password-reset/request", json={"email": "devlog@example.com"}
    ).status_code == 202
    assert any("devlog@example.com" in line and "reset code is" in line for line in logged)


def test_change_password_requires_current_and_revokes_sessions(client):
    token = _register(client, "changer@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    wrong = client.post(
        "/api/auth/change-password",
        headers=headers,
        json={"current_password": "not-it-123", "new_password": NEW_PASSWORD},
    )
    assert wrong.status_code == 401
    unchanged = client.post(
        "/api/auth/change-password",
        headers=headers,
        json={"current_password": PASSWORD, "new_password": PASSWORD},
    )
    assert unchanged.status_code == 422
    assert unchanged.json()["error"]["code"] == "password_unchanged"
    ok = client.post(
        "/api/auth/change-password",
        headers=headers,
        json={"current_password": PASSWORD, "new_password": NEW_PASSWORD},
    )
    assert ok.status_code == 204
    assert client.get("/api/auth/me", headers=headers).status_code == 401
    assert _login(client, "changer@example.com", NEW_PASSWORD).status_code == 200


# --- video consultations removed ---------------------------------------------


def test_video_consultation_mode_is_rejected_for_new_input(client):
    token = _register(client, "novideo@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    posted = client.post(
        "/api/cases",
        headers=headers,
        json={
            "title": "Lease dispute",
            "category": "property",
            "summary": "Landlord kept the deposit without reason.",
            "consultation_method": "video",
        },
    )
    assert posted.status_code == 422
    ok = client.post(
        "/api/cases",
        headers=headers,
        json={
            "title": "Lease dispute",
            "category": "property",
            "summary": "Landlord kept the deposit without reason.",
            "consultation_method": "phone",
        },
    )
    assert ok.status_code == 201, ok.text


def test_video_mode_rejected_for_appointments_and_profiles(client):
    from tests.test_cases import _create_case, _make_user
    from app.api.deps import get_current_user

    client_user = _make_user("individual", "video-client")
    lawyer = _make_user("lawyer", "video-lawyer")
    client.app.dependency_overrides[get_current_user] = lambda: client_user
    try:
        case_id = _create_case(client).json()["id"]
        client.app.dependency_overrides[get_current_user] = lambda: lawyer
        assert client.post(f"/api/cases/{case_id}/accept").status_code == 200
        video = client.post(
            f"/api/cases/{case_id}/appointments",
            json={"scheduled_at": "2030-01-01T10:00:00+00:00", "mode": "video"},
        )
        assert video.status_code == 422
        phone = client.post(
            f"/api/cases/{case_id}/appointments",
            json={"scheduled_at": "2030-01-01T10:00:00+00:00", "mode": "phone"},
        )
        assert phone.status_code == 201
        profile = client.put("/api/lawyer/profile", json={"consultation_modes": ["phone", "Video"]})
        assert profile.status_code == 422
    finally:
        client.app.dependency_overrides.clear()
