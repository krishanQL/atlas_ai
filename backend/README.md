# ============================================================
# ATLAS Enterprise AI — Backend README
# ============================================================

## Setup

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
# Edit .env with your credentials
```

## Running locally

```bash
uvicorn app.main:app --reload --port 8000
```

## Running tests

```bash
pytest -v
```

## API Documentation

After starting the server:
- Swagger UI: http://localhost:8000/api/docs
- ReDoc: http://localhost:8000/api/redoc
- OpenAPI JSON: http://localhost:8000/api/openapi.json

## Deployment (Render)

1. Create a new **Web Service** on Render.
2. Set **Environment** to **Docker**.
3. Add all required environment variables from `.env.example`.
4. Set **Health Check Path** to `/health`.
5. The `Dockerfile` handles build and startup.

## Database Migration

Run `migrations/001_initial_schema.sql` in the Supabase SQL Editor.

Required before first use:
1. Enable the **pgvector** extension in Supabase dashboard.
2. Run the migration SQL.
3. Create the `atlas-documents` Storage bucket (private).

## Environment Variables

See [.env.example](.env.example) for the full reference.

**Required:**
- `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, `SUPABASE_DB_URL`
- `GEMINI_API_KEY`
- `SECRET_KEY` (minimum 32 characters)

**Optional:**
- `RIUS_API_KEY`, `RIUS_DISABLED` (observability)
- All RAG tuning parameters have documented defaults
