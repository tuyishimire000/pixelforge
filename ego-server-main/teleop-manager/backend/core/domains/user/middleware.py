"""Auth middleware: get_current_user and require_role dependencies."""
import hmac
import os
import time
from collections.abc import Callable

from fastapi import Depends, Header, HTTPException, Query, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.database import get_db
from core.domains.user.auth import decode_access_token
from core.models import User
from core.repository import UserRepo

_bearer_scheme = HTTPBearer()

# In-process TTL cache: {user_id: (User, expires_at)}
# Short TTL (30s) so role/active changes propagate quickly.
_USER_CACHE_TTL = 30
_user_cache: dict[str, tuple[User, float]] = {}


async def _resolve_user_from_token(token: str, db: AsyncSession) -> User:
    payload = decode_access_token(token)
    if payload is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")

    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token payload")

    now = time.monotonic()
    cached = _user_cache.get(user_id)
    if cached is not None:
        user, expires_at = cached
        if now < expires_at and user.is_active:
            return await db.merge(user, load=False)

    user = await UserRepo.get(db, user_id)
    if user is None or not user.is_active:
        _user_cache.pop(user_id, None)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found or inactive")

    _user_cache[user_id] = (user, now + _USER_CACHE_TTL)
    return user


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(_bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    return await _resolve_user_from_token(credentials.credentials, db)


async def get_current_user_from_header_or_query(
    authorization: str | None = Header(None, alias="Authorization"),
    access_token: str | None = Query(None, alias="access_token"),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Resolve user from Bearer header or access_token query param (e.g. for video src).

    Tries both tokens before failing so that HLS segment requests survive
    a stale Authorization header when the query-param token is still valid.
    """
    tokens: list[str] = []
    if authorization and authorization.startswith("Bearer "):
        header_token = authorization[7:].strip()
        if header_token:
            tokens.append(header_token)
    if access_token:
        query_token = access_token.strip()
        if query_token and query_token not in tokens:
            tokens.append(query_token)
    if not tokens:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing token (Authorization header or access_token query)",
        )
    last_exc: HTTPException | None = None
    for token in tokens:
        try:
            return await _resolve_user_from_token(token, db)
        except HTTPException as exc:
            last_exc = exc
    raise last_exc  # type: ignore[misc]


async def require_worker_secret(
    x_worker_secret: str = Header(..., alias="X-Worker-Secret"),
) -> None:
    """Validate the shared secret used by the aggregation worker.

    The worker sends `X-Worker-Secret: <token>` instead of a user JWT.
    The API checks it against the WORKER_API_SECRET env var.
    """
    expected = os.environ.get("WORKER_API_SECRET", "")
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Worker auth not configured (WORKER_API_SECRET not set)",
        )
    if not hmac.compare_digest(x_worker_secret, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid worker secret",
        )


async def get_current_session_id(
    credentials: HTTPAuthorizationCredentials = Depends(_bearer_scheme),
) -> str | None:
    """Extract the session ID (sid claim) from the JWT token."""
    payload = decode_access_token(credentials.credentials)
    if payload is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")
    return payload.get("sid")


def require_role(*roles: str) -> Callable:
    """Return a dependency that checks user has one of the specified roles."""
    async def _check_role(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{user.role}' not authorized. Required: {roles}",
            )
        return user
    return _check_role
