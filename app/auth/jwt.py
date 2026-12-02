from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from enum import StrEnum

import bcrypt
from jose import jwt
from pydantic import BaseModel, Field
from sqlalchemy import select as sa_select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings


def hash_password(password: str) -> str:
    """Hash password using bcrypt with salt."""
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(plain_password: str, password_hash: str | None) -> bool:
    """Verify password against bcrypt hash."""
    if not password_hash:
        return False
    return bcrypt.checkpw(plain_password.encode(), password_hash.encode())


def validate_password_strength(password: str) -> None:
    """Validate password meets minimum complexity requirements."""
    if len(password) < 12:
        raise ValueError("Password must be at least 12 characters long")
    if not any(c.isupper() for c in password):
        raise ValueError("Password must contain at least one uppercase letter")
    if not any(c.islower() for c in password):
        raise ValueError("Password must contain at least one lowercase letter")
    if not any(c.isdigit() for c in password):
        raise ValueError("Password must contain at least one digit")
    if not any(c in "!@#$%^&*()_+-=[]{}|;:,.<>?" for c in password):
        raise ValueError("Password must contain at least one special character")


class UserRole(StrEnum):
    ADMIN = "admin"
    USER = "user"
    SERVICE = "service"


class TokenPayload(BaseModel):
    sub: str
    role: UserRole = UserRole.USER
    exp: int
    iat: int
    type: str = "access"


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class User(BaseModel):
    id: str
    username: str
    email: str | None = None
    role: UserRole = UserRole.USER
    is_active: bool = True
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


async def get_user_by_id(user_id: str, session: AsyncSession) -> User | None:
    from app.db.models import User as DBUser

    db_user = await session.get(DBUser, user_id)
    if db_user is None:
        return None
    return User(
        id=db_user.id,
        username=db_user.username,
        email=db_user.email,
        role=UserRole(db_user.role),
        is_active=db_user.is_active,
        created_at=db_user.created_at,
    )


async def create_access_token(user: User, expires_delta: timedelta | None = None) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    expire = now + (expires_delta or timedelta(minutes=settings.jwt_access_token_expire_minutes))
    payload = TokenPayload(
        sub=user.id,
        role=user.role,
        exp=int(expire.timestamp()),
        iat=int(now.timestamp()),
        type="access",
    )
    return str(
        jwt.encode(payload.model_dump(), settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    )


async def create_refresh_token(user: User) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    expire = now + timedelta(days=settings.jwt_refresh_token_expire_days)
    payload = TokenPayload(
        sub=user.id,
        role=user.role,
        exp=int(expire.timestamp()),
        iat=int(now.timestamp()),
        type="refresh",
    )
    return str(
        jwt.encode(payload.model_dump(), settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    )


async def create_token_pair(user: User) -> TokenPair:
    access_token = await create_access_token(user)
    refresh_token = await create_refresh_token(user)
    settings = get_settings()
    return TokenPair(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=settings.jwt_access_token_expire_minutes * 60,
    )


async def decode_token(token: str) -> TokenPayload | None:
    settings = get_settings()
    try:
        payload = jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
        return TokenPayload(**payload)
    except jwt.JWTError:
        return None


async def verify_token(token: str, session: AsyncSession) -> User | None:
    payload = await decode_token(token)
    if not payload or payload.type != "access":
        return None
    user = await get_user_by_id(payload.sub, session)
    if not user or not user.is_active:
        return None
    return user


async def authenticate_user(username: str, password: str, session: AsyncSession) -> User | None:
    from app.db.models import User as DBUser

    result = await session.execute(sa_select(DBUser).where(DBUser.username == username))
    db_user = result.scalar_one_or_none()
    if db_user is None:
        return None
    if not verify_password(password, db_user.hashed_password):
        return None
    if not db_user.is_active:
        return None
    return User(
        id=db_user.id,
        username=db_user.username,
        email=db_user.email,
        role=UserRole(db_user.role),
        is_active=db_user.is_active,
        created_at=db_user.created_at,
    )


def require_role(
    *allowed_roles: UserRole,
) -> Callable[[User], User]:
    def role_checker(user: User) -> User:
        if user.role not in allowed_roles:
            from fastapi import HTTPException, status

            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions",
            )
        return user

    return role_checker
