#%% Imports

import hashlib
import secrets

import pandas as pd
import streamlit as st
from st_supabase_connection import SupabaseConnection
from auth_utils import require_user, STAFF

#%% Connect to Supabase
db = st.connection("supabase", type=SupabaseConnection)

#%% Check login and user type
current_user = require_user(db, STAFF)

#%% Data Retrieval

submissions = (
    db.client.table("scorer_submissions")
    .select("client_id, code_id, scorer_name, revision, is_final, rows, updated_at, approved_revision, rejected_at")
    .order("updated_at", desc=True).limit(100).execute().data or []
)
codes = db.client.table("scorer_codes").select("id, label, active, created_at").order("id").execute().data or []
code_labels = {c['id']: c['label'] for c in codes}
players = db.client.table("players").select("id, first_name, last_name").execute().data or []
names = {p['id']: f"{p['first_name']} {p['last_name']}" for p in players}

#%% Review

st.title("Scorebook Approvals")
st.caption("Games sent from the scorebook app. Nothing is added to the team's stats until you approve it.")
if st.session_state.get("scorer_message"):
    st.success(st.session_state.pop("scorer_message"))

waiting = [s for s in submissions if s['is_final'] and s['approved_revision'] != s['revision'] and not s['rejected_at']]
in_progress = [s for s in submissions if not s['is_final']]
done = [s for s in submissions if s['is_final'] and s not in waiting]


def title(s):
    g = s['rows']['game']
    return f"{g['level']} vs {g['opponent_name']}, {g['date']}"


def show_player(row, role):
    return names.get(row.get(f'{role}_id')) or row.get(f'opponent_{role}') or ''


def preview(s):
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
            st.session_state["scorer_message"] = f"Approved. {title(s)}"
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

#%% Access codes

st.subheader("Access codes", divider="yellow")
st.caption("A device needs a code to load the roster and send games. Any code works for every team. Turn a code off if it gets shared or a device is lost.")
for c in codes:
    label, toggle = st.columns([4, 1])
    label.write(f"**{c['label']}**{'' if c['active'] else ', off'}")
    if toggle.button("Turn off" if c['active'] else "Turn on", key=f"code{c['id']}"):
        db.client.table("scorer_codes").update({"active": not c['active']}).eq("id", c['id']).execute()
        st.rerun()

with st.form("new_code", clear_on_submit=True):
    new_label = st.text_input("Name", placeholder="Dugout iPad")
    if st.form_submit_button("Create code") and new_label.strip():
        # No 0/O or 1/I/L, so it's easy to type. 12 characters is far too many to guess.
        raw = ''.join(secrets.choice("ABCDEFGHJKMNPQRSTUVWXYZ23456789") for _ in range(12))
        db.client.table("scorer_codes").insert({
            "label": new_label.strip(), "code_hash": hashlib.sha256(raw.encode()).hexdigest(),
        }).execute()
        st.session_state["new_scorer_code"] = (new_label.strip(), '-'.join(raw[i:i + 4] for i in (0, 4, 8)))
        st.rerun()
if st.session_state.get("new_scorer_code"):
    label, shown = st.session_state.pop("new_scorer_code")
    st.info(f"Code for {label}. Copy it now, because it won't be shown again.")
    st.code(shown, language=None)
