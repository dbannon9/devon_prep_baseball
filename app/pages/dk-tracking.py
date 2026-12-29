#%% Imports

import sys
from pathlib import Path

import pandas as pd
import streamlit as st
from st_supabase_connection import SupabaseConnection
from auth_utils import require_user, STAFF

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import dk_match as dk

#%% Connect to Supabase
db = st.connection("supabase", type=SupabaseConnection)

#%% Check login and user type
current_user = require_user(db, STAFF)

TIMEZONE = "America/New_York"
LEAVE_OUT = "(Leave out)"

#%% Data Retrieval

logs = (
    db.client.table("dk_session_logs").select("*")
    .order("session_date", desc=True).order("created_at", desc=True).limit(50).execute().data or []
)
players = db.client.table("players").select("id, first_name, last_name").order("last_name").execute().data or []

# Name shown for each player, with the id added if two share a name
names = {}
for p in players:
    name = f"{p['first_name']} {p['last_name']}"
    names[p['id']] = f"{name} ({p['id']})" if name in names.values() else name
ids = {name: id for id, name in names.items()}


def local(times):
    return pd.to_datetime(times, utc=True, unit='s').dt.tz_convert(TIMEZONE)


#%% Choose a session

st.title("DK Session Tracking")
st.caption("Record who's hitting in the scorebook app, then upload the DK file here to put a player on every swing.")
if st.session_state.get("dk_message"):
    st.success(st.session_state.pop("dk_message"))

if not logs:
    st.info("No sessions yet. In the scorebook app, tap “Track DK swings”.")
    st.stop()


def log_label(log):
    hitters = len({t['name'] for t in log['turns']})
    state = "still going" if not log['is_final'] else "saved" if log['matched_at'] else "needs DK file"
    return f"{log['session_date']}, {hitters} hitters ({state})"


# Start on the newest one that still needs a file
waiting = [i for i, log in enumerate(logs) if log['is_final'] and not log['matched_at']]
log = st.selectbox("Session", logs, index=waiting[0] if waiting else 0, format_func=log_label)
if not log['is_final']:
    st.warning("This session hasn't been finished in the scorebook app, so turns may be missing.")
if log['matched_at']:
    st.info("This session has already been saved. Saving it again updates the hitter and bat length on its swings.")
if not log['turns']:
    st.write("No hitters were recorded in this session.")
    st.stop()

#%% Match the DK file

file = st.file_uploader("Diamond Kinetics .csv file, exactly as downloaded", type="csv", key=f"dk_file_{log['client_id']}")
if file is None:
    st.dataframe(pd.DataFrame([{
        'time': pd.Timestamp(t['at']).tz_convert(TIMEZONE).strftime('%-I:%M:%S %p'), 'hitter': names.get(t['player_id'], t['name']), 'bat length': t['bat_length'],
    } for t in log['turns']]), hide_index=True)
    st.stop()

try:
    all_swings = dk.read_dk_file(pd.read_csv(file))
except ValueError as e:
    st.error(str(e))
    st.stop()
swings = dk.in_session(all_swings, log['turns'], log['ended_at'])
if swings.empty:
    st.error("None of the swings in this file are from this session. Check that it's the right file.")
    st.stop()
if len(swings) < len(all_swings):
    st.caption(f"{len(all_swings) - len(swings)} swings in this file are from another time and are left out.")

matches = dk.match_turns(swings['sensor_time_sec'].tolist(), log['turns'])
found = [(t, m) for t, m in zip(log['turns'], matches) if m['count']]
empty = [names.get(t['player_id'], t['name']) for t, m in zip(log['turns'], matches) if not m['count']]
if empty:
    st.warning(f"No swings found for: {', '.join(empty)}")

#%% Review

st.subheader("Check the match", divider="yellow")
st.caption("Fix a hitter or bat length here. To move swings between two hitters, change the second one's first swing. "
           "Add a row if a hitter was never tapped.")
