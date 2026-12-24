-- Idempotent: applied on first database start and again by every ingest run.
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS chunks (
    path        text    NOT NULL,        -- file inside docs/
    chunk_index int     NOT NULL,        -- position inside that file
    url         text    NOT NULL,        -- nextjs.org page + #anchor
    heading     text    NOT NULL,        -- "App Router > Page > Section"
    anchors     text[]  NOT NULL,        -- this section and its parents
    content     text    NOT NULL,
    hash        text    NOT NULL,        -- unchanged hash = no re-embedding
    embedding   vector(384) NOT NULL,
    tsv         tsvector GENERATED ALWAYS AS
                (to_tsvector('english', heading || ' ' || content)) STORED,
    PRIMARY KEY (path, chunk_index)      -- this is what prevents duplicates
);

CREATE INDEX IF NOT EXISTS chunks_tsv ON chunks USING gin (tsv);
-- ponytail: no vector index, exact search is fast for a few thousand rows and
-- keeps evals deterministic. Add HNSW if the table grows by orders of magnitude.
