-- AI EVO storage schema for Supabase (PostgreSQL).
-- Run this in the Supabase SQL editor to provision central storage.
-- Tables: evo_memories, evo_corrections, evo_skills, evo_state.

-- -------------------------------------------------------- memories
create table if not exists public.evo_memories (
    id          text primary key,
    text        text not null,
    kind        text not null default 'observation',
    source      text not null default 'user',
    tags        text not null default '[]',
    metadata    text not null default '{}',
    created_at  numeric not null default (extract(epoch from now()))
);

-- Text search index (English + simple tokenisation; add pg_trgm for Arabic
-- similarity at larger scale).
create index if not exists evo_memories_kind_idx on public.evo_memories (kind);
create index if not exists evo_memories_created_idx on public.evo_memories (created_at desc);

-- -------------------------------------------------------- corrections
create table if not exists public.evo_corrections (
    id          text primary key,
    original    text not null,
    corrected   text not null,
    reason      text not null default '',
    created_at  numeric not null default (extract(epoch from now()))
);
create index if not exists evo_corrections_created_idx on public.evo_corrections (created_at desc);

-- -------------------------------------------------------- skills
create table if not exists public.evo_skills (
    id          text primary key,
    trigger     text not null,
    response    text not null,
    learned_at  numeric not null default (extract(epoch from now())),
    source      text not null default 'evolved'
);

-- -------------------------------------------------------- state (single row)
create table if not exists public.evo_state (
    key   text primary key,
    value text not null
);

-- -------------------------------------------------------- commands (device queue)
create table if not exists public.evo_commands (
    id             text primary key,
    device_id      text not null,
    type           text not null,
    payload        text not null default '{}',
    status         text not null default 'pending',
    result         text not null default '',
    created_at     numeric not null default (extract(epoch from now())),
    acknowledged_at numeric
);
create index if not exists evo_commands_device_idx on public.evo_commands (device_id, status);
create index if not exists evo_commands_created_idx on public.evo_commands (created_at desc);

-- -------------------------------------------------------- devices registry
create table if not exists public.evo_devices (
    device_id     text primary key,
    name          text not null default '',
    platform      text not null default 'unknown',
    last_seen     numeric not null default (extract(epoch from now())),
    registered_at numeric not null default (extract(epoch from now())),
    status        text not null default 'offline'
);
create index if not exists evo_devices_last_seen_idx on public.evo_devices (last_seen desc);

-- -------------------------------------------------------- row level security
-- The service key is used by the core; enable RLS but grant access to the
-- service role so the backend can read/write. Anonymous access stays off.
alter table public.evo_memories      enable row level security;
alter table public.evo_corrections   enable row level security;
alter table public.evo_skills        enable row level security;
alter table public.evo_state         enable row level security;
alter table public.evo_commands      enable row level security;
alter table public.evo_devices       enable row level security;

-- Service role bypasses RLS (used by the core's service key).
-- No anon/public policies are created.
