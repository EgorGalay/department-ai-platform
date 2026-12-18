"""Run the local backend without Docker or a remote model."""

import os
import secrets
from pathlib import Path

import uvicorn
from alembic import command
from alembic.config import Config
from sqlalchemy import select


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    os.chdir(root / "backend")
    database = root / "data" / "offline.sqlite3"
    database.parent.mkdir(exist_ok=True)
    os.environ.update(
        ENVIRONMENT="development",
        OFFLINE_MODE="true",
        DATABASE_URL=f"sqlite:///{database.as_posix()}",
        JWT_SECRET_KEY=secrets.token_hex(32),
        API_V1_PREFIX="/api/v1",
        CORS_ORIGINS='["http://localhost:3000","http://127.0.0.1:3000"]',
    )
    command.upgrade(Config("alembic.ini"), "head")

    from department_ai.infrastructure.database.session import SessionLocal
    from department_ai.modules.identity.bootstrap_admin import main as create_admin
    from department_ai.modules.identity.infrastructure.models import OrganizationMembership

    with SessionLocal() as session:
        admin = session.scalar(
            select(OrganizationMembership.user_id)
            .where(OrganizationMembership.role == "admin")
            .limit(1)
        )
    if admin is None:
        create_admin()
    uvicorn.run("department_ai.main:app", host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
