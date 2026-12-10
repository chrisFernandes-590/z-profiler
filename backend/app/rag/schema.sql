CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS public.z_profiler_rag_jobs (
    owner_id text NOT NULL,
    file_id uuid NOT NULL,
    index_version integer NOT NULL,
    checksum_sha256 text NOT NULL,
    state text NOT NULL DEFAULT 'queued'
        CHECK (state IN ('queued', 'processing', 'ready', 'partial', 'unavailable')),
    attempts integer NOT NULL DEFAULT 0,
    available_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    claim_token uuid,
    PRIMARY KEY (owner_id, file_id, index_version),
    FOREIGN KEY (owner_id, file_id) REFERENCES public.z_profiler_files (owner_id, id)
        ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS z_profiler_rag_jobs_pending_idx
    ON public.z_profiler_rag_jobs (index_version, available_at)
    WHERE state IN ('queued', 'processing');

CREATE TABLE IF NOT EXISTS public.z_profiler_rag_passages (
    owner_id text NOT NULL,
    file_id uuid NOT NULL,
    index_version integer NOT NULL,
    position integer NOT NULL,
    location text NOT NULL,
    passage text NOT NULL,
    embedding vector(384) NOT NULL,
    terms tsvector GENERATED ALWAYS AS (to_tsvector('simple', passage)) STORED,
    PRIMARY KEY (owner_id, file_id, index_version, position),
    FOREIGN KEY (owner_id, file_id, index_version)
        REFERENCES public.z_profiler_rag_jobs (owner_id, file_id, index_version)
        ON DELETE CASCADE
);
