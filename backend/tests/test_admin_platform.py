"""Platform admin: dedicated ADMIN sign-in, forced first password change,
admin-only API, registration approval, account deactivation and audit log."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.deps import authenticate_token
from app.config import settings
from app.core.database import SessionLocal
from app.core.security import hash_password
from app.models import AdminAuditLog, User
from app.services.admin import ADMIN_USERNAME, ensure_dev_admin

ADMIN_PASSWORD = "admin-strong-pass-1"


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _make_admin(password: str = ADMIN_PASSWORD, must_change: bool = False) -> int:
    with SessionLocal() as db:
        admin = User(
            email="platform-admin@example.com",
            username=ADMIN_USERNAME,
            full_name="Platform Admin",
            role="admin",
            hashed_password=hash_password(password),
            must_change_password=must_change,
        )
        db.add(admin)
        db.commit()
        return admin.id


def _admin_token(client: TestClient, password: str = ADMIN_PASSWORD) -> str:
    response = client.post(
        "/api/auth/admin/login", json={"username": "ADMIN", "password": password}
    )
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def _register(client: TestClient, role: str, email: str, **extra) -> dict:
    body = {"email": email, "password": "member-pass-123", "full_name": "Member", "role": role}
    if role == "lawyer":
        body["bar_registration_number"] = "BAR-1"
    if role == "company":
        body["organization_name"] = "Acme Co"
    body.update(extra)
    response = client.post("/api/auth/register", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _actions(target_id: int) -> list[str]:
    with SessionLocal() as db:
        return list(
            db.scalars(
                select(AdminAuditLog.action)
                .where(AdminAuditLog.target_user_id == target_id)
                .order_by(AdminAuditLog.id)
            )
        )


# --- bootstrap and sign-in ---------------------------------------------------


def test_dev_bootstrap_creates_admin_once_and_only_in_development(monkeypatch):
    with SessionLocal() as db:
        assert ensure_dev_admin(db) is None  # APP_ENV=test: never
    monkeypatch.setattr(settings, "app_env", "production")
    with SessionLocal() as db:
        assert ensure_dev_admin(db) is None
    monkeypatch.setattr(settings, "app_env", "development")
    with SessionLocal() as db:
        admin = ensure_dev_admin(db)
        assert admin is not None
        assert admin.username == "ADMIN"
        assert admin.role == "admin"
        assert admin.must_change_password is True
        assert ensure_dev_admin(db) is None  # idempotent


def test_bootstrap_admin_must_change_password_before_anything_else(client, monkeypatch):
    monkeypatch.setattr(settings, "app_env", "development")
    with SessionLocal() as db:
        ensure_dev_admin(db)
    monkeypatch.setattr(settings, "app_env", "test")

    token = _admin_token(client, "admin")
    me = client.get("/api/auth/me", headers=_auth(token))
    assert me.status_code == 200
    assert me.json()["must_change_password"] is True
    blocked = client.get("/api/admin/overview", headers=_auth(token))
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "password_change_required"

    same = client.post(
        "/api/auth/change-password",
        headers=_auth(token),
        json={"current_password": "admin", "new_password": "admin"},
    )
    assert same.status_code == 422  # too short and unchanged
    changed = client.post(
        "/api/auth/change-password",
        headers=_auth(token),
        json={"current_password": "admin", "new_password": ADMIN_PASSWORD},
    )
    assert changed.status_code == 204
    assert client.get("/api/auth/me", headers=_auth(token)).status_code == 401

    fresh = _admin_token(client)
    assert client.get("/api/admin/overview", headers=_auth(fresh)).status_code == 200
    with SessionLocal() as db:
        admin = db.scalar(select(User).where(User.username == "ADMIN"))
        assert admin.must_change_password is False
    assert "admin.password_changed" in _actions(admin.id)


def test_admin_uses_dedicated_login_only(client):
    _make_admin()
    email_login = client.post(
        "/api/auth/login",
        json={"email": "platform-admin@example.com", "password": ADMIN_PASSWORD},
    )
    assert email_login.status_code == 403
    assert email_login.json()["error"]["code"] == "admin_login_required"

    assert client.post(
        "/api/auth/admin/login", json={"username": "admin", "password": ADMIN_PASSWORD}
    ).status_code == 200
    assert client.post(
        "/api/auth/admin/login", json={"username": "ADMIN", "password": "wrong-pass"}
    ).status_code == 401

    # A regular account can never use the admin sign-in.
    member = _register(client, "individual", "plain@example.com")
    assert client.post(
        "/api/auth/admin/login",
        json={"username": member["user"]["username"], "password": "member-pass-123"},
    ).status_code == 401


def test_public_admin_registration_is_impossible(client):
    response = client.post(
        "/api/auth/register",
        json={
            "email": "sneaky@example.com",
            "password": "sneaky-pass-123",
            "full_name": "Sneaky",
            "role": "admin",
        },
    )
    assert response.status_code == 422


@pytest.mark.parametrize("role", ["individual", "lawyer", "company"])
def test_admin_api_rejects_every_other_role(client, role):
    data = _register(client, role, f"{role}-noadmin@example.com")
    with SessionLocal() as db:  # even an approved account
        db.get(User, data["user"]["id"]).account_status = "APPROVED"
        db.commit()
    headers = _auth(data["access_token"])
    for path in ("/api/admin/overview", "/api/admin/users", "/api/admin/registrations", "/api/admin/audit-log"):
        response = client.get(path, headers=headers)
        assert response.status_code == 403, (role, path)
        assert response.json()["error"]["code"] == "insufficient_role"
    assert client.post("/api/admin/users/1/approve", headers=headers).status_code == 403


# --- registration approval -----------------------------------------------------


def test_lawyer_and_company_registrations_wait_for_approval(client):
    _make_admin()
    admin = _auth(_admin_token(client))
    individual = _register(client, "individual", "person@example.com")
    lawyer = _register(client, "lawyer", "pending-lawyer@example.com")
    company = _register(client, "company", "pending-company@example.com")
    assert individual["user"]["account_status"] == "APPROVED"
    assert lawyer["user"]["account_status"] == "PENDING"
    assert company["user"]["account_status"] == "PENDING"

    # Pending accounts can see their own session but not use role features.
    lawyer_h, company_h = _auth(lawyer["access_token"]), _auth(company["access_token"])
    assert client.get("/api/auth/me", headers=lawyer_h).status_code == 200
    for headers, path in ((lawyer_h, "/api/cases/mine"), (company_h, "/api/company/team")):
        response = client.get(path, headers=headers)
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "account_pending_approval"
    with SessionLocal() as db:
        assert authenticate_token(db, lawyer["access_token"]) is None  # no sockets

    pending = client.get("/api/admin/registrations", headers=admin).json()
    assert {row["id"] for row in pending["items"]} == {lawyer["user"]["id"], company["user"]["id"]}
    only_lawyers = client.get("/api/admin/registrations?role=lawyer", headers=admin).json()
    assert [row["id"] for row in only_lawyers["items"]] == [lawyer["user"]["id"]]
    assert only_lawyers["items"][0]["bar_registration_number"] == "BAR-1"

    approved = client.post(f"/api/admin/users/{lawyer['user']['id']}/approve", headers=admin)
    assert approved.status_code == 200
    assert approved.json()["account_status"] == "APPROVED"
    assert client.get("/api/cases/mine", headers=lawyer_h).status_code == 200

    no_reason = client.post(
        f"/api/admin/users/{company['user']['id']}/reject", headers=admin, json={}
    )
    assert no_reason.status_code == 422
    rejected = client.post(
        f"/api/admin/users/{company['user']['id']}/reject",
        headers=admin,
        json={"reason": "Could not confirm the organisation."},
    )
    assert rejected.status_code == 200
    blocked = client.get("/api/company/team", headers=company_h)
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "account_rejected"
    me = client.get("/api/auth/me", headers=company_h).json()
    assert me["account_status"] == "REJECTED"
    assert me["account_review_note"] == "Could not confirm the organisation."

    assert client.get("/api/admin/registrations", headers=admin).json()["total"] == 0
    everything = client.get("/api/admin/registrations?account_status=all", headers=admin).json()
    assert everything["total"] == 2

    assert _actions(lawyer["user"]["id"]) == ["registration.approved"]
    assert _actions(company["user"]["id"]) == ["registration.rejected"]
    log = client.get("/api/admin/audit-log", headers=admin).json()["items"]
    rejected_entry = next(item for item in log if item["action"] == "registration.rejected")
    assert rejected_entry["actor_username"] == "ADMIN"
    assert rejected_entry["details"]["reason"] == "Could not confirm the organisation."

    individual_id = individual["user"]["id"]
    not_reviewable = client.post(f"/api/admin/users/{individual_id}/approve", headers=admin)
    assert not_reviewable.status_code == 409


def test_existing_accounts_default_to_approved(client):
    with SessionLocal() as db:
        legacy = User(email="legacy-lawyer@example.com", username="legacy-lawyer", role="lawyer")
        db.add(legacy)
        db.commit()
        assert legacy.account_status == "APPROVED"
        assert legacy.must_change_password is False


# --- user management -----------------------------------------------------------


def test_admin_lists_and_deactivates_users(client):
    admin_id = _make_admin()
    admin = _auth(_admin_token(client))
    member = _register(client, "individual", "deactivate-me@example.com")
    member_id = member["user"]["id"]

    listing = client.get("/api/admin/users?q=deactivate-me", headers=admin).json()
    assert listing["total"] == 1 and listing["items"][0]["id"] == member_id
    overview = client.get("/api/admin/overview", headers=admin).json()
    assert overview["users_by_role"]["individual"] >= 1

    deactivated = client.post(
        f"/api/admin/users/{member_id}/deactivate", headers=admin, json={"reason": "Spam"}
    )
    assert deactivated.status_code == 200
    assert deactivated.json()["is_active"] is False
    # Existing sessions are revoked and new sign-ins refused.
    assert client.get("/api/auth/me", headers=_auth(member["access_token"])).status_code == 401
    login = client.post(
        "/api/auth/login", json={"email": "deactivate-me@example.com", "password": "member-pass-123"}
    )
    assert login.status_code == 403
    assert client.post(f"/api/admin/users/{member_id}/deactivate", headers=admin).status_code == 409

    assert client.post(f"/api/admin/users/{member_id}/reactivate", headers=admin).status_code == 200
    assert client.post(
        "/api/auth/login", json={"email": "deactivate-me@example.com", "password": "member-pass-123"}
    ).status_code == 200

    # The admin account itself is protected.
    protected = client.post(f"/api/admin/users/{admin_id}/deactivate", headers=admin)
    assert protected.status_code == 403
    assert _actions(member_id) == ["user.deactivated", "user.reactivated"]
    assert client.get("/api/admin/users/999999", headers=admin).status_code in (404, 405)
    assert client.post("/api/admin/users/999999/approve", headers=admin).status_code == 404
