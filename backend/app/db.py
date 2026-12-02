"""
ATLAS Enterprise AI — Supabase database client
Provides async and service-role Supabase clients.
"""

from __future__ import annotations

from functools import lru_cache

from supabase import AsyncClient, create_async_client, create_client, Client

from app.config import get_settings
from app.observability import get_logger

logger = get_logger(__name__)


@lru_cache(maxsize=1)
def get_supabase_service_client() -> Client:
    """
    Synchronous Supabase client using the service-role key.
    Use ONLY on the server side — never expose to the browser.
    """
    settings = get_settings()
    client = create_client(
        settings.supabase_url,
        settings.supabase_service_role_key,
    )
    logger.info("supabase_service_client_ready")
    return client


async def get_supabase_async_client() -> AsyncClient:
    """Async Supabase client using the service-role key."""
    settings = get_settings()
    client = await create_async_client(
        settings.supabase_url,
        settings.supabase_service_role_key,
    )
    return client
