-- ============================================================
-- ATLAS Enterprise AI — Supabase Migration 003
-- Vector similarity search RPC enforcing user ownership & indexed status.
-- ============================================================

CREATE OR REPLACE FUNCTION match_document_chunks(
    query_embedding VECTOR(768),
    match_user_id UUID,
    match_threshold DOUBLE PRECISION DEFAULT 0.70,
    match_count INTEGER DEFAULT 5,
    filter_document_ids UUID[] DEFAULT NULL
)
RETURNS TABLE (
    id UUID,
    document_id UUID,
    chunk_index INTEGER,
    content TEXT,
    metadata JSONB,
    file_name TEXT,
    similarity DOUBLE PRECISION
)
LANGUAGE plpgsql
VOLATILE
AS $$
BEGIN
    -- Ensure high recall on IVFFlat index even when chunk table is small
    PERFORM set_config('ivfflat.probes', '20', true);

    RETURN QUERY
    SELECT
        dc.id,
        dc.document_id,
        dc.chunk_index,
        dc.content,
        dc.metadata,
        d.file_name,
        (1 - (dc.embedding <=> query_embedding))::DOUBLE PRECISION AS similarity
    FROM document_chunks dc
    INNER JOIN documents d
        ON d.id = dc.document_id
    WHERE dc.user_id = match_user_id
      AND d.user_id = match_user_id
      AND d.status = 'indexed'
      AND (1 - (dc.embedding <=> query_embedding)) >= match_threshold
      AND (
          filter_document_ids IS NULL
          OR dc.document_id = ANY(filter_document_ids)
      )
    ORDER BY similarity DESC
    LIMIT match_count;
END;
$$;
