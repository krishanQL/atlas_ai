-- ============================================================
-- ATLAS Enterprise AI — Supabase Migration 004
-- Replace IVFFlat(lists=100) with HNSW index for reliable recall
-- across small/medium tables and filtered document_ids queries.
-- ============================================================

DROP INDEX IF EXISTS idx_chunks_embedding;

CREATE INDEX IF NOT EXISTS idx_chunks_embedding ON document_chunks
    USING hnsw (embedding vector_cosine_ops);
