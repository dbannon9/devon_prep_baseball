#%% Imports

import sys
from pathlib import Path

import pandas as pd
import streamlit as st
from st_supabase_connection import SupabaseConnection
from auth_utils import require_user, STAFF

# gc_parser.py lives in app/, one level up from this page
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import gc_parser as gcp

#%% Connect to Supabase
db = st.connection("supabase", type=SupabaseConnection)

#%% Check login and user type
current_user = require_user(db, STAFF)

#%% Data Retrieval

def fetch_rows(table_name, columns="*"):
    return db.client.table(table_name).select(columns).execute().data or []

players = fetch_rows('players', ', '.join(['id', 'first_name', 'last_name', 'roster', 'bats', 'throws'] + gcp.GC_NAME_COLS))
games = pd.DataFrame(fetch_rows('games'))

#%% Inputs

devon_teams = ['Varsity', 'Junior Varsity', 'Freshman']

st.title("GameChanger Play-by-Play Load")
st.caption("Paste or upload the play-by-play text from GameChanger. Nothing is saved until you press Save Game.")

txtfile = st.file_uploader("Dump GC Text File Here", type=['txt'], accept_multiple_files=False)
pasted = st.text_area("...or paste the play-by-play here", height=150)

raw_text = txtfile.getvalue().decode("utf-8", errors="replace") if txtfile is not None else pasted
if not raw_text.strip():
    st.stop()

# --- Edits live in our own session_state stores, not in the editor widgets ---
# A st.data_editor resets its edits whenever the table it's given changes, and
# every edit here changes some table (a new pitcher shows up in the handedness
# list, linked names change, ...). So each editor writes its edits into a dict
# keyed by a stable row id, and every table is rebuilt from those dicts.
import hashlib

text_id = hashlib.md5(raw_text.encode()).hexdigest()
if st.session_state.get('gc_text_id') != text_id:   # new file: start fresh
    st.session_state['gc_text_id'] = text_id
    for k in ('pitcher_overrides', 'link_edits', 'opp_bat_hands', 'opp_throw_hands'):
        st.session_state[k] = {}


def persistent_editor(df, key, store_key, id_col, value_cols, **kwargs):
    """data_editor whose edits to `value_cols` are kept in st.session_state[store_key][row id]."""
    store = st.session_state[store_key]
    df = df.copy()
    for col in value_cols:
        df[col] = [store.get(rid, {}).get(col, df.at[i, col]) for i, rid in zip(df.index, df[id_col])]
    ids = list(df[id_col])

    def save_edits():
        for pos, changes in st.session_state[key].get('edited_rows', {}).items():
            row = store.setdefault(ids[int(pos)], {})
            row.update({c: v for c, v in changes.items() if c in value_cols})

    return st.data_editor(df, key=key, on_change=save_edits, hide_index=True, **kwargs)


game = gcp.parse_gc_text(raw_text)
if not game.plays:
    st.error("Couldn't find any innings in that text. It should contain lines like 'Top 1st - Team Name'.")
    st.stop()

# Best guesses for the form defaults
devon_header = next((t for t in game.team_names if 'devon' in t.lower()), None)
other_header = next((t for t in game.team_names if t != devon_header), '')

dp_col, other_col = st.columns(2, gap="small")
with dp_col:
    dp_team_name = st.selectbox("Devon's Team", options=devon_teams, index=0)
    dp_team_abbrev = st.text_input("Devon's GC Abbreviation", value='DVNP')
    game_date = st.date_input("Game Date", value="today")
with other_col:
    other_team_name = st.text_input("Opponent's Team Name", value=other_header)
    devon_header_name = st.selectbox(
        "Which GC team is Devon?",
        options=game.team_names,
        index=game.team_names.index(devon_header) if devon_header in game.team_names else 0,
    )

pas, is_devon_home, devon_final, other_final = gcp.build_plate_appearances(
    game, dp_team_abbrev.strip(), devon_team_match=devon_header_name
)

# Pitcher fixes typed into the plate appearance table below. Read them up front so
# linking, handedness and the pitch rows all use the corrected pitcher.
pitcher_edits = {i: v.get('set_pitcher') for i, v in st.session_state['pitcher_overrides'].items() if v.get('set_pitcher')}
gcp.apply_pitcher_overrides(pas, pitcher_edits)
# GC sometimes prints "walks, pitching." with no name (newer exports do it for every
# opponent pitcher). One warning listing every inning still missing a pitcher.
unknown_pitcher_innings = list(dict.fromkeys(pa['inning'] for pa in pas if pa['pitcher_name'] is None))
game.warnings = [w for w in game.warnings if "didn't name the pitcher" not in w]
if unknown_pitcher_innings:
    game.warnings.append(
        "GameChanger didn't name the pitcher in: " + ", ".join(unknown_pitcher_innings)
        + ". Set it in the Set pitcher column; one edit fills forward to later PAs."
    )

