#%% Imports

import hashlib
import secrets
import sys
from pathlib import Path

import pandas as pd
import streamlit as st
from st_supabase_connection import SupabaseConnection

# chart_matching.py lives in app/, one level up from this page
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from chart_matching import match_pitches

#%% Connect to Supabase
db = st.connection("supabase", type=SupabaseConnection)

LEVELS = ['Varsity', 'Junior Varsity', 'Freshman']

#%% Data Retrieval

submissions = (
    db.client.table("scorer_submissions")
    .select("client_id, kind, code_id, scorer_name, revision, is_final, rows, updated_at, approved_revision, rejected_at")
    .order("updated_at", desc=True).limit(100).execute().data or []
)
codes = db.client.table("scorer_codes").select("id, label, level, active, created_at").order("id").execute().data or []
code_labels = {c['id']: c['label'] for c in codes}
players = db.client.table("players").select("id, first_name, last_name").execute().data or []
names = {p['id']: f"{p['first_name']} {p['last_name']}" for p in players}

#%% Matching charted pitches to scored ones

def link_charts(date, level, game_number):
    """Match every approved chart of this game to its scored pitches. Returns (linked, charted)."""
    same = lambda table: (db.client.table(table).select("id").eq("date", date).eq("level", level)
                          .eq("game_number", game_number))
    games = same("games").execute().data
    sessions = same("chart_sessions").eq("context", "game").execute().data
    if len(games) != 1 or not sessions:   # no game yet, or more than one it could be
        return 0, 0
    game_id = games[0]['id']
    pas = db.client.table("plate_appearances").select("id, inning").eq("game_id", game_id).order("id").execute().data
    inning_of = {pa['id']: pa['inning'] for pa in pas}
    scored = []
    ids = list(inning_of)
    for i in range(0, len(ids), 50):      # small batches stay under Supabase's 1,000-row limit
        scored += db.client.table("pitches").select(
            "id, plate_appearance_id, event_index, is_pitch, pitch_result, balls_before, strikes_before, pitcher_id, batter_id"
        ).in_("plate_appearance_id", ids[i:i + 50]).execute().data
    scored.sort(key=lambda p: (p['plate_appearance_id'], p['event_index']))
    for p in scored:
        p['inning'] = inning_of[p['plate_appearance_id']]
    linked = charted = 0
    for s in sessions:
        chart = db.client.table("charted_pitches").select(
            "id, inning, pitch_result, balls_before, strikes_before, pitcher_id, batter_id"
        ).eq("session_id", s['id']).order("pitch_number").execute().data
        links = match_pitches(chart, scored)
        linked += db.client.rpc("scorer_link_chart", {"p_session_id": s['id'], "p_game_id": game_id, "p_links": links}).execute().data
        charted += len(chart)
    return linked, charted

#%% Review

st.title("Scorebook Approvals")
st.caption("Games and pitch charts sent from the scorebook app. Nothing is added to the team's stats until you approve it.")
if st.session_state.get("scorer_message"):
    st.success(st.session_state.pop("scorer_message"))

waiting = [s for s in submissions if s['is_final'] and s['approved_revision'] != s['revision'] and not s['rejected_at']]
in_progress = [s for s in submissions if not s['is_final']]
done = [s for s in submissions if s['is_final'] and s not in waiting]


def title(s):
    head = s['rows']['game' if s['kind'] == 'game' else 'session']
    what = f"vs {head['opponent_name']}" if head.get('opponent_name') else "Practice"
    return f"{'Game' if s['kind'] == 'game' else 'Pitch chart'}: {head['level']} {what}, {head['date']}"


def show_player(row, role):
    return names.get(row.get(f'{role}_id')) or row.get(f'opponent_{role}') or row.get(f'{role}_label') or ''


