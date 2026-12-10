CREATE TABLE IF NOT EXISTS public.z_profiler_files (
    owner_id text NOT NULL,
    id uuid NOT NULL,
    filename text NOT NULL CHECK (char_length(filename) BETWEEN 1 AND 255),
    content_type text NOT NULL CHECK (char_length(content_type) BETWEEN 1 AND 255),
    size_bytes bigint NOT NULL CHECK (size_bytes >= 0),
    origin text NOT NULL CHECK (origin IN ('upload', 'agent')),
    object_key text NOT NULL UNIQUE,
    checksum_sha256 text NOT NULL CHECK (checksum_sha256 ~ '^[0-9a-f]{64}$'),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (owner_id, id)
);

CREATE INDEX IF NOT EXISTS z_profiler_files_owner_created_idx
    ON public.z_profiler_files (owner_id, created_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS z_profiler_files_upload_checksum_idx
    ON public.z_profiler_files (owner_id, checksum_sha256, created_at, id)
    WHERE origin = 'upload';

CREATE TABLE IF NOT EXISTS public.z_profiler_chat_artifacts (
    owner_id text NOT NULL,
    chat_id uuid NOT NULL,
    file_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (owner_id, chat_id, file_id),
    FOREIGN KEY (owner_id, file_id) REFERENCES public.z_profiler_files (owner_id, id)
        ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS z_profiler_chat_artifacts_created_idx
    ON public.z_profiler_chat_artifacts (owner_id, chat_id, created_at DESC, file_id DESC);

CREATE TABLE IF NOT EXISTS public.z_profiler_file_deletions (
    owner_id text NOT NULL,
    file_id uuid NOT NULL,
    object_key text NOT NULL UNIQUE,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (owner_id, file_id)
);
