-- Marks which games are against conference opponents, for the conference presets on the stats pages.
-- The trigger fills it in for every new game, whether it comes from the scorer app or GC Data Load.
-- To make an exception (say, a playoff game), change is_in_conference on that game; the trigger only fills blanks.

alter table public.games add column is_in_conference boolean;

create function public.set_game_conference() returns trigger
language plpgsql set search_path = '' as $$
begin
    if new.is_in_conference is null then
        -- Opponent names vary ("Father Judge Varsity Crusaders"), so look for the school anywhere in the name
        new.is_in_conference := coalesce(new.opponent_name ~*
            '\m(Carroll|Bonner|Lansdale Catholic|Roman Catholic|Archbishop Ryan|O.?Hara|Wood|Conwell.Egan|Neumann.Goretti|Judge)\M', false);
    end if;
    return new;
end $$;

create trigger set_game_conference before insert or update on public.games
    for each row execute function public.set_game_conference();

update public.games set is_in_conference = null;      -- runs the trigger on every existing game

alter table public.games alter column is_in_conference set not null;
