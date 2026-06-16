ALTER TABLE chunks
ADD COLUMN IF NOT EXISTS search_tsv tsvector;

CREATE INDEX IF NOT EXISTS idx_chunks_search_tsv
ON chunks USING GIN (search_tsv);

UPDATE chunks c
SET search_tsv =
    setweight(to_tsvector('simple', coalesce(d.title, '')), 'A') ||
    setweight(to_tsvector('simple', coalesce(c.section_title, '')), 'A') ||
    setweight(to_tsvector('simple', coalesce(d.category, '')), 'B') ||
    setweight(to_tsvector('simple', coalesce(c.content, '')), 'C')
FROM document_versions dv
JOIN documents d ON d.id = dv.document_id
WHERE c.document_version_id = dv.id
  AND c.search_tsv IS NULL;