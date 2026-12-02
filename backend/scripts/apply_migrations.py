"""
ATLAS Enterprise AI — Database Migration Runner
Tracks applied SQL migrations in `schema_migrations` and applies pending ones.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from dotenv import load_dotenv

backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))
load_dotenv(dotenv_path=backend_dir / ".env")

from app.vector import _get_conn  # noqa: E402


async def apply_all() -> None:
    migrations_dir = backend_dir / "migrations"
    files = sorted(migrations_dir.glob("*.sql"))
    conn = await _get_conn()
    try:
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                filename   TEXT PRIMARY KEY,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            """
        )

        applied_rows = await conn.fetch("SELECT filename FROM schema_migrations;")
        applied = {r["filename"] for r in applied_rows}

        # Bootstrap baseline if 001 was already executed manually earlier
        if "001_initial_schema.sql" not in applied:
            has_profiles = await conn.fetchval(
                "SELECT EXISTS (SELECT 1 FROM information_schema.tables WHERE table_schema='public' AND table_name='profiles');"
            )
            if has_profiles:
                await conn.execute(
                    "INSERT INTO schema_migrations (filename) VALUES ('001_initial_schema.sql') ON CONFLICT DO NOTHING;"
                )
                applied.add("001_initial_schema.sql")
                print("[SKIP] 001_initial_schema.sql (already present; recorded)")

        for path in files:
            if path.name in applied:
                print(f"[SKIP] {path.name}")
                continue
            sql = path.read_text(encoding="utf-8")
            await conn.execute(sql)
            await conn.execute(
                "INSERT INTO schema_migrations (filename) VALUES ($1);",
                path.name,
            )
            print(f"[OK] Applied {path.name}")
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(apply_all())
