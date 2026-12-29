#%% Imports

import streamlit as st
from st_supabase_connection import SupabaseConnection
from auth_utils import require_user, EVERYONE
from db_utils import fetch_all
import pandas as pd
import numpy as np
from datetime import date, time, datetime
import math
from decimal import Decimal
import os
import matplotlib.pyplot as plt
import matplotlib.colors as mcolors
import sys
sys.path.append('..')

#%% Page Configuration

st.set_page_config(page_title="Data Glossary", page_icon=r"app/images/dp_logo_transparent.png", layout="wide")

#%% Connect to Supabase
db = st.connection("supabase",type=SupabaseConnection)

#%% Check login and user type
current_user = require_user(db, EVERYONE)

#%% Data Retrieval

# Function to fetch data from any table
def fetch_table_data(table_name):
    data = fetch_all(db.client, table_name)
    if not data:
        st.warning(f"No data returned from table '{table_name}'.")
        return pd.DataFrame()

    # Normalize into DataFrame
    df = pd.DataFrame(data)

   # Set index to 'id' if it exists, otherwise 'uuid'
    if 'id' in df.columns:
        df.set_index('id', inplace=True)
    elif 'uuid' in df.columns:
        df.set_index('uuid', inplace=True)
    return df

# Fetch data from all tables, then align id to supabase index
glossary = fetch_table_data('glossary')

#%% Page

st.title("Data Glossary")
st.markdown("_Read up on all the data you see throughout the app_")

#%% Tabs
hitting, pitching = st.tabs(["Hitting", "Pitching"])

with hitting:

    #%% Hitting Glossary Display
    st.header("Hitting Data", divider="yellow")

    # Filter to Hitting only
    hitting_glossary = glossary[glossary['type'] == 'Hitting']

    # Get ordered levels
    hitting_levels = hitting_glossary['level'].dropna().unique()

    for level in hitting_levels:
        st.subheader(level, divider="yellow")

        level_df = hitting_glossary[hitting_glossary['level'] == level]

        for _, row in level_df.iterrows():
            expander_label = row['term']

            # Add unit to label if available
            if pd.notna(row.get('unit')):
                expander_label += f" ({row['unit']})"

            with st.expander(expander_label):
                if row.get('sentence_definition'):
                    st.markdown(f"**Definition:** {row['sentence_definition']}")

                if row.get('paragraph_definition'):
                    st.markdown(row['paragraph_definition'])

with pitching:
    #%% Pitching Glossary Display
    st.header("Pitching Data", divider="yellow")

    # Filter to Pitching only
    pitching_glossary = glossary[glossary['type'] == 'Pitching']

    # Get ordered levels
    pitching_levels = pitching_glossary['level'].dropna().unique()

    for level in pitching_levels:
        st.subheader(level, divider="yellow")

        level_df = pitching_glossary[pitching_glossary['level'] == level]

        for _, row in level_df.iterrows():
            expander_label = row['term']

            # Add unit to label if available
            if pd.notna(row.get('unit')):
                expander_label += f" ({row['unit']})"

            with st.expander(expander_label):
                if row.get('sentence_definition'):
                    st.markdown(f"**Definition:** {row['sentence_definition']}")

                if row.get('paragraph_definition'):
                    st.markdown(row['paragraph_definition'])
