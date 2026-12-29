#%% Imports

import pandas as pd
import streamlit as st
import sys, shutil, pathlib
import streamlit as st
from st_supabase_connection import SupabaseConnection
from auth_utils import get_current_user, EVERYONE
import pandas as pd
import numpy as np
from datetime import date, time, datetime
import math
from decimal import Decimal
import os
import matplotlib.pyplot as plt
import matplotlib.colors as mcolors
from matplotlib.ticker import MultipleLocator
from matplotlib.patches import Ellipse
from dateutil.relativedelta import relativedelta

# cache resets
for p in pathlib.Path(".").rglob("__pycache__"):
    shutil.rmtree(p, ignore_errors=True)

#%% set user session state

if "user" not in st.session_state:
    st.session_state["user"] = {}


#%% Connect to Supabase
db = st.connection("supabase",type=SupabaseConnection)

#%% Run the App
st.set_page_config(layout="wide",page_title="Devon Prep Baseball",page_icon=r'app/images/dp_logo_transparent.png')

st.logo(r'app/images/dp_logo_transparent.png', size='large')

@st.dialog("Welcome to The Devon Prep Baseball App. Log In to Continue.",width = "Large",dismissible=False)
def login_dialog():
    if st.button("Sign in with Google"):
        st.login(provider="google")

if not st.user.is_logged_in:
    login_dialog()

with st.sidebar:
    if st.user.is_logged_in:
        st.write(f"Logged in as **{st.user.name}**")

        if st.button("Log out"):
            st.logout()

# Pages shown in place of the real app when someone can't use it yet.
# Every run must call st.navigation; otherwise Streamlit falls back to
# listing everything in the pages/ folder in the sidebar (by file name).
def login_required_page():
    st.write("Please log in to continue.")

def no_access_page():
    st.write("You do not have access to this app. Please contact your coach.")

current_user = get_current_user(db)
if not st.user.is_logged_in:
    nav = st.navigation([st.Page(login_required_page, title="Log In")], position="hidden")
elif current_user is None or current_user['type'] not in EVERYONE:
    nav = st.navigation([st.Page(no_access_page, title="No Access")], position="hidden")
else:
    if current_user['type'] == "Player":
        #%% page definitions
        player_page = st.Page("pages/player-page.py",title="Player Summary",icon=":material/bar_chart:")
        glossary = st.Page("pages/data-glossary.py",title="Data Glossary",icon=":material/dictionary:")
        nav = st.navigation([
            player_page,
            glossary
        ])
    else:
        roster = st.Page("pages/roster-page.py",title="Home",icon=":material/tsunami:")
        team_leaderboards = st.Page("pages/team-leaderboards.py",title="Leaderboards",icon=":material/social_leaderboard:")
        player_page = st.Page("pages/player-page.py",title="Player Summary",icon=":material/bar_chart:")
        goals = st.Page("pages/goals.py",title="Goals",icon=":material/mountain_flag:")
        plate_discipline_tracking = st.Page("pages/plate-discipline-tracking.py",title="Plate Discipline Tracking",icon=":material/background_dot_small:")
        dk_sessions = st.Page("pages/dk-tracking.py",title="DK Session Tracking",icon=":material/diamond:")
        data_input = st.Page("pages/data-input.py",title="Data Upload",icon=":material/upload:")
        video_upload = st.Page("pages/video-upload-testing.py",title="Video Upload",icon=":material/videocam:")
        glossary = st.Page("pages/data-glossary.py",title="Data Glossary",icon=":material/dictionary:")
        gc_parser = st.Page("pages/gc-parse.py",title="GC Data Load",icon=":material/g_mobiledata_badge:")
        scorer_approvals = st.Page("pages/scorer-approvals.py",title="Scorebook Approvals",icon=":material/fact_check:")
        nav = st.navigation([
            roster,
            team_leaderboards,
            player_page,
            goals,
            plate_discipline_tracking,
            dk_sessions,
            data_input,
            video_upload,
            glossary,
            gc_parser,
            scorer_approvals
        ])

nav.run()