edited = st.data_editor(
    pd.DataFrame({
        'first_swing': [m['first'] + 1 for _, m in found],
        'hitter': [names.get(t['player_id']) for t, _ in found],
        'bat_length': pd.array([t['bat_length'] for t, _ in found], dtype='Int64'),
        'note': [m['note'] if t['player_id'] in names else f"Not on the roster: {t['name']}" for t, m in found],
    }),
    column_config={
        'first_swing': st.column_config.NumberColumn("First swing", min_value=1, max_value=len(swings), step=1, required=True),
        'hitter': st.column_config.SelectboxColumn("Hitter", options=[LEAVE_OUT, *ids]),
        'bat_length': st.column_config.NumberColumn("Bat length", min_value=20, max_value=36, step=1),
        'note': st.column_config.TextColumn("Note", disabled=True, width="large"),
    },
    num_rows="dynamic", hide_index=True, width='stretch',
    key=f"dk_edit_{log['client_id']}_{log['revision']}_{file.file_id}",
)
turns = edited.dropna(subset=['first_swing']).sort_values('first_swing').reset_index(drop=True)

# Work out problems before showing the swings, so nothing wrong can be saved
problem = None
if turns.empty or turns['first_swing'].iloc[0] != 1:
    problem = "The first row has to start at swing 1. Use “(Leave out)” as the hitter for swings you don't want."
elif turns['first_swing'].duplicated().any():
    problem = "Two rows start at the same swing."
elif turns['hitter'].isna().any():
    problem = "Choose a hitter for every row, or “(Leave out)”."

if problem:
    st.error(problem)
    st.stop()

turn_of = turns['first_swing'].astype(int).searchsorted(range(1, len(swings) + 1), side='right') - 1
swings['hitter'] = turns['hitter'].iloc[turn_of].to_numpy()
swings['bat_length'] = turns['bat_length'].astype('Int64').iloc[turn_of].array
swings['turn'] = turn_of
swings['time'] = local(swings['sensor_time_sec'])
swings['swing'] = range(1, len(swings) + 1)
swings['pause'] = swings['sensor_time_sec'].diff()

st.dataframe(
    swings.groupby('turn').agg(
        hitter=('hitter', 'first'), swings=('swing', 'size'), first=('time', 'first'), last=('time', 'last'),
        pause=('pause', lambda p: p.iloc[0]), hand_speed=('max_hand_speed', 'mean'), barrel_speed=('max_barrel_speed', 'mean'),
    ),
    hide_index=True, width='stretch',
    column_config={
        'hitter': "Hitter", 'swings': "Swings",
        'first': st.column_config.DatetimeColumn("First swing", format="h:mm:ss a", timezone=TIMEZONE),
        'last': st.column_config.DatetimeColumn("Last swing", format="h:mm:ss a", timezone=TIMEZONE),
        'pause': st.column_config.NumberColumn("Pause before", format="%d sec"),
        'hand_speed': st.column_config.NumberColumn("Avg hand speed", format="%.1f"),
        'barrel_speed': st.column_config.NumberColumn("Avg barrel speed", format="%.1f"),
    },
)
with st.expander("Every swing"):
    st.dataframe(swings[['swing', 'time', 'pause', 'hitter', 'bat_length', 'max_hand_speed', 'max_barrel_speed']],
                 hide_index=True, width='stretch',
                 column_config={'time': st.column_config.DatetimeColumn("time", format="h:mm:ss a", timezone=TIMEZONE)})

#%% Save

keep = swings[swings['hitter'] != LEAVE_OUT].copy()
no_bat = int(keep['bat_length'].isna().sum())
if no_bat:
    st.warning(f"{no_bat} swings have no bat length. You can still save them.")
if st.button(f"Save {len(keep)} swings", type="primary", disabled=keep.empty):
    keep['player_id'] = keep['hitter'].map(ids)
    keep = keep[dk.DK_COLUMNS + ['player_id', 'bat_length']]
    keep = keep.astype({c: 'Int64' for c in dk.WHOLE_NUMBERS}).astype(object)
    rows = keep.where(keep.notna(), None).to_dict(orient='records')
    try:
        db.client.rpc("dk_log_save_swings", {
            "p_client_id": log['client_id'], "p_swings": rows, "p_matched_by": st.user.email,
        }).execute()
    except Exception as e:
        st.error(f"Nothing was saved: {getattr(e, 'message', e)}")
        st.stop()
    st.session_state["dk_message"] = f"Saved {len(rows)} swings from {log['session_date']}."
    st.rerun()
