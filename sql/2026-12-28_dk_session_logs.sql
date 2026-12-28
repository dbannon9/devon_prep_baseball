-- Hitter logs for the DK bat sensor: who had it, from when, with what bat.
-- Run after 2026-12-28_scorer.sql (uses its team codes).
--
-- Flow: device -> scorer edge function -> dk_session_logs
--       -> a coach uploads the DK file on the DK Session Tracking page and checks the match -> swings

create table public.dk_session_logs (
    client_id     uuid primary key,
    code_id       bigint not null references public.scorer_codes(id),
    recorded_by   text,
    revision      integer not null,
    is_final      boolean not null default false,
    session_date  date not null,
    ended_at      timestamptz,
    turns         jsonb not null,           -- [{at, player_id, name, bat_length}], in the order they happened
    created_at    timestamptz not null default now(),
    updated_at    timestamptz not null default now(),
    matched_at    timestamptz,
    matched_by    text
);

create index dk_session_logs_code_id_idx on public.dk_session_logs (code_id);

-- RLS on with no policies, like every other table: only the secret key gets in.
alter table public.dk_session_logs enable row level security;

-- Store a log. Same rules as scorer_submit: older revisions never overwrite
-- newer ones, and a code can't touch another code's log.
create function public.dk_log_submit(
    p_client_id uuid, p_code_id bigint, p_recorded_by text, p_revision integer,
    p_is_final boolean, p_session_date date, p_ended_at timestamptz, p_turns jsonb
) returns integer
language plpgsql set search_path = '' as $$
declare stored integer;
begin
    insert into public.dk_session_logs as s
        (client_id, code_id, recorded_by, revision, is_final, session_date, ended_at, turns)
    values (p_client_id, p_code_id, p_recorded_by, p_revision, p_is_final, p_session_date, p_ended_at, p_turns)
    on conflict (client_id) do update
        set recorded_by = excluded.recorded_by, revision = excluded.revision, is_final = excluded.is_final,
            session_date = excluded.session_date, ended_at = excluded.ended_at, turns = excluded.turns, updated_at = now()
        where s.revision < excluded.revision and s.code_id = excluded.code_id;
    select revision into stored from public.dk_session_logs
        where client_id = p_client_id and code_id = p_code_id;
    return stored;   -- null when the log belongs to another code
end $$;

-- Save checked swings and mark the log as matched, all or nothing. Saving the
-- same swings again updates them.
create function public.dk_log_save_swings(p_client_id uuid, p_swings jsonb, p_matched_by text) returns integer
language plpgsql set search_path = '' as $$
declare saved integer;
begin
    update public.dk_session_logs set matched_at = now(), matched_by = p_matched_by where client_id = p_client_id;
    if not found then raise exception 'Session log not found'; end if;

    insert into public.swings as s
    select * from jsonb_populate_recordset(null::public.swings, p_swings)
    on conflict (uuid) do update set player_id = excluded.player_id, bat_length = excluded.bat_length;
    get diagnostics saved = row_count;
    return saved;
end $$;

-- New functions are callable by everyone by default; only the secret key should reach these.
revoke execute on function public.dk_log_submit(uuid, bigint, text, integer, boolean, date, timestamptz, jsonb) from public, anon, authenticated;
revoke execute on function public.dk_log_save_swings(uuid, jsonb, text) from public, anon, authenticated;
grant execute on function public.dk_log_submit(uuid, bigint, text, integer, boolean, date, timestamptz, jsonb) to service_role;
grant execute on function public.dk_log_save_swings(uuid, jsonb, text) to service_role;
