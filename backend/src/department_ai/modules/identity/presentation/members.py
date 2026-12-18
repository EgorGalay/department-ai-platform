import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from department_ai.core.config.settings import Settings, get_settings
from department_ai.modules.identity.infrastructure.models import (
    Invitation,
    OrganizationMembership,
    User,
)
from department_ai.modules.identity.infrastructure.security import (
    create_access_token,
    hash_password,
    verify_password,
)
from department_ai.modules.identity.presentation.dependencies import (
    DatabaseSession,
    require_organization_admin,
)
from department_ai.modules.identity.presentation.schemas import TokenResponse

router = APIRouter(tags=["identity"])
admin = APIRouter(
    prefix="/organizations/{organization_id}", dependencies=[Depends(require_organization_admin)]
)


class Address(BaseModel):
    email: str = Field(max_length=320, pattern=r"^[^@\s]+@[^@\s]+$")

    @field_validator("email", mode="before")
    @classmethod
    def normalize(cls, value: object) -> object:
        return value.strip().casefold() if isinstance(value, str) else value


class MemberRole(BaseModel):
    role: Literal["teacher", "student"]


class Invite(Address):
    role: Literal["teacher", "student"]


class Pending(Invite):
    model_config = ConfigDict(from_attributes=True)
    expires_at: datetime


class Issued(Pending):
    code: str


class Accept(Address):
    code: SecretStr = Field(min_length=1, max_length=128)
    password: SecretStr = Field(min_length=1, max_length=1024)
    full_name: str = Field(default="", max_length=200)


def _digest(code: str) -> str:
    return hashlib.sha256(code.strip().encode()).hexdigest()


def _commit(session: DatabaseSession) -> None:
    try:
        session.commit()
    except IntegrityError as error:
        session.rollback()
        raise HTTPException(409, "Данные изменились. Обновите страницу и повторите.") from error


@admin.get("/invitations", response_model=list[Pending])
def pending(organization_id: UUID, session: DatabaseSession) -> list[Invitation]:
    return list(
        session.scalars(
            select(Invitation)
            .where(
                Invitation.organization_id == organization_id,
                Invitation.expires_at > datetime.now(UTC),
            )
            .order_by(Invitation.email)
        )
    )


@admin.post("/invitations", status_code=201)
def invite(
    organization_id: UUID, body: Invite, session: DatabaseSession, response: Response
) -> Issued:
    member = session.scalar(
        select(User.id)
        .join(OrganizationMembership)
        .where(OrganizationMembership.organization_id == organization_id, User.email == body.email)
    )
    if member:
        raise HTTPException(409, "Пользователь уже состоит в организации")
    invitation = session.get(Invitation, (organization_id, body.email), with_for_update=True)
    if invitation is None:
        invitation = Invitation(organization_id=organization_id, email=body.email)
        session.add(invitation)
    code = secrets.token_urlsafe(24)
    invitation.code_hash = _digest(code)
    invitation.expires_at = datetime.now(UTC) + timedelta(hours=24)
    invitation.role = body.role
    _commit(session)
    response.headers["Cache-Control"] = "no-store"
    return Issued(**body.model_dump(), code=code, expires_at=invitation.expires_at)


@admin.post("/invitations/cancel", status_code=204)
def cancel(organization_id: UUID, body: Address, session: DatabaseSession) -> Response:
    invitation = session.get(Invitation, (organization_id, body.email), with_for_update=True)
    if invitation is None:
        raise HTTPException(404, "Приглашение не найдено")
    session.delete(invitation)
    _commit(session)
    return Response(status_code=204)


@router.post("/auth/accept-invitation")
def accept(
    body: Accept,
    session: DatabaseSession,
    settings: Annotated[Settings, Depends(get_settings)],
    response: Response,
) -> TokenResponse:
    invitation = session.scalar(
        select(Invitation)
        .where(
            Invitation.code_hash == _digest(body.code.get_secret_value()),
            Invitation.email == body.email,
            Invitation.expires_at > datetime.now(UTC),
        )
        .with_for_update()
    )
    if invitation is None:
        raise HTTPException(400, "Проверьте email и код. Приглашение могло истечь.")
    user = session.scalar(select(User).where(User.email == body.email))
    password = body.password.get_secret_value()
    if user is None:
        if len(password) < 12 or not body.full_name.strip():
            raise HTTPException(422, "Укажите имя и пароль от 12 символов для нового аккаунта")
        user = User(
            email=body.email,
            full_name=body.full_name.strip(),
            password_hash=hash_password(password),
        )
        session.add(user)
        try:
            session.flush()
        except IntegrityError as error:
            session.rollback()
            raise HTTPException(409, "Аккаунт уже создан. Введите действующий пароль.") from error
    elif not user.is_active or not verify_password(password, user.password_hash):
        raise HTTPException(401, "Для существующего аккаунта нужен действующий пароль")
    elif session.get(OrganizationMembership, (user.id, invitation.organization_id)):
        raise HTTPException(409, "Вы уже состоите в организации")
    session.add(
        OrganizationMembership(
            user_id=user.id, organization_id=invitation.organization_id, role=invitation.role
        )
    )
    session.delete(invitation)
    _commit(session)
    response.headers["Cache-Control"] = "no-store"
    return TokenResponse(access_token=create_access_token(user.id, settings))


def _editable(
    organization_id: UUID, user_id: UUID, session: DatabaseSession
) -> OrganizationMembership:
    member = session.get(OrganizationMembership, (user_id, organization_id), with_for_update=True)
    if member is None:
        raise HTTPException(404, "Участник не найден")
    if member.role == "admin":
        raise HTTPException(403, "Нельзя изменить доступ администратора")
    return member


@admin.patch("/members/{user_id}", status_code=204)
def change_role(
    organization_id: UUID, user_id: UUID, body: MemberRole, session: DatabaseSession
) -> Response:
    member = _editable(organization_id, user_id, session)
    member.role = body.role
    _commit(session)
    return Response(status_code=204)


@admin.delete("/members/{user_id}", status_code=204)
def remove(organization_id: UUID, user_id: UUID, session: DatabaseSession) -> Response:
    session.delete(_editable(organization_id, user_id, session))
    _commit(session)
    return Response(status_code=204)


router.include_router(admin)
