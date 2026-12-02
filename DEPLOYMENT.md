# ATLAS Enterprise AI — Production Deployment Guide

This guide covers deploying **ATLAS Enterprise AI** across **Supabase** (Database, pgvector, Storage, Auth), **Render** (FastAPI Docker Backend), and **Vercel** (Next.js App Router Frontend).

---

## 1. Supabase Configuration

1. **Database & pgvector**:
   - Ensure the `vector` (`pgvector`) extension is enabled in Supabase Dashboard → Database → Extensions.
   - Apply all SQL migrations in `backend/migrations/`:
     ```bash
     cd backend
     python scripts/apply_migrations.py
     ```
     Migrations applied:
     - `001_initial_schema.sql` (all 7 tables, `VECTOR(768)`, IVFFlat index, RLS policies, triggers)
     - `002_document_content_hash.sql` (`content_hash` duplicate-upload prevention)
     - `003_match_document_chunks_rpc.sql` (`match_document_chunks` RPC with user & `indexed` filtering)
2. **Private Storage Bucket**:
   - Confirm bucket `atlas-documents` exists with **Public = OFF** (`public: false`).
3. **Authentication Redirects**:
   - In Supabase Dashboard → Authentication → URL Configuration:
     - Set **Site URL** to your production Vercel URL: `https://<your-app>.vercel.app`
     - Add **Redirect URLs**:
       - `https://<your-app>.vercel.app/auth/callback`
       - `http://localhost:3000/auth/callback` (for local development)

---

## 2. Backend Deployment on Render (Docker)

1. Push your repository to GitHub (`.env` files are excluded via `.gitignore` and `.dockerignore`).
2. Create a **Blueprint** or **Web Service** on Render using `render.yaml` (or point directly to `backend/Dockerfile`):
   - **Root Directory**: `backend`
   - **Runtime**: `Docker`
   - **Health Check Path**: `/health`
   - Render automatically injects `PORT`; `backend/Dockerfile` binds to `0.0.0.0:$PORT`.
3. Configure **Environment Variables** in Render Dashboard:
   - **Required secrets**:
     - `SUPABASE_URL`
     - `SUPABASE_ANON_KEY`
     - `SUPABASE_SERVICE_ROLE_KEY`
     - `SUPABASE_DB_URL`
     - `GEMINI_API_KEY`
     - `SECRET_KEY` (auto-generated via `render.yaml` or 32+ random characters)
   - **Required routing**:
     - `FRONTEND_URL=https://<your-app>.vercel.app` (supports comma-separated allowlist for preview domains)
   - **AI & RAG defaults** (pre-populated in `render.yaml`):
     - `GEMINI_MODEL=gemini-2.5-flash`
     - `GEMINI_EMBEDDING_MODEL=models/gemini-embedding-001`
     - `EMBEDDING_DIMENSION=768`
     - `RIUS_DISABLED=true`
4. Verify after Render deploy:
   - `GET https://<your-api>.onrender.com/health` → `200 {"status": "ok", ...}`
   - `GET https://<your-api>.onrender.com/api/health/ready` → `200 {"status": "ready", "database": "connected"}`
   - `GET https://<your-api>.onrender.com/api/docs` → Swagger OpenAPI UI loads

---

## 3. Frontend Deployment on Vercel (Next.js)

1. Import the repository in Vercel and set **Root Directory** to `frontend`.
2. `frontend/vercel.json` configures:
   - `installCommand`: `npm install --legacy-peer-deps`
   - `buildCommand`: `npm run build`
   - `outputDirectory`: `.next`
3. Configure **Environment Variables** in Vercel Project Settings (public keys only — never add `SUPABASE_SERVICE_ROLE_KEY` or `GEMINI_API_KEY`):
   - `NEXT_PUBLIC_SUPABASE_URL` = your Supabase project URL
   - `NEXT_PUBLIC_SUPABASE_ANON_KEY` = your Supabase public anon key
   - `NEXT_PUBLIC_API_URL` = `https://<your-api>.onrender.com`
4. Deploy and verify:
   - Visit `https://<your-app>.vercel.app/auth/login`, sign up or sign in, and confirm redirect to `/overview`.
   - Confirm **System Status** shows **FastAPI Backend: Connected** and **Supabase PostgreSQL: Ready**.
   - Test uploading a small `.txt` / `.docx` / `.pdf` in `/documents` and querying it in `/chat`.

---

## 4. Local Docker Compose Verification

```bash
docker compose build
docker compose up -d
curl -fsS http://localhost:8000/health
curl -fsS http://localhost:8000/api/health/ready
```
