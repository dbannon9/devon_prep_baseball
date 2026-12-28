-- Opposing players a scorer has named, so the app can offer them next time.
-- Read from approved games only, so nothing a coach hasn't seen is shared.
-- Each name keeps what its latest game says, since numbers change.
create function public.scorer_opponents() returns jsonb
language sql stable set search_path = '' as $$
    with seen as (
        select s.client_id as game, g->>'opponent_name' as team, g->>'level' as level, g->>'date' as date,
               coalesce((g->>'game_number')::int, 1) as game_number,
               o->>'name' as name, o->>'num' as num, o->>'bats' as bats, o->>'throws' as throws
        from public.scorer_submissions s
        cross join lateral (select s.rows->'game' as g) game
        cross join lateral jsonb_array_elements(coalesce(s.rows->'opponents', '[]')) o
        where s.approved_revision = s.revision
          and (g->>'date')::date > current_date - interval '4 years'   -- nobody is on a team longer than that
    ), ranked as (
        select *, rank() over (partition by lower(team), lower(name) order by date desc, game_number desc) as newest from seen
    )
    select coalesce(jsonb_agg(to_jsonb(ranked) - 'newest'), '[]') from ranked where newest = 1;
$$;
revoke execute on function public.scorer_opponents() from public, anon, authenticated;
grant execute on function public.scorer_opponents() to service_role;
