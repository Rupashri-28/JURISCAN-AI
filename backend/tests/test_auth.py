"""Tests for the authentication layer (registration, login, sessions).

These exercise the real bearer-token flow rather than the development role
preview, and assert that the backend treats the authenticated role as the single
source of truth.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.config import settings

REGISTER = "/api/auth/register"
LOGIN = "/api/auth/login"
ME = "/api/auth/me"


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _approve(user_id: int) -> None:
    """Approve a pending registration the way the admin dashboard does."""
    from app.core.database import SessionLocal
    from app.models import User

    with SessionLocal() as db:
        db.get(User, user_id).account_status = "APPROVED"
        db.commit()


def _register(client: TestClient, **overrides) -> dict:
    payload = {
        "role": "individual",
        "email": "alex@example.com",
        "password": "supersecret1",
        "full_name": "Alex Doe",
    }
    payload.update(overrides)
    return client.post(REGISTER, json=payload)


def test_register_individual_returns_session(client: TestClient):
    response = _register(client)
    assert response.status_code == 201
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["access_token"]
    assert body["user"]["role"] == "individual"
    assert body["user"]["email"] == "alex@example.com"

    me = client.get(ME, headers=_auth(body["access_token"]))
    assert me.status_code == 200
    assert me.json()["email"] == "alex@example.com"


def test_register_company_requires_organization_name(client: TestClient):
    missing = _register(client, role="company")
    assert missing.status_code == 422

    ok = _register(
        client,
        role="company",
        email="ops@acme-legal.com",
        organization_name="Acme Legal",
        full_name="Acme Admin",
    )
    assert ok.status_code == 201
    body = ok.json()
    assert body["user"]["role"] == "company"
    assert body["user"]["organization_name"] == "Acme Legal"


def test_register_lawyer_requires_professional_details(client: TestClient):
    missing = _register(client, role="lawyer", email="law@example.com")
    assert missing.status_code == 422
    assert "Bar registration number is required" in missing.json()["error"]["message"]

    ok = _register(
        client,
        role="lawyer",
        email="law@example.com",
        full_name="Priya Counsel",
        bar_registration_number="BAR-12345",
        jurisdiction="Maharashtra",
        years_experience=9,
        practice_areas=["property", "family"],
        bio="Property and family practice.",
    )
    assert ok.status_code == 201
    token = ok.json()["access_token"]
    assert ok.json()["user"]["account_status"] == "PENDING"
    pending = client.get("/api/lawyer/profile", headers=_auth(token))
    assert pending.status_code == 403
    assert pending.json()["error"]["code"] == "account_pending_approval"
    _approve(ok.json()["user"]["id"])

    profile = client.get("/api/lawyer/profile", headers=_auth(token))
    assert profile.status_code == 200
    data = profile.json()
    assert data["bar_registration_number"] == "BAR-12345"
    assert data["practice_areas"] == ["property", "family"]
    assert "verification_status" not in data


def test_register_lawyer_with_optional_fields_empty(client: TestClient):
    ok = _register(
        client,
        role="lawyer",
        email="minimal_lawyer@example.com",
        full_name="Minimal Lawyer",
        bar_registration_number="BAR-MINIMAL-001",
    )
    assert ok.status_code == 201
    token = ok.json()["access_token"]
    assert ok.json()["user"]["account_status"] == "PENDING"
    pending = client.get("/api/lawyer/profile", headers=_auth(token))
    assert pending.status_code == 403
    assert pending.json()["error"]["code"] == "account_pending_approval"
    _approve(ok.json()["user"]["id"])

    profile = client.get("/api/lawyer/profile", headers=_auth(token))
    assert profile.status_code == 200
    data = profile.json()
    assert data["bar_registration_number"] == "BAR-MINIMAL-001"
    assert data["jurisdiction"] is None
    assert data["years_experience"] is None
    assert data["practice_areas"] == []
    assert data["languages"] == []
    assert data["location"] is None
    assert data["bio"] is None
    assert "verification_status" not in data


def test_register_lawyer_accepts_comma_separated_practice_areas_and_languages(client: TestClient):
    ok = _register(
        client,
        role="lawyer",
        email="flex_lawyer@example.com",
        full_name="Flex Lawyer",
        bar_registration_number="BAR-FLEX-002",
        practice_areas="corporate, taxation",
        languages="English, Hindi",
    )
    assert ok.status_code == 201
    token = ok.json()["access_token"]
    assert ok.json()["user"]["account_status"] == "PENDING"
    pending = client.get("/api/lawyer/profile", headers=_auth(token))
    assert pending.status_code == 403
    assert pending.json()["error"]["code"] == "account_pending_approval"
    _approve(ok.json()["user"]["id"])

    profile = client.get("/api/lawyer/profile", headers=_auth(token))
    assert profile.status_code == 200
    data = profile.json()
    assert data["practice_areas"] == ["corporate", "taxation"]
    assert data["languages"] == ["English", "Hindi"]


def test_registration_validation_rules(client: TestClient):
    # Invalid email
    bad_email = _register(client, email="not-an-email")
    assert bad_email.status_code == 422
    assert "email" in bad_email.json()["error"]["message"].lower()

    # Short password (< 8 chars)
    short_pw = _register(client, email="valid@example.com", password="short")
    assert short_pw.status_code == 422
    assert "password" in short_pw.json()["error"]["message"].lower()

    # Blank full name
    blank_name = _register(client, email="valid2@example.com", full_name="   ")
    assert blank_name.status_code == 422
    assert "full name" in blank_name.json()["error"]["message"].lower()


def test_admin_role_cannot_be_self_registered(client: TestClient):
    response = _register(client, role="admin", email="admin@example.com")
    assert response.status_code == 422


def test_duplicate_email_is_rejected(client: TestClient):
    assert _register(client).status_code == 201
    duplicate = _register(client, full_name="Someone Else")
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "email_taken"


def test_login_success_and_failure(client: TestClient):
    _register(client)

    ok = client.post(LOGIN, json={"email": "alex@example.com", "password": "supersecret1"})
    assert ok.status_code == 200
    assert ok.json()["user"]["username"]

    wrong = client.post(LOGIN, json={"email": "alex@example.com", "password": "nope-nope"})
    assert wrong.status_code == 401
    assert wrong.json()["error"]["code"] == "invalid_credentials"

    unknown = client.post(LOGIN, json={"email": "ghost@example.com", "password": "supersecret1"})
    assert unknown.status_code == 401


def test_me_requires_a_token(client: TestClient):
    response = client.get(ME)
    assert response.status_code == 401


def test_invalid_token_is_rejected(client: TestClient):
    response = client.get(ME, headers=_auth("not-a-real-token"))
    assert response.status_code == 401


def test_authenticated_role_is_authoritative_over_preview_header(client: TestClient):
    token = _register(client).json()["access_token"]

    headers = _auth(token)
    headers["X-Developer-Role"] = "lawyer"

    forbidden = client.get("/api/lawyer/profile", headers=headers)
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "insufficient_role"


def test_missing_token_is_rejected_when_demo_fallback_is_disabled(
    client: TestClient, monkeypatch
):
    monkeypatch.setattr(settings, "allow_demo_user", False)

    response = client.get("/api/documents")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"

    preview = client.get(
        "/api/cases/mine", headers={"X-Developer-Role": "lawyer"}
    )
    assert preview.status_code == 401


def test_invalid_token_never_falls_back_to_demo_user(
    client: TestClient, monkeypatch
):
    monkeypatch.setattr(settings, "allow_demo_user", True)

    response = client.get(
        "/api/documents", headers=_auth("not-a-real-token")
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_token"