with other_col:
    venue = st.text_input("Venue", value='Devon Prep' if is_devon_home else other_team_name)

#%% Link Devon names to the players table

NOT_OURS = "— Not one of our players —"
player_labels = {f"{p['first_name']} {p['last_name']} ({p.get('roster') or 'no roster'}) · id {p['id']}": p['id'] for p in players}
label_for = {pid: label for label, pid in player_labels.items()}
roster_first = sorted(player_labels, key=lambda l: (f"({dp_team_name})" not in l, l))

matches = gcp.fuzzy_match_names(gcp.devon_names(pas), players, roster=dp_team_name)
to_review = {n: m for n, m in matches.items() if m['score'] < 1.0}   # exact GC-name hits need nothing
needs_pick = [n for n, m in to_review.items() if not m['auto']]

links = {n: m['player_id'] for n, m in matches.items() if m['auto']}
remember = {}
if to_review:
    with st.expander(f"Link Devon players ({len(needs_pick)} need you, {len(to_review) - len(needs_pick)} auto-linked)", expanded=bool(needs_pick)):
        st.caption(
            f"Names at {gcp.AUTO_LINK_THRESHOLD:.0%}+ similarity are linked automatically; check them anyway. "
            "Pick a player for the rest, or mark them as not ours. "
            "'Remember' saves the GC name onto the player so it matches exactly next time."
        )
        link_df = pd.DataFrame([{
            'gc_name': n,
            'best_guess': f"{m['suggestions'][0][1]} ({m['suggestions'][0][2]:.0%})" if m['suggestions'] else '',
            'link_to': label_for.get(m['player_id']) if m['auto'] else None,
            'remember': True,
        } for n, m in sorted(to_review.items(), key=lambda kv: kv[1]['auto'])])
        edited = persistent_editor(
            link_df, 'devon_links', 'link_edits', 'gc_name', ['link_to', 'remember'],
            column_config={
                'gc_name': st.column_config.TextColumn("GC name", disabled=True),
                'best_guess': st.column_config.TextColumn("Best guess", disabled=True),
                'link_to': st.column_config.SelectboxColumn("Link to", options=[NOT_OURS] + roster_first, width='large'),
                'remember': st.column_config.CheckboxColumn("Remember"),
            },
            width='stretch',
        )
    for row in edited.itertuples():
        if row.link_to == NOT_OURS:
            links[row.gc_name] = None
        elif row.link_to in player_labels:
            links[row.gc_name] = player_labels[row.link_to]
            if row.remember:
                remember[row.gc_name] = player_labels[row.link_to]
        else:
            links.pop(row.gc_name, None)
unlinked = [n for n in to_review if n not in links]
if unlinked:
    st.warning("Link or mark these names before saving: " + ", ".join(unlinked))

lookup = gcp.lookup_with_links(players, dp_team_name, {n: pid for n, pid in links.items() if pid})
gcp.attach_player_ids(pas, lookup)
game.warnings.extend(gcp.build_pitch_events(pas))
gcp.attach_event_player_ids(pas, lookup)

#%% Opponent handedness (opponents aren't in the players table)

opp_batters = list(dict.fromkeys(pa['batter_name'] for pa in pas if pa['devon_batting'] is False and pa['is_pa'] and pa['batter_name']))
opp_pitchers = list(dict.fromkeys(pa['pitcher_name'] for pa in pas if pa['devon_batting'] and pa['pitcher_name']))
with st.expander(f"Opponent handedness ({len(opp_batters)} batters, {len(opp_pitchers)} pitchers)"):
    st.caption("Optional. R / L, or S for switch hitters. Blank stays unknown.")
    hand_options = [None, 'R', 'L', 'S']
    b_col, p_col = st.columns(2)
    with b_col:
        opp_b = persistent_editor(
            pd.DataFrame({'batter': opp_batters, 'bats': [None] * len(opp_batters)}),
            'opp_batters', 'opp_bat_hands', 'batter', ['bats'],
            column_config={'batter': st.column_config.TextColumn(disabled=True),
                           'bats': st.column_config.SelectboxColumn(options=hand_options)},
        )
    with p_col:
        opp_p = persistent_editor(
            pd.DataFrame({'pitcher': opp_pitchers, 'throws': [None] * len(opp_pitchers)}),
            'opp_pitchers', 'opp_throw_hands', 'pitcher', ['throws'],
            column_config={'pitcher': st.column_config.TextColumn(disabled=True),
                           'throws': st.column_config.SelectboxColumn(options=hand_options[:3])},
        )
