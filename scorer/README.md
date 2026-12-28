# Devon Prep Scorebook

Offline scorebook for iPhone and iPad. Plain HTML, CSS and JavaScript, with no build step.

- `js/engine.js`: baseball rules. A game is a list of events, replayed to get the score, bases and database rows.
- `js/store.js`, `js/sync.js`: saves on the device first, then sends when online.
- `js/opponents.js`: remembers opposing players who were given a name, from approved games and games on the device.
- `sw.js`: keeps the app available offline. **Bump `VERSION` in it with every change to this folder**, or devices keep the old version.

Submissions go through `supabase/functions/scorer`, which checks an access code and puts them in `scorer_submissions`.
A coach approves them on the Scorebook Approvals page, and only then are they written to the stats tables.

Never put real player names or access codes in this repo. It is public.

## DK bat sensor sessions

"Track DK swings" records who has the sensor, from when, and their bat length (`js/dk-view.js`).
Logs go to `dk_session_logs`. On the DK Session Tracking page, a coach uploads the DK file as downloaded, checks
the match (`app/dk_match.py`) and saves the swings.

## Run it locally

    python3 -m http.server 8123        # then open http://localhost:8123/scorer/

## Tests

    node --test tests/scorer/*.mjs
    python3 -m pytest tests

## Put it online (in this order)

1. Run `sql/2026-12-28_scorer.sql`, `sql/2026-12-28_scorer_any_team.sql`, `sql/2026-12-28_dk_session_logs.sql` and `sql/2026-12-28_scorer_opponents.sql`, in that order, on the Supabase project.
2. Deploy the `scorer` edge function with JWT verification off (it checks access codes itself).
3. In GitHub, Settings > Pages, deploy from `master`, folder `/ (root)`. The app is then at `/devon_prep_baseball/scorer/`.
4. Reboot the Streamlit app, open Scorebook Approvals and create a code (one works for every team; one per device is easier to turn off).
5. On each device, open the app in Safari, Share > Add to Home Screen, open it from the icon and enter the code while online.
