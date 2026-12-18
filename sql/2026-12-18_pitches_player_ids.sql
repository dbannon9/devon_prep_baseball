-- Link pitches to players: batter/pitcher on every event (handles mid-PA pitching
-- changes) and runner ids instead of GC names. Ids are only filled for Devon players;
-- bases_before/bases_after keep base occupancy for both teams ('1-3', '---', ...).

alter table public.pitches
    drop column runner_1b_before, drop column runner_2b_before, drop column runner_3b_before,
    drop column runner_1b_after,  drop column runner_2b_after,  drop column runner_3b_after,
    add column batter_id           bigint references public.players(id),
    add column pitcher_id          bigint references public.players(id),
    add column runner_1b_before_id bigint references public.players(id),
    add column runner_2b_before_id bigint references public.players(id),
    add column runner_3b_before_id bigint references public.players(id),
    add column runner_1b_after_id  bigint references public.players(id),
    add column runner_2b_after_id  bigint references public.players(id),
    add column runner_3b_after_id  bigint references public.players(id),
    add column bases_before text check (bases_before ~ '^[1-][2-][3-]$'),
    add column bases_after  text check (bases_after  ~ '^[1-][2-][3-]$');

create index pitches_batter_id_idx  on public.pitches (batter_id);
create index pitches_pitcher_id_idx on public.pitches (pitcher_id);