gcp.apply_opponent_hands(
    pas,
    dict(zip(opp_b['batter'], opp_b['bats'])),
    dict(zip(opp_p['pitcher'], opp_p['throws'])),
)

#%% Preview

st.subheader("Preview")
m1, m2, m3, m4 = st.columns(4)
m1.metric("Devon", devon_final)
m2.metric(other_team_name or "Opponent", other_final)
m3.metric("Plate appearances", sum(pa['is_pa'] for pa in pas))
m4.metric("Devon is", "Home" if is_devon_home else "Away")

for w in game.warnings:
    st.warning(w)

names = {p['id']: f"{p['first_name']} {p['last_name']}" for p in players}
preview = pd.DataFrame(pas)
preview['batter'] = preview['batter_id'].map(names).fillna(preview['batter_name'])
preview['pitcher'] = preview['pitcher_id'].map(names).fillna(preview['pitcher_name'])
preview['score'] = (preview['devon_score_after'].astype(str) + '-' + preview['other_score_after'].astype(str))
preview['set_pitcher'] = None
preview['row'] = range(len(preview))
st.caption("Wrong or missing pitcher? Type the right one in **Set pitcher**. It also applies to the "
           "following PAs against that team until GameChanger names a pitcher again.")
shown = ['inning', 'batter', 'batter_handedness', 'pitcher', 'set_pitcher', 'pitcher_handedness', 'result',
         'outs_before', 'outs_after', 'score', 'balls', 'strikes', 'pitches', 'contact_type',
         'fielder', 'is_pa', 'pitch_sequence', 'description']
persistent_editor(
    preview[shown + ['row']], 'pa_table', 'pitcher_overrides', 'row', ['set_pitcher'],
    column_order=shown,
    column_config={'set_pitcher': st.column_config.TextColumn("Set pitcher", help="GC-style name, e.g. 'A Smith' or '#12'")},
    disabled=[c for c in shown if c != 'set_pitcher'],
    width='stretch',
)

with st.expander("Pitch-by-pitch"):
    pitch_preview = pd.DataFrame([
        {'inning': pa['inning'], 'batter': pa['batter_name'], **e} for pa in pas for e in pa['events']
    ])
    st.dataframe(pitch_preview, hide_index=True, width='stretch')

#%% Save

# Varsity and JV often play the same school on the same day, so the level is part of the match.
same_game = (games['date'] == game_date.isoformat()) & (games['opponent_name'] == other_team_name) if not games.empty else None
if same_game is not None and 'level' in games:
    same_game &= games['level'].fillna(dp_team_name) == dp_team_name
duplicate = same_game is not None and bool(same_game.any())
if duplicate:
    st.error(f"A {dp_team_name} game vs {other_team_name} on {game_date} is already saved. Delete it first if you want to reload it.")

if st.button("Save Game", type="primary", disabled=duplicate or not other_team_name or bool(unlinked)):
    new_game = {
        'date': game_date.isoformat(),
        'is_devon_home': is_devon_home,
        'opponent_name': other_team_name,
        'venue': venue,
        'devon_score': devon_final,
        'opponent_score': other_final,
        'level': dp_team_name,
    }
    game_id = db.client.table("games").insert(new_game).execute().data[0]['id']
    rows = gcp.to_db_rows(pas, game_id)
    try:
        saved = db.client.table("plate_appearances").insert(rows).execute().data
        pitch_rows = [r for pa, saved_pa in zip(pas, saved) for r in gcp.to_pitch_rows(pa, saved_pa['id'])]
        db.client.table("pitches").insert(pitch_rows).execute()
    except Exception as e:
        # Don't leave a half-saved game behind (deleting the game cascades to PAs and pitches)
        db.client.table("games").delete().eq('id', game_id).execute()
        st.error(f"Saving failed, so the game was not saved: {e}")
        st.stop()
    # Remember confirmed links so the same GC name matches exactly next time
    by_id = {p['id']: p for p in players}
    remembered = []
    for gc_name, pid in remember.items():
        col = gcp.next_free_gc_name_column(by_id[pid])
        if col:
            db.client.table("players").update({col: gc_name}).eq('id', pid).execute()
            by_id[pid][col] = gc_name
            remembered.append(gc_name)
    if remembered:
        st.info("Saved GC names onto players: " + ", ".join(remembered))
    n_pa = sum(pa['is_pa'] for pa in pas)
    st.success(f"Saved game {game_id}: {n_pa} plate appearances and {len(pitch_rows)} pitch events.")
