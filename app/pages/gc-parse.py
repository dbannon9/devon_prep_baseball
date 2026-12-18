#%% Imports

import sys
from pathlib import Path

import pandas as pd
import streamlit as st
from st_supabase_connection import SupabaseConnection

# gc_parser.py lives in app/, one level up from this page
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import gc_parser as gcp

#%% Connect to Supabase
db = st.connection("supabase", type=SupabaseConnection)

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
lookup = gcp.build_name_lookup(players, roster=dp_team_name)
gcp.attach_player_ids(pas, lookup)
game.warnings.extend(gcp.build_pitch_events(pas))

with other_col:
    venue = st.text_input("Venue", value='Devon Prep' if is_devon_home else other_team_name)

#%% Opponent handedness (opponents aren't in the players table)

opp_batters = list(dict.fromkeys(pa['batter_name'] for pa in pas if pa['devon_batting'] is False and pa['is_pa'] and pa['batter_name']))
opp_pitchers = list(dict.fromkeys(pa['pitcher_name'] for pa in pas if pa['devon_batting'] and pa['pitcher_name']))
with st.expander(f"Opponent handedness ({len(opp_batters)} batters, {len(opp_pitchers)} pitchers)"):
    st.caption("Optional. R / L, or S for switch hitters. Blank stays unknown.")
    hand_options = [None, 'R', 'L', 'S']
    b_col, p_col = st.columns(2)
    with b_col:
        opp_b = st.data_editor(
            pd.DataFrame({'batter': opp_batters, 'bats': [None] * len(opp_batters)}),
            column_config={'batter': st.column_config.TextColumn(disabled=True),
                           'bats': st.column_config.SelectboxColumn(options=hand_options)},
            hide_index=True, key='opp_batters',
        )
    with p_col:
        opp_p = st.data_editor(
            pd.DataFrame({'pitcher': opp_pitchers, 'throws': [None] * len(opp_pitchers)}),
            column_config={'pitcher': st.column_config.TextColumn(disabled=True),
                           'throws': st.column_config.SelectboxColumn(options=hand_options[:3])},
            hide_index=True, key='opp_pitchers',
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

# Devon players GC named that we couldn't match to the players table
unmatched = sorted({
    pa['batter_name'] for pa in pas if pa['devon_batting'] and pa['is_pa'] and pa['batter_name'] and pa['batter_id'] is None
} | {
    pa['pitcher_name'] for pa in pas if not pa['devon_batting'] and pa['pitcher_name'] and pa['pitcher_id'] is None
})
if unmatched:
    st.warning(
        "These Devon names didn't match a player (add them to a gc_name_* column on the player, "
        "then reload): " + ", ".join(unmatched)
    )

names = {p['id']: f"{p['first_name']} {p['last_name']}" for p in players}
preview = pd.DataFrame(pas)
preview['batter'] = preview['batter_id'].map(names).fillna(preview['batter_name'])
preview['pitcher'] = preview['pitcher_id'].map(names).fillna(preview['pitcher_name'])
preview['score'] = (preview['devon_score_after'].astype(str) + '-' + preview['other_score_after'].astype(str))
st.dataframe(
    preview[['inning', 'batter', 'batter_handedness', 'pitcher', 'pitcher_handedness', 'result',
             'outs_before', 'outs_after', 'score', 'balls', 'strikes', 'pitches', 'contact_type',
             'fielder', 'is_pa', 'pitch_sequence', 'description']],
    hide_index=True,
    width='stretch',
)

with st.expander("Pitch-by-pitch"):
    pitch_preview = pd.DataFrame([
        {'inning': pa['inning'], 'batter': pa['batter_name'], **e} for pa in pas for e in pa['events']
    ])
    st.dataframe(pitch_preview, hide_index=True, width='stretch')

#%% Save

duplicate = (
    not games.empty
    and ((games['date'] == game_date.isoformat()) & (games['opponent_name'] == other_team_name)).any()
)
if duplicate:
    st.error(f"A game vs {other_team_name} on {game_date} is already saved. Delete it first if you want to reload it.")

if st.button("Save Game", type="primary", disabled=duplicate or not other_team_name):
    new_game = {
        'date': game_date.isoformat(),
        'is_devon_home': is_devon_home,
        'opponent_name': other_team_name,
        'venue': venue,
        'devon_score': devon_final,
        'opponent_score': other_final,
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
    n_pa = sum(pa['is_pa'] for pa in pas)
    st.success(f"Saved game {game_id}: {n_pa} plate appearances and {len(pitch_rows)} pitch events.")
