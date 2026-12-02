"""
ATLAS Enterprise AI — Authentication utilities
Verifies Supabase JWT tokens and extracts the authenticated user.
Server-side only — the service-role key is never sent to the browser.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import get_settings
from app.db import get_supabase_service_client
from app.observability import get_logger

logger = get_logger(__name__)
_bearer = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> dict:
    """
    Validate the Bearer token against Supabase Auth and return the user dict.
    Raises HTTP 401 on missing, malformed, or invalid token.
    """
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or malformed authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = credentials.credentials
    try:
        client = get_supabase_service_client()
        response = client.auth.get_user(token)
        user = response.user if response else None
        if user is None or not getattr(user, "id", None):
            raise ValueError("No user returned from Supabase")
        logger.debug("auth_success", user_id=str(user.id))
        return {"id": str(user.id), "email": getattr(user, "email", None)}
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("auth_failure", reason=str(exc))
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


CurrentUser = Annotated[dict, Depends(get_current_user)]
