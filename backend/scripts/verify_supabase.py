"""
ATLAS Enterprise AI — Supabase Database & Storage Verification & Migration Script
Connects to Supabase, checks/applies database schema & pgvector, and verifies Storage.
"""

import asyncio
import os
import sys
from pathlib import Path
from dotenv import load_dotenv

# Ensure backend root is on sys.path
backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

# Load .env
env_path = backend_dir / ".env"
load_dotenv(dotenv_path=env_path)


def mask(val: str | None) -> str:
    if not val:
        return "[NOT SET]"
    if len(val) <= 8:
        return "****"
    return f"{val[:4]}...{val[-4:]}"


async def main():
    print("=" * 60)
    print("ATLAS Enterprise AI — Supabase Verification & Migration")
    print("=" * 60)

    supabase_url = os.getenv("SUPABASE_URL")
    supabase_service_role_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY")
    supabase_db_url = os.getenv("SUPABASE_DB_URL")
    gemini_api_key = os.getenv("GEMINI_API_KEY")
    embedding_dim = int(os.getenv("EMBEDDING_DIMENSION", "768"))

    print(f"SUPABASE_URL:              {supabase_url or '[NOT SET]'}")
    print(f"SUPABASE_SERVICE_ROLE_KEY: {mask(supabase_service_role_key)}")
    print(f"SUPABASE_DB_URL:           {mask(supabase_db_url)}")
    print(f"GEMINI_API_KEY:            {mask(gemini_api_key)}")
    print(f"EMBEDDING_DIMENSION:       {embedding_dim}")
    print("-" * 60)

    if not supabase_url or not supabase_service_role_key:
        print("[ERROR] SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY must be set in .env")
        sys.exit(1)

    # -------------------------------------------------------------
    # 1. Supabase Client Verification (REST API)
    # -------------------------------------------------------------
    print("\n[Step 1] Testing Supabase Client REST API connection...")
    try:
        from supabase import create_client
        client = create_client(supabase_url, supabase_service_role_key)
        print("  [OK] Supabase client initialized successfully.")
    except Exception as e:
        print(f"  [FAIL] Failed to initialize Supabase client: {e}")
        sys.exit(1)

    # -------------------------------------------------------------
    # 2. Supabase Storage Bucket Verification
    # -------------------------------------------------------------
    print("\n[Step 2] Testing Supabase Storage ('atlas-documents')...")
    bucket_name = "atlas-documents"
    try:
        buckets = client.storage.list_buckets()
        bucket_names = [b.name for b in buckets]
        print(f"  Existing buckets: {bucket_names or 'None'}")
        
        if bucket_name not in bucket_names:
            print(f"  Bucket '{bucket_name}' not found. Creating private bucket...")
            client.storage.create_bucket(bucket_name, options={"public": False})
            print(f"  [OK] Created private bucket: '{bucket_name}'")
        else:
            print(f"  [OK] Bucket '{bucket_name}' already exists.")

        # Test upload, download, and delete
        test_path = "system_check/test.txt"
        test_content = b"ATLAS Enterprise AI Storage Connectivity Test"
        print("  Testing file upload to private bucket...")
        client.storage.from_(bucket_name).upload(
            test_path,
            test_content,
            file_options={"content-type": "text/plain", "upsert": "true"}
        )
        print("  [OK] Upload succeeded.")

        print("  Testing file download from private bucket...")
        downloaded = client.storage.from_(bucket_name).download(test_path)
        if downloaded == test_content:
            print("  [OK] Downloaded content matches uploaded payload.")
        else:
            print("  [WARN] Downloaded payload content differs.")

        print("  Cleaning up test file...")
        client.storage.from_(bucket_name).remove([test_path])
        print("  [OK] Test file removed. Storage is fully functional.")
    except Exception as e:
        print(f"  [FAIL] Storage verification failed: {e}")
        # Note: Do not abort yet, test database as well

    # -------------------------------------------------------------
    # 3. Direct PostgreSQL Connection & Migration Application
    # -------------------------------------------------------------
    print("\n[Step 3] Testing PostgreSQL connection & applying schema...")
    if not supabase_db_url:
        print("  [WARN] SUPABASE_DB_URL not set. Skipping direct SQL migration.")
        return

    import asyncpg
    import re

    migration_file = backend_dir / "migrations" / "001_initial_schema.sql"
    if not migration_file.exists():
        print(f"  [FAIL] Migration file not found at {migration_file}")
        sys.exit(1)

    migration_sql = migration_file.read_text(encoding="utf-8")

    # Connect to PostgreSQL via asyncpg
    print("  Connecting to database via asyncpg...")
    conn = None
    
    # Parse DB URL components to avoid URL-decoding issues with special characters in passwords
    url_match = re.match(r"^postgres(?:ql)?://([^:]+):(.*)@([^:/]+)(?::(\d+))?/(.+)$", supabase_db_url.strip())
    
    if url_match:
        db_user, db_pass, db_host, db_port, db_name = url_match.groups()
        # Clean query parameters if present in db_name
        if "?" in db_name:
            db_name = db_name.split("?")[0]
        db_port = int(db_port) if db_port else 5432
        print(f"  Parsed connection target: host={db_host}, port={db_port}, user={db_user}, db={db_name}")
        try:
            conn = await asyncpg.connect(
                user=db_user,
                password=db_pass,
                host=db_host,
                port=db_port,
                database=db_name,
                ssl="require"
            )
            print("  [OK] Connected to PostgreSQL with explicit credentials and SSL.")
        except Exception as e:
            print(f"  Connection with ssl='require' failed ({e}), trying without explicit ssl...")
            try:
                conn = await asyncpg.connect(
                    user=db_user,
                    password=db_pass,
                    host=db_host,
                    port=db_port,
                    database=db_name
                )
                print("  [OK] Connected to PostgreSQL without explicit ssl parameter.")
            except Exception as e2:
                print(f"  [FAIL] Explicit credentials connection failed: {e2}")

    if conn is None:
        try:
            conn = await asyncpg.connect(supabase_db_url, ssl="require")
            print("  [OK] Connected via direct DSN with SSL.")
        except Exception as e:
            try:
                conn = await asyncpg.connect(supabase_db_url)
                print("  [OK] Connected via direct DSN without SSL.")
            except Exception as e2:
                print(f"  [FAIL] Database connection failed: {e2}")
                sys.exit(1)

    try:
        # Check pgvector extension
        print("\n[Step 4] Checking 'vector' extension...")
        row = await conn.fetchrow("SELECT extname, extversion FROM pg_extension WHERE extname = 'vector';")
        if row:
            print(f"  [OK] 'vector' extension is enabled (version: {row['extversion']}).")
        else:
            print("  'vector' extension not yet created. Enabling now...")
            await conn.execute("CREATE EXTENSION IF NOT EXISTS vector;")
            print("  [OK] 'vector' extension enabled.")

        # Check existing tables
        existing_tables = await conn.fetch(
            """
            SELECT table_name 
            FROM information_schema.tables 
            WHERE table_schema = 'public';
            """
        )
        existing_table_names = {r["table_name"] for r in existing_tables}
        print(f"  Existing public tables: {sorted(list(existing_table_names))}")

        required_tables = [
            "profiles",
            "documents",
            "document_chunks",
            "chat_messages",
            "approvals",
            "feedback",
            "audit_events",
        ]

        missing_tables = [t for t in required_tables if t not in existing_table_names]

        if missing_tables:
            print(f"  Missing tables detected: {missing_tables}")
            print(f"  Applying migration script: {migration_file.name} ...")
            # Execute migration SQL
            await conn.execute(migration_sql)
            print("  [OK] Migration applied successfully.")
        else:
            print("  All required tables exist. Ensuring updated_at triggers & policies are in place...")
            await conn.execute(migration_sql)
            print("  [OK] Schema is up to date.")

        # Check vector column dimension
        print("\n[Step 5] Validating document_chunks.embedding vector dimension...")
        col_info = await conn.fetchrow(
            """
            SELECT atttypmod 
            FROM pg_attribute 
            WHERE attrelid = 'public.document_chunks'::regclass 
              AND attname = 'embedding';
            """
        )
        if col_info and col_info["atttypmod"] is not None:
            actual_dim = col_info["atttypmod"]
            print(f"  document_chunks.embedding dimension: {actual_dim}")
            if actual_dim == embedding_dim:
                print(f"  [OK] Vector dimension matches EMBEDDING_DIMENSION ({embedding_dim}).")
            else:
                print(f"  [WARN] Vector dimension is {actual_dim}, but EMBEDDING_DIMENSION is {embedding_dim}!")
        else:
            print("  [INFO] Vector dimension check completed.")

        # Check RLS status
        print("\n[Step 6] Checking Row Level Security (RLS) on tables...")
        rls_rows = await conn.fetch(
            """
            SELECT tablename, rowsecurity 
            FROM pg_tables 
            WHERE schemaname = 'public' 
              AND tablename = ANY($1);
            """,
            required_tables,
        )
        for r in rls_rows:
            status = "ENABLED" if r["rowsecurity"] else "DISABLED"
            print(f"  - Table '{r['tablename']}': RLS {status}")

    finally:
        await conn.close()
        print("\n[Database connection closed]")

    print("\n" + "=" * 60)
    print("SUPABASE VERIFICATION & MIGRATION COMPLETE")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
