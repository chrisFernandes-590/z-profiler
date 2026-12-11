CREATE TABLE IF NOT EXISTS public.z_profiler_chats (
    owner_id text NOT NULL,
    id uuid NOT NULL,
    title text NOT NULL DEFAULT '',
    updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_turn bigint NOT NULL DEFAULT 0,
    summary text NOT NULL DEFAULT '',
    summary_through bigint NOT NULL DEFAULT 0,
    active_attempt uuid,
    active_until timestamptz,
    PRIMARY KEY (owner_id, id),
    CHECK (summary_through BETWEEN 0 AND last_turn),
    CHECK (char_length(summary) <= 2400),
    CHECK ((active_attempt IS NULL) = (active_until IS NULL))
);

CREATE INDEX IF NOT EXISTS z_profiler_chats_recent_idx
    ON public.z_profiler_chats (owner_id, updated_at DESC, id DESC)
    WHERE last_turn > 0;

CREATE TABLE IF NOT EXISTS public.z_profiler_chat_turns (
    owner_id text NOT NULL,
    chat_id uuid NOT NULL,
    turn_no bigint NOT NULL CHECK (turn_no > 0),
    turn_id uuid NOT NULL,
    question text NOT NULL CHECK (char_length(question) BETWEEN 1 AND 2000),
    answer text NOT NULL,
    memory_command boolean NOT NULL DEFAULT false,
    PRIMARY KEY (owner_id, chat_id, turn_no),
    UNIQUE (owner_id, chat_id, turn_id),
    FOREIGN KEY (owner_id, chat_id) REFERENCES public.z_profiler_chats (owner_id, id)
        ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS public.z_profiler_memories (
    owner_id text NOT NULL,
    id uuid NOT NULL,
    content text NOT NULL CHECK (char_length(content) BETWEEN 1 AND 500),
    source_chat_id uuid NOT NULL,
    source_turn_id uuid NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (owner_id, id),
    FOREIGN KEY (owner_id, source_chat_id, source_turn_id)
        REFERENCES public.z_profiler_chat_turns (owner_id, chat_id, turn_id)
        ON DELETE CASCADE
);

ALTER TABLE public.z_profiler_chat_turns
    ADD COLUMN IF NOT EXISTS web_citations jsonb NOT NULL DEFAULT '[]'::jsonb;

ALTER TABLE public.z_profiler_chat_turns
    ADD COLUMN IF NOT EXISTS artifact_refs jsonb NOT NULL DEFAULT '{}'::jsonb;

CREATE UNIQUE INDEX IF NOT EXISTS z_profiler_memories_content_idx
    ON public.z_profiler_memories (owner_id, lower(content));

CREATE INDEX IF NOT EXISTS z_profiler_memories_search_idx
    ON public.z_profiler_memories USING gin (to_tsvector('english', content));
