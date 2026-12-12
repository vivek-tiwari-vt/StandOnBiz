begin;

create table public.sessions (
    id text primary key,
    data jsonb not null,
    updated_at timestamptz not null default now()
);
alter table public.sessions enable row level security;
revoke all on public.sessions from public, anon, authenticated;
grant select, insert, update on public.sessions to service_role;

commit;
