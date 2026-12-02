from __future__ import annotations

from app.auth.dependencies import (
    get_current_user,
    get_optional_user,
    require_admin,
    require_roles,
    require_service_or_admin,
)
from app.auth.jwt import (
    TokenPair,
    TokenPayload,
    User,
    UserRole,
    authenticate_user,
    create_access_token,
    create_refresh_token,
    create_token_pair,
    decode_token,
    get_user_by_id,
    verify_token,
)
from app.auth.router import router as auth_router

__all__ = [
    "User",
    "UserRole",
    "TokenPayload",
    "TokenPair",
    "authenticate_user",
    "create_access_token",
    "create_refresh_token",
    "create_token_pair",
    "decode_token",
    "get_user_by_id",
    "verify_token",
    "get_current_user",
    "get_optional_user",
    "require_admin",
    "require_roles",
    "require_service_or_admin",
    "auth_router",
]
