-- ============================================================
-- ATLAS Enterprise AI — Supabase Migration 002
-- Adds content_hash column on documents to prevent duplicate ingestion.
-- ============================================================

ALTER TABLE documents
    ADD COLUMN IF NOT EXISTS content_hash TEXT;

CREATE INDEX IF NOT EXISTS idx_documents_user_content_hash
    ON documents(user_id, content_hash)
    WHERE content_hash IS NOT NULL;
