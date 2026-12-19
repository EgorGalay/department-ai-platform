from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, inspect
from sqlalchemy.orm import Session

from department_ai.bootstrap import create_app
from department_ai.core.config.settings import get_settings
from department_ai.infrastructure.database.session import get_db_session
from department_ai.modules.identity.infrastructure.models import (
    Invitation,
    Organization,
    OrganizationMembership,
    User,
)
from department_ai.modules.identity.infrastructure.security import create_access_token

EMAIL = "member@example.org"
PASSWORD = "local-only-strong-test"
ACCEPT = "/api/v1/auth/accept-invitation"
ORG, OTHER, ADMIN = uuid4(), uuid4(), uuid4()
BASE = f"/api/v1/organizations/{ORG}"
INVITES = BASE + "/invitations"
MEMBERS = BASE + "/members"


@pytest.fixture
def database(tmp_path, monkeypatch):
    monkeypatch.chdir(Path(__file__).resolve().parents[2])
    url = f"sqlite:///{(tmp_path / 'test.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "head")
    engine = create_engine(url)

    @event.listens_for(engine, "connect")
    def enable_fk(conn, _):
        conn.execute("PRAGMA foreign_keys=ON")

    with Session(engine) as db:
        db.add_all(
            [
                Organization(id=ORG, name="One", slug="one"),
                Organization(id=OTHER, name="Two", slug="two"),
                User(id=ADMIN, email="admin@example.org", full_name="Admin"),
            ]
        )
        db.flush()
        db.add(OrganizationMembership(organization_id=ORG, user_id=ADMIN, role="admin"))
        db.commit()
    yield engine
    engine.dispose()


@pytest.fixture
def client(database):
    app = create_app()

    def session():
        with Session(database, expire_on_commit=False) as db:
            yield db

    app.dependency_overrides[get_db_session] = session
    with TestClient(app) as client:
        client.headers["Authorization"] = "Bearer " + create_access_token(ADMIN, get_settings())
        yield client


def issue(client, role="student"):
    response = client.post(INVITES, json={"email": EMAIL.upper(), "role": role})
    assert response.status_code == 201
    assert response.headers["Cache-Control"] == "no-store"
    return {
        "email": EMAIL,
        "code": response.json()["code"],
        "full_name": "Student",
        "password": PASSWORD,
    }


def test_join_promote_remove(client, database):
    body = issue(client)
    with Session(database) as db:
        invitation = db.get(Invitation, (ORG, EMAIL))
        assert invitation.code_hash != body["code"]
    listing = client.get(INVITES)
    assert body["code"] not in listing.text and "code_hash" not in listing.text
    assert client.post(ACCEPT, json={**body, "password": "short"}).status_code == 422
    assert client.post(ACCEPT, json={**body, "email": "other@example.org"}).status_code == 400
    result = client.post(ACCEPT, json=body)
    assert result.status_code == 200
    assert client.post(ACCEPT, json=body).status_code == 400
    assert client.get(INVITES).json() == []
    assert client.post(INVITES, json={"email": EMAIL, "role": "student"}).status_code == 409
    headers = {"Authorization": "Bearer " + result.json()["access_token"]}
    profile = client.get("/api/v1/auth/me", headers=headers).json()
    assert profile["memberships"][0]["role"] == "student"
    uid = profile["id"]
    assert client.get(MEMBERS, headers=headers).status_code == 403
    assert (
        client.post(
            INVITES, headers=headers, json={"email": "a@b.c", "role": "teacher"}
        ).status_code
        == 403
    )
    target = f"{MEMBERS}/{uid}"
    assert client.patch(target, json={"role": "admin"}).status_code == 422
    assert client.patch(target, json={"role": "teacher"}).status_code == 204
    assert (
        client.get("/api/v1/auth/me", headers=headers).json()["memberships"][0]["role"] == "teacher"
    )
    assert client.delete(target, headers=headers).status_code == 403
    assert client.delete(target).status_code == 204
    assert client.get(f"/api/v1/knowledge/{ORG}/documents", headers=headers).status_code == 403
    assert client.get("/api/v1/auth/me", headers=headers).json()["memberships"] == []
    assert (
        client.post(
            "/api/v1/auth/token", data={"username": EMAIL, "password": PASSWORD}
        ).status_code
        == 200
    )


def test_existing_account_preserved(client, database):
    body = issue(client)
    assert client.post(ACCEPT, json=body).status_code == 200
    uid = next(user["user_id"] for user in client.get(MEMBERS).json() if user["email"] == EMAIL)
    with Session(database) as db:
        db.add(OrganizationMembership(user_id=UUID(uid), organization_id=OTHER, role="student"))
        db.commit()
    assert client.delete(f"{MEMBERS}/{uid}").status_code == 204
    invite = issue(client, "teacher")
    assert client.post(ACCEPT, json={**invite, "password": "another-password"}).status_code == 401
    assert client.post(ACCEPT, json={**invite, "full_name": "Changed"}).status_code == 200
    with Session(database) as db:
        assert db.get(User, UUID(uid)).full_name == "Student"
        assert db.get(OrganizationMembership, (UUID(uid), OTHER)).role == "student"


def test_cancel_reissue_expire(client, database):
    old = issue(client)
    current = issue(client)
    assert client.post(ACCEPT, json=old).status_code == 400
    assert client.post(INVITES + "/cancel", json={"email": EMAIL}).status_code == 204
    assert client.post(ACCEPT, json=current).status_code == 400
    expired = issue(client)
    with Session(database) as db:
        db.get(Invitation, (ORG, EMAIL)).expires_at = datetime.now(UTC) - timedelta(hours=1)
        db.commit()
    assert client.get(INVITES).json() == []
    assert client.post(ACCEPT, json=expired).status_code == 400


def test_admin_boundaries(client):
    assert client.delete(f"{MEMBERS}/{ADMIN}").status_code == 403
    assert client.patch(f"{MEMBERS}/{ADMIN}", json={"role": "student"}).status_code == 403
    assert client.post(INVITES, json={"email": EMAIL, "role": "admin"}).status_code == 422
    assert client.get(f"/api/v1/organizations/{OTHER}/invitations").status_code == 403


def test_migration_round_trip(database):
    cfg = Config("alembic.ini")
    command.downgrade(cfg, "0008_answer_mode")
    assert not inspect(database).has_table("vector_cleanup")
    assert not inspect(database).has_table("organization_invitations")
    command.upgrade(cfg, "head")
    assert inspect(database).has_table("vector_cleanup")
    assert inspect(database).has_table("organization_invitations")
    with Session(database) as db:
        assert db.get(OrganizationMembership, (ADMIN, ORG)).role == "admin"


def test_cleanup_worker_runs_only_in_production(monkeypatch):
    from threading import Event

    from department_ai.modules.knowledge.infrastructure import cleanup

    called = Event()
    monkeypatch.setattr(cleanup, "_process_next", called.set)
    settings = get_settings().model_copy(update={"environment": "development"})
    with TestClient(create_app(settings)):
        assert not called.is_set()
    settings = settings.model_copy(update={"environment": "production"})
    with TestClient(create_app(settings)):
        assert called.wait(3)
