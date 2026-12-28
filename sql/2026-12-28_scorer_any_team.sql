-- One access code works for every team; the scorer picks the team per game.

-- Codes no longer belong to a level. The column stays for codes already made.
alter table public.scorer_codes alter column level drop not null;

-- Let a game be resent after its device gets a new code. Game ids are random,
-- so a device can't touch a game it didn't score.
create or replace function public.scorer_submit(
    p_client_id uuid, p_code_id bigint, p_scorer_name text,
    p_revision integer, p_is_final boolean, p_document jsonb, p_rows jsonb
) returns integer
language plpgsql set search_path = '' as $$
declare stored integer;
begin
    insert into public.scorer_submissions as s
        (client_id, code_id, scorer_name, revision, is_final, document, rows)
    values (p_client_id, p_code_id, p_scorer_name, p_revision, p_is_final, p_document, p_rows)
    on conflict (client_id) do update
        set code_id = excluded.code_id, scorer_name = excluded.scorer_name, revision = excluded.revision,
            is_final = excluded.is_final, document = excluded.document, rows = excluded.rows,
            updated_at = now(), rejected_at = null
        where s.revision < excluded.revision;
    select revision into stored from public.scorer_submissions where client_id = p_client_id;
    return stored;
end $$;
