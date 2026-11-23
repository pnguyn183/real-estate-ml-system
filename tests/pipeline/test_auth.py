import pytest
from fastapi import HTTPException

from modeling.auth import AuthService, FileUserStore, build_auth_service


def build_service(tmp_path):
    return AuthService(
        FileUserStore(tmp_path / "users.json"),
        "test-auth-secret-key-with-at-least-32-chars",
        token_expire_minutes=5,
    )


def test_public_registration_never_grants_admin_and_admin_is_provisioned_out_of_band(tmp_path):
    service = build_service(tmp_path)

    first_user = service.register("member@example.com", "StrongPass1", "Regular User")
    user = service.register("user@example.com", "StrongPass1", "Regular User")
    admin = service.create_initial_admin("admin@example.com", "StrongPass1", "Admin User")

    assert first_user.email == "member@example.com"
    assert first_user.role == "user"
    assert user.role == "user"
    assert service.authenticate("admin@example.com", "StrongPass1").id == admin.id
    assert admin.role == "admin"


def test_initial_admin_provisioning_is_one_time(tmp_path):
    service = build_service(tmp_path)
    service.register("user@example.com", "StrongPass1", "Regular User")
    admin = service.create_initial_admin("admin@example.com", "StrongPass1", "Admin User")
    assert admin.role == "admin"

    with pytest.raises(HTTPException) as exc:
        service.create_initial_admin("another@example.com", "StrongPass1", "Another Admin")
    assert exc.value.status_code == 409


def test_api_auth_service_requires_a_configured_signing_secret(monkeypatch):
    monkeypatch.delenv("AUTH_SECRET_KEY", raising=False)

    with pytest.raises(RuntimeError, match="AUTH_SECRET_KEY is required"):
        build_auth_service()


def test_token_round_trip_and_role_change_invalidates_old_token(tmp_path):
    service = build_service(tmp_path)
    admin = service.create_initial_admin("admin@example.com", "StrongPass1", "Admin User")
    token = service.create_access_token(admin)

    assert service.user_from_token(token).id == admin.id

    second_admin = service.register("second@example.com", "StrongPass1", "Second Admin")
    service.update_user_role(second_admin.id, "admin", admin)
    service.update_user_role(admin.id, "manager", admin)

    with pytest.raises(HTTPException) as exc:
        service.user_from_token(token)
    assert exc.value.status_code == 401


def test_duplicate_email_and_weak_password_are_rejected(tmp_path):
    service = build_service(tmp_path)

    with pytest.raises(HTTPException) as exc:
        service.register("weak@example.com", "password", "Weak User")
    assert exc.value.status_code == 422

    service.register("user@example.com", "StrongPass1", "User")
    with pytest.raises(HTTPException) as duplicate:
        service.register("USER@example.com", "StrongPass1", "User")
    assert duplicate.value.status_code == 409


def test_cannot_disable_or_demote_last_admin(tmp_path):
    service = build_service(tmp_path)
    admin = service.create_initial_admin("admin@example.com", "StrongPass1", "Admin User")

    with pytest.raises(HTTPException) as disable:
        service.set_user_active(admin.id, False, admin)
    assert disable.value.status_code == 400

    with pytest.raises(HTTPException) as demote:
        service.update_user_role(admin.id, "manager", admin)
    assert demote.value.status_code == 400