def preview(s):
    if s['kind'] == 'game':
        g, pas = s['rows']['game'], s['rows']['plate_appearances']
        a, b, c = st.columns(3)
        a.metric("Devon", g['devon_score'])
        b.metric(g['opponent_name'], g['opponent_score'])
        c.metric("Plate appearances", sum(pa['is_plate_appearance'] for pa in pas))
        same_day = db.client.table("games").select("id, opponent_name, scorer_client_id").eq("date", g['date']).eq("level", g['level']).eq("game_number", g['game_number']).execute().data
        clash = [x for x in same_day if x['scorer_client_id'] != s['client_id']]
        if clash:
            st.warning(f"There is already a {g['level']} game on {g['date']} (vs {clash[0]['opponent_name']}). Approving this one will add a second.")
        st.dataframe(pd.DataFrame([{
            'inning': pa['inning'], 'batter': show_player(pa, 'batter'), 'pitcher': show_player(pa, 'pitcher'), 'result': pa['result'],
            'outs': pa['outs_after'], 'score': f"{pa['devon_score_after']}-{pa['other_score_after']}",
            'pitches': ', '.join(p['description'] for p in pa['pitches']), 'description': pa['description'],
        } for pa in pas]), hide_index=True, width='stretch')
    else:
        st.dataframe(pd.DataFrame([{
            'inning': p['inning'], 'pitcher': show_player(p, 'pitcher'), 'batter': show_player(p, 'batter'),
            'count': f"{p['balls_before']}-{p['strikes_before']}", 'type': p['pitch_type'], 'zone': p['zone'],
            'velocity': p['velocity'], 'result': p['pitch_result'], 'contact': p['contact_type'], 'quality': p['contact_quality'],
        } for p in s['rows']['pitches']]), hide_index=True, width='stretch')


st.subheader(f"Waiting for you ({len(waiting)})", divider="yellow")
if not waiting:
    st.write("Nothing to review.")
for s in waiting:
    changed = " (changed since you approved it)" if s['approved_revision'] else ""
    with st.expander(title(s) + changed):
        st.caption(f"Scored by {s['scorer_name'] or 'unknown'}, sent with the code “{code_labels.get(s['code_id'], '?')}”")
        preview(s)
        yes, no, _ = st.columns([1, 1, 3])
        if yes.button("Approve", key=f"ok{s['client_id']}", type="primary"):
            try:
                db.client.rpc("scorer_approve", {
                    "p_client_id": s['client_id'], "p_revision": s['revision'], "p_approved_by": st.user.email,
                }).execute()
            except Exception as e:
                st.error(f"Not approved, and nothing was saved: {getattr(e, 'message', e)}")
                st.stop()
            message = f"Approved. {title(s)}"
            head = s['rows']['game' if s['kind'] == 'game' else 'session']
            if s['kind'] == 'game' or head['context'] == 'game':
                try:
                    linked, charted = link_charts(head['date'], head['level'], head['game_number'])
                    if charted:
                        message += f". Matched {linked} of {charted} charted pitches to the scorebook."
                except Exception as e:
                    message += f". The charted pitches couldn't be matched yet: {getattr(e, 'message', e)}"
            st.session_state["scorer_message"] = message
            st.rerun()
        if no.button("Reject", key=f"no{s['client_id']}", help="Hides it. It comes back if the student changes and resends it."):
            db.client.table("scorer_submissions").update({"rejected_at": "now()"}).eq("client_id", s['client_id']).execute()
            st.rerun()

if in_progress:
    with st.expander(f"Still being scored ({len(in_progress)})"):
        for s in in_progress:
            st.write(f"{title(s)}, {s['scorer_name'] or 'unknown'}")
if done:
    with st.expander(f"Already reviewed ({len(done)})"):
        for s in done:
            st.write(f"{'Rejected' if s['rejected_at'] else 'Approved'}: {title(s)}")

#%% Team codes

st.subheader("Team codes", divider="yellow")
st.caption("A device needs a code to load the roster and send games. Turn a code off if it gets shared or a device is lost.")
for c in codes:
    label, toggle = st.columns([4, 1])
    label.write(f"**{c['label']}** ({c['level']}){'' if c['active'] else ', off'}")
    if toggle.button("Turn off" if c['active'] else "Turn on", key=f"code{c['id']}"):
        db.client.table("scorer_codes").update({"active": not c['active']}).eq("id", c['id']).execute()
        st.rerun()

with st.form("new_code", clear_on_submit=True):
    new_label = st.text_input("Name", placeholder="JV iPad")
    new_level = st.selectbox("Level", LEVELS)
    if st.form_submit_button("Create code") and new_label.strip():
        # No 0/O or 1/I/L, so it's easy to type. 12 characters is far too many to guess.
        raw = ''.join(secrets.choice("ABCDEFGHJKMNPQRSTUVWXYZ23456789") for _ in range(12))
        db.client.table("scorer_codes").insert({
            "label": new_label.strip(), "level": new_level, "code_hash": hashlib.sha256(raw.encode()).hexdigest(),
        }).execute()
        st.session_state["new_scorer_code"] = (new_label.strip(), '-'.join(raw[i:i + 4] for i in (0, 4, 8)))
        st.rerun()
if st.session_state.get("new_scorer_code"):
    label, shown = st.session_state.pop("new_scorer_code")
    st.info(f"Code for {label}. Copy it now, because it won't be shown again.")
    st.code(shown, language=None)
