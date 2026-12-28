#%% Imports

import streamlit as st
from st_supabase_connection import SupabaseConnection
from db_utils import fetch_all
import batting_stats
import pitching_stats
import pandas as pd
import numpy as np
from datetime import date, time, datetime
import math
from decimal import Decimal
import os
import matplotlib.colors as mcolors
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from dateutil.relativedelta import relativedelta

#%% Connect to Supabase
db = st.connection("supabase",type=SupabaseConnection)

#%% Data Retrieval

def fetch_table_data(table_name):
    all_data = fetch_all(db.client, table_name)

    if not all_data:
        st.warning(f"No data returned from table '{table_name}'.")
        return pd.DataFrame()

    df = pd.DataFrame(all_data)

    # Set index
    if 'id' in df.columns:
        df.set_index('id', inplace=True)
    elif 'uuid' in df.columns:
        df.set_index('uuid', inplace=True)

    return df

# Fetch data from all tables, then align id to supabase index
players = fetch_table_data('players')
rapsodo_hitting = fetch_table_data('rapsodo_hitting')
rapsodo_pitching = fetch_table_data('rapsodo_pitching')
swings = fetch_table_data('swings')
dk_curves = fetch_table_data('dk_curves')
video = fetch_table_data('video')
users = fetch_table_data('users')

#%% Data Adjustments

# assign class levels to index of years
classdict = {
        0: "Grad",
        1: "Senior",
        2: "Junior",
        3: "Sophomore",
        4: "Freshman",
        5: "Middle"
}

# create the display version of players
players_show = players.copy()

# assign class year names to each player based on graduation year
def classdef(df):
    class_years = []
    for grad_year in df['grad_year']:
        if isinstance(grad_year, Decimal):
            grad_year = int(grad_year)
        # Calculate difference in years between grad date and today
        years_diff = math.ceil((date(grad_year, 9, 1) - date.today()).days / 365)
        # Cap within 0–5
        if years_diff >= 5:
            years_diff = 5
        elif years_diff < 1:
            years_diff = 0
        # Look up label from classdict
        class_year = classdict.get(years_diff, "Unknown")
        class_years.append(class_year)
    # Assign back to the DataFrame
    df['class'] = class_years

# Run the function on your display DataFrame
classdef(players_show)

# Create Players Full Name Column
players_show['full_name'] = players_show['first_name'] + ' ' + players_show['last_name']

# assign player active status by class
active_classes = ['Freshman','Sophomore','Junior','Senior']
players_show['active'] = players_show['class'].isin(active_classes)

# create currentplayers table
currentplayers = players_show.query('active == True')

# Prepare dropdown options
player_options = players_show['full_name'].to_dict()

#%% User Stuff
current_user_email = st.user.email
current_user_type = users.loc[users['email'] == current_user_email, 'type'].iloc[0]

#%% Player Page
exclude_low_intent=False
st.title('Player Summary Page')

with st.container(border=True):

    if current_user_type == "Player":
        player_select = users.loc[users['email'] == current_user_email, 'player_id'].iloc[0]
        st.markdown(f"Showing player data for ***{players.loc[players['id'] == player_select, 'full_name'].iloc[0]}***")
    else:
        toggle_box, player_box = st.columns([1, 4], vertical_alignment="bottom")

        def keep_player():      # the list resets when its options change, so remember who was picked
            st.session_state["kept_player"] = st.session_state.get("player")

        include_inactive = toggle_box.toggle("Include inactive players", key="include_inactive", on_change=keep_player)
        listed = players_show if include_inactive else players_show[players_show['active']]
        player_options = listed['full_name'].to_dict()
        kept = st.session_state.get("kept_player")
        player_select = player_box.selectbox(
            "Player",
            options=list(player_options),
            index=list(player_options).index(kept) if kept in player_options else 0,
            format_func=lambda id: player_options[id],
            key="player"
        )

players_reset = players_show.reset_index()

#%% Create Tabs
# Made up front because the data prep below needs the dates picked inside them

def select_dates(key):
    dates_select = st.date_input("Select Dates",
                                    value=[datetime.today()-relativedelta(months=6),
                                        datetime.today()],
                                    max_value=datetime.today()+relativedelta(days=1),
                                    key=key
                                    )
    # Mid-change, only the first date is picked
    end = dates_select[1] if len(dates_select) == 2 else datetime.today()
    return pd.to_datetime(dates_select[0]), pd.to_datetime(end)

hitting, pitching = st.tabs(["Hitting", "Pitching"])

with hitting:
    st.header("Hitting Data",divider = "yellow")
    hitting_results, hitting_underlying = st.tabs(["Results", "Underlying"])
    with hitting_underlying:
        hitting_start, hitting_end = select_dates("hitting_dates")

with pitching:
    st.header("Pitching Data",divider = "yellow")
    pitching_results, pitching_underlying = st.tabs(["Results", "Underlying"])
    with pitching_underlying:
        pitching_start, pitching_end = select_dates("pitching_dates")

#%% Prepare DK Stats

# merge players onto DK data and filter dates
swings['created_date'] = pd.to_datetime(swings['created_date'], errors='coerce')

dkhit = swings.merge(players_reset,left_on='player_id', right_on='id', how='left')
player_dkhit = dkhit[dkhit['player_id']==player_select]
player_dkhit = player_dkhit[
    (player_dkhit['created_date'] >= hitting_start) & 
    (player_dkhit['created_date'] <= hitting_end)
]

# prep percentile data
player_class = players_reset[players_reset['id']==player_select]['class'].iloc[0]
if player_class == 'Grad':      # there's no curve for grads, so compare them with seniors
    player_class = 'Senior'
dk_curves_class = dk_curves[dk_curves['class'] == player_class]

def get_percentile(value, curve_row):
    percentiles = [1,10,20,30,40,50,60,70,80,90,99]
    values = [curve_row[f"p_{p}"] for p in percentiles]

    # linear interpolation
    if value <= values[0]:
        return percentiles[0]
    if value >= values[-1]:
        return percentiles[-1]
    
    for i in range(1, len(values)):
        if value < values[i]:
            # interpolate between two percentile points
            lower_p, upper_p = percentiles[i-1], percentiles[i]
            lower_v, upper_v = values[i-1], values[i]
            interp = lower_p + (value - lower_v) * (upper_p - lower_p) / (upper_v - lower_v)
            return round(interp, 1)
    return None

if len(player_dkhit) > 0:
    # Define individual statistics and create dk_df for player page
    hand_speed_avg = round(pd.to_numeric(player_dkhit['max_hand_speed'], errors='coerce').mean(), 1)
    barrel_speed_avg = round(pd.to_numeric(player_dkhit['max_barrel_speed'], errors='coerce').mean(), 1)
    impact_momentum_avg = round(pd.to_numeric(player_dkhit['impact_momentum'], errors='coerce').mean(), 1)
    attack_angle_avg = round(pd.to_numeric(player_dkhit['attack_angle'], errors='coerce').mean(), 1)
    trigger_to_impact_avg = round(pd.to_numeric(player_dkhit['trigger_to_impact'], errors='coerce').mean(), 1)
    hand_speed_std = round(pd.to_numeric(player_dkhit['max_hand_speed'], errors='coerce').std(), 1)
    barrel_speed_std = round(pd.to_numeric(player_dkhit['max_barrel_speed'], errors='coerce').std(), 1)
    impact_momentum_std = round(pd.to_numeric(player_dkhit['impact_momentum'], errors='coerce').std(), 1)
    attack_angle_std = round(pd.to_numeric(player_dkhit['attack_angle'], errors='coerce').std(), 1)
    trigger_to_impact_std = round(pd.to_numeric(player_dkhit['trigger_to_impact'], errors='coerce').std(), 1)
    hs_curve = dk_curves_class[dk_curves_class['metric'] == 'hand_speed'].iloc[0]
    bs_curve = dk_curves_class[dk_curves_class['metric'] == 'barrel_speed'].iloc[0]
    im_curve = dk_curves_class[dk_curves_class['metric'] == 'impact_momentum'].iloc[0]
    aa_curve = dk_curves_class[dk_curves_class['metric'] == 'attack_angle'].iloc[0]
    ti_curve = dk_curves_class[dk_curves_class['metric'] == 'trigger_to_impact'].iloc[0]
    hand_speed_pct = get_percentile(hand_speed_avg, hs_curve)
    barrel_speed_pct = get_percentile(barrel_speed_avg, bs_curve)
    impact_momentum_pct = get_percentile(impact_momentum_avg, im_curve)
    attack_angle_pct = get_percentile(attack_angle_avg, aa_curve)
    trigger_to_impact_pct = 100 - get_percentile(trigger_to_impact_avg, ti_curve)
    dk_df = pd.DataFrame({
        'Metric': ['Hand Speed', 'Barrel Speed', 'Trigger to Impact', 'Impact Momentum', 'Attack Angle'],
        'Avg': [hand_speed_avg, barrel_speed_avg, trigger_to_impact_avg, impact_momentum_avg, attack_angle_avg],
        'StD': [hand_speed_std, barrel_speed_std, trigger_to_impact_std, impact_momentum_std, attack_angle_std],
        'Percentile': [hand_speed_pct, barrel_speed_pct, trigger_to_impact_pct, impact_momentum_pct, attack_angle_pct]
    })

    # Create date-grouped dataset

    hit_numeric_cols = [
        'max_hand_speed',
        'max_barrel_speed',
        'trigger_to_impact',
        'impact_momentum',
        'attack_angle'
    ]

    for col in hit_numeric_cols:
        player_dkhit[col] = pd.to_numeric(player_dkhit[col], errors='coerce')

    player_date_dk_stats = (
        player_dkhit
        .groupby('created_date')[hit_numeric_cols]
        .agg(['mean', 'std'])
        .reset_index()
    )

    # Flatten column names
    player_date_dk_stats.columns = ['_'.join(col).rstrip('_') for col in player_date_dk_stats.columns.values]


    curve_lookup = {
        'max_hand_speed': dk_curves_class[dk_curves_class['metric'] == 'hand_speed'].iloc[0],
        'max_barrel_speed': dk_curves_class[dk_curves_class['metric'] == 'barrel_speed'].iloc[0],
        'trigger_to_impact': dk_curves_class[dk_curves_class['metric'] == 'trigger_to_impact'].iloc[0],
        'impact_momentum': dk_curves_class[dk_curves_class['metric'] == 'impact_momentum'].iloc[0],
        'attack_angle': dk_curves_class[dk_curves_class['metric'] == 'attack_angle'].iloc[0]
    }

    for metric in hit_numeric_cols:
        mean_col = f"{metric}_mean"
        pct_col = f"{metric}_pct"

        player_date_dk_stats[pct_col] = player_date_dk_stats[mean_col].apply(
            lambda val: get_percentile(val, curve_lookup[metric]) if pd.notna(val) else None
        )

#%% Prepare Video

player_video = video[video['player_id']==player_select]
player_hitting_video = player_video[player_video['type']=='Hitter']
player_pitching_video = player_video[player_video['type']=='Pitcher']

#%% Prepare Rapsodo Hitting Stats

# merge player_id onto rapsodo data
raphit = rapsodo_hitting.merge(players_reset,left_on='Player ID', right_on='rapsodo_id', how='left').rename(columns = {'id':'player_id'})
player_raphit = raphit[raphit['player_id']==player_select][raphit['ExitVelocity']!="-"]
player_raphit['Date'] = pd.to_datetime(player_raphit['Date'], errors='coerce')
player_raphit = player_raphit[
    (player_raphit['Date'] >= hitting_start) & 
    (player_raphit['Date'] <= hitting_end)
]


#%% Prepare Rapsodo Pitching Stats
def prep_rapsodo_pitching_stats():
    # merge player_id onto rapsodo data
    rappitch = rapsodo_pitching.merge(
        players_reset,left_on='Player ID', right_on='rapsodo_id', how='left'
        ).rename(columns = {'id':'player_id'})

    pitch_type_replace_dict = {
        "Fastball": "Four Seam",
        "Other": "Other",
        "-": "-",
        "Splitter": "Splitter",
        "Slider": "Slider",
        "Cutter": "Cutter",
        "ChangeUp": "Changeup",
        "CurveBall": "Curveball",
        "TwoSeamFastball": "Two Seam"
    }

    # color map by pitch type
    pitch_colors = {
        "Four Seam": "#c63316",
        "Other": "#ffffff",
        "-": "#ffffff",
        "Splitter": "#fa7100",
        "Slider": "#984893",
        "Cutter": "#4d30ff",
        "Changeup": "#f3ae00",
        "Curveball": "#46a576",
        "Two Seam": "#4f8fff"
    }

    rappitch["Pitch Type"] = rappitch["Pitch Type"].replace(pitch_type_replace_dict)

    player_rappitch = rappitch[rappitch['player_id']==player_select]
    player_rappitch['Date'] = pd.to_datetime(player_rappitch['Date'], errors='coerce')
    player_rappitch = player_rappitch[
        (player_rappitch['Date'] >= pitching_start) & 
        (player_rappitch['Date'] <= pitching_end)
    ]

    #low_intent exclusion logic
    if exclude_low_intent:
        player_rappitch = player_rappitch[player_rappitch["Intent Type"]=="high_intent"]

    # clean up data
    player_rappitch_clean = player_rappitch[
        player_rappitch['Pitch Type'].notna() & (player_rappitch['Pitch Type'] != "-") & (player_rappitch['Pitch Type'] != "Other")
    ]

    # List of columns to convert to numeric
    numeric_cols = [
        'HB (trajectory)',
        'VB (trajectory)',
        'Velocity',
        'Total Spin',
        'Spin Efficiency (release)',
        'Release Angle',
        'Release Height',
        'Release Side'
    ]

    # Convert all columns to numeric
    for col in numeric_cols:
        player_rappitch_clean[col] = pd.to_numeric(player_rappitch_clean[col], errors='coerce')

    # Group by Pitch Type: calculate mean and std
    pitch_types_stats = (
        player_rappitch_clean
        .groupby('Pitch Type')[numeric_cols]
        .agg(['mean', 'std'])
        .reset_index()
    )

    # Flatten multi-index columns
    pitch_types_stats.columns = ['_'.join(col).rstrip('_') for col in pitch_types_stats.columns.values]

    # Merge counts
    pitch_counts = (
        player_rappitch_clean
        .groupby('Pitch Type')
        .size()
        .reset_index(name='#')
    )

    pitch_types_player_rappitch = pitch_types_stats.merge(pitch_counts, left_on='Pitch Type', right_on='Pitch Type')
    pitch_types_player_rappitch = pitch_types_player_rappitch.sort_values(by='#', ascending=False)
    pitch_types_player_rappitch["color"] = pitch_types_player_rappitch["Pitch Type"].map(pitch_colors)

    ### Timeline Data

    pitch_types_by_date_stats = (
        player_rappitch_clean
        .groupby(['Date', 'Pitch Type'])[numeric_cols]
        .agg(['mean', 'std'])
        .reset_index()
    )

    # Flatten multi-index columns
    pitch_types_by_date_stats.columns = ['_'.join(col).rstrip('_') for col in pitch_types_by_date_stats.columns.values]

    # Merge pitch counts by Date + Pitch Type
    pitch_counts_by_date = (
        player_rappitch_clean
        .groupby(['Date', 'Pitch Type'])
        .size()
        .reset_index(name='#')
    )

    # add pitch counts on
    pitch_types_by_date = pitch_types_by_date_stats.merge(
        pitch_counts_by_date,
        left_on=['Date', 'Pitch Type'],
        right_on=['Date', 'Pitch Type']
    )

    # Sort by velo and add colors
    pitch_types_by_date = pitch_types_by_date.sort_values(['Date', 'Velocity_mean'], ascending=[True, False])
    pitch_types_by_date["color"] = pitch_types_by_date["Pitch Type"].map(pitch_colors)
    return pitch_types_player_rappitch, player_rappitch, pitch_counts, pitch_counts_by_date, pitch_types_by_date, pitch_types_by_date_stats, player_rappitch_clean, pitch_colors


#%% Plotly chart styling
DP_NAVY = "#000e29"
DP_GOLD = "#f1d71c"

def dp_plotly_layout(fig, x_title, y_title, height):
    """Apply the Devon Prep dark chart style to a Plotly figure."""
    fig.update_layout(
        paper_bgcolor=DP_NAVY,
        plot_bgcolor=DP_NAVY,
        font=dict(color="white", size=13),
        height=height,
        margin=dict(l=60, r=20, t=30, b=60),
        hoverlabel=dict(bgcolor=DP_NAVY, bordercolor="white", font=dict(color="white", size=13)),
        legend=dict(bgcolor=DP_NAVY, bordercolor="white", borderwidth=1, font=dict(color="white")),
    )
    axis_style = dict(
        showgrid=True,
        gridcolor="rgba(211, 211, 211, 0.35)",
        griddash="dash",
        showline=True,
        linecolor="white",
        mirror=True,
        zeroline=False,
        tickfont=dict(size=12, color="white"),
        title_font=dict(size=14, color="white"),
    )
    fig.update_xaxes(title_text=x_title, **axis_style)
    fig.update_yaxes(title_text=y_title, **axis_style)
    return fig


#%% Game Results

# Kept for five minutes so changing a filter doesn't reload every pitch
@st.cache_data(ttl=300, show_spinner="Loading game stats...")
def load_game_logs():
    games, plate_appearances, pitches, players = [
        fetch_all(db.client, t) for t in ("games", "plate_appearances", "pitches", "players")]
    batting, _ = batting_stats.batting_log(games, plate_appearances, pitches, players)
    return batting, pitching_stats.pitching_log(games, plate_appearances, pitches)

def show_results(kind, log, stats, hand_field, hand_label):
    """Season tables with filters. `stats` is batting_stats or pitching_stats."""
    log = log[log['player_id'] == player_select]
    if log.empty:
        st.write("No Game Data Available")
        return

    # Splits: leaving a filter empty means everything
    filters = {'level': "Level", 'home_away': "Home / Away", hand_field: hand_label}
    split_by_hand = False
    for col, (field, label) in zip(st.columns(len(filters)), filters.items()):
        picked = col.multiselect(label, sorted(log[field].dropna().unique()), placeholder="All", key=f"{kind}_{field}_{player_select}")
        if picked:
            log = log[log[field].isin(picked)]
            split_by_hand = split_by_hand or field == hand_field
    if log.empty:
        st.write("No games match these filters")
        return

    grad_year = players_show.loc[player_select, 'grad_year']
    seasons = stats.summarize(log, ['season']).sort_values('season', ascending=False)
    seasons.insert(0, 'Class', [batting_stats.class_in_season(grad_year, s) for s in seasons['season']])
    seasons.insert(0, 'Season', seasons['season'].astype(str))
    if len(seasons) > 1:
        total = stats.summarize(log, [])
        total.insert(0, 'Class', '')
        total.insert(0, 'Season', 'Total')
        seasons = pd.concat([seasons, total], ignore_index=True)

    standard = stats.COUNTING_COLUMNS
    if kind == "pitching" and split_by_hand:    # a win can't be split between righties and lefties
        standard = [c for c in standard if c not in stats.GAME_COUNTS]

    for title, columns in (("Rates", stats.RATE_COLUMNS), ("Standard", standard)):
        st.subheader(title, divider="yellow")
        st.dataframe(
            batting_stats.style_table(seasons[['Season', 'Class', *columns]]),
            hide_index=True,
            column_config={c: st.column_config.Column(help=stats.STAT_HELP[c]) for c in columns if c in stats.STAT_HELP},
        )

batting_log, pitching_log = load_game_logs()

with hitting_results:
    show_results("batting", batting_log, batting_stats, 'pitcher_hand', "Pitcher Hand")

with pitching_results:
    show_results("pitching", pitching_log, pitching_stats, 'batter_hand', "Batter Hand")

    #%% Display Hitting Underlying (swing and Rapsodo data)

with hitting_underlying:
    if len(player_dkhit) == 0 and len(player_raphit) == 0 and len(player_video) == 0:
        st.write('No swing or Rapsodo data for these dates')
    else:
        hitting_charts, hitting_timelines, hitting_videos = st.tabs(["Charts & Data","Timelines","Video"])
        #%% Hitting Charts
        with hitting_charts:
            # Define custom colormap (blue → black → red)
            colors = ["blue", "black", "red"]
            custom_cmap = mcolors.LinearSegmentedColormap.from_list("custom_percentile", colors)

            # Apply gradient only to the Percentile column
            def highlight_percentile(df):
                return df.style.background_gradient(
                    cmap=custom_cmap,
                    subset=['Percentile'],
                    vmin=0,
                    vmax=100
                ).format({'Percentile': '{:.1f}'})

            diamond_kinetics, rapsodo = st.columns(2,gap="large")

            with diamond_kinetics:
                st.subheader("Diamond Kinetics Data",divider = "yellow")

                # Generate dk data
                if len(player_dkhit) < 1:
                    st.write('No Diamond Kinetic Hitting Stats Available')
                else:
                    dk_df = dk_df.round(1)
                    st.dataframe(highlight_percentile(dk_df),
                                hide_index=True,
                                column_config={
                                    'Avg':st.column_config.NumberColumn("Avg", format="%.1f"),
                                    'StD':st.column_config.NumberColumn("StD", format="%.1f"),
                                    'Percentile':st.column_config.NumberColumn("Percentile", format="%.1f")
                                })

            with rapsodo:
                st.subheader("Rapsodo Data",divider = "yellow")
                
                # Generate rapsodo data
                if len(player_raphit) < 1:
                    st.write('No Rapsodo Hitting Stats Available')
                else:
                    ev_max = max(pd.to_numeric(player_raphit['ExitVelocity'], errors='coerce'))
                    ev_avg = round(pd.to_numeric(player_raphit['ExitVelocity'], errors='coerce').mean(), 1)
                    ev_90 = round(np.percentile(pd.to_numeric(player_raphit['ExitVelocity'], errors='coerce').dropna(), 90), 1)
                    rap_df = pd.DataFrame({
                        'Metric': ['Max EV', '90th pct EV', 'Average EV'],
                        'Value': [ev_max, ev_90, ev_avg]
                    })
                    
                    st.dataframe(rap_df, hide_index=True)
        #%% Hitting Timelines
        with hitting_timelines:
            st.subheader("Diamond Kinetics Metric by Date",divider = "yellow")
            if len(player_dkhit) == 0:
                st.write('No Diamond Kinetic Hitting Stats Available')
            else:
                metric_map = {
                    "Hand Speed": ("max_hand_speed_mean", "max_hand_speed_std", "max_hand_speed_pct"),
                    "Barrel Speed": ("max_barrel_speed_mean", "max_barrel_speed_std", "max_barrel_speed_pct"),
                    "Trigger to Impact": ("trigger_to_impact_mean","trigger_to_impact_std","trigger_to_impact_pct"),
                    "Impact Momentum": ("impact_momentum_mean", "impact_momentum_std", "impact_momentum_pct"),
                    "Attack Angle": ("attack_angle_mean", "attack_angle_std", "attack_angle_pct")
                }
                
                metric_select = st.selectbox(
                    "Select Metric",
                    options=list(metric_map.keys()),
                    index=0
                )

                mean_col, std_col, pct_col = metric_map[metric_select]

                fig = make_subplots(specs=[[{"secondary_y": True}]])

                # Primary axis: mean ± std
                fig.add_trace(go.Scatter(
                    x=player_date_dk_stats["created_date"],
                    y=player_date_dk_stats[mean_col],
                    mode="lines+markers",
                    name=f"{metric_select} Average",
                    line=dict(color=DP_GOLD, width=2),
                    marker=dict(size=8),
                    error_y=dict(type="data", array=player_date_dk_stats[std_col], color=DP_GOLD, thickness=1.5, width=4),
                    customdata=np.stack([player_date_dk_stats[std_col], player_date_dk_stats[pct_col]], axis=-1),
                    hovertemplate=(
                        "<b>%{x|%b %d, %Y}</b><br>"
                        f"{metric_select}: " "%{y:.1f} (±%{customdata[0]:.1f})<br>"
                        "Percentile: %{customdata[1]:.0f}"
                        "<extra></extra>"
                    ),
                ), secondary_y=False)

                # Secondary axis: percentile % scale
                fig.add_trace(go.Scatter(
                    x=player_date_dk_stats["created_date"],
                    y=player_date_dk_stats[pct_col],
                    mode="lines+markers",
                    name=f"{metric_select} Percentile",
                    line=dict(color="white", width=1.5, dash="dash"),
                    marker=dict(symbol="square", size=7),
                    hovertemplate=(
                        "<b>%{x|%b %d, %Y}</b><br>"
                        f"{metric_select} Percentile: " "%{y:.0f}"
                        "<extra></extra>"
                    ),
                ), secondary_y=True)

                # Set y limits from class curves
                curve_row = dk_curves_class[
                    dk_curves_class['metric'] == metric_select.lower().replace(" ", "_")
                ].iloc[0]
                dp_plotly_layout(fig, "Date", None, height=420)
                fig.update_yaxes(title_text=metric_select, range=[curve_row["p_1"], curve_row["p_99"]], secondary_y=False)
                fig.update_yaxes(title_text="Percentile (%)", range=[1, 99], showgrid=False, secondary_y=True)
                fig.update_xaxes(tickangle=-45)
                fig.update_layout(legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0))

                st.plotly_chart(fig, theme=None)
        
        #%% Hitting Videos
        with hitting_videos:
            if len(player_hitting_video) == 0:
                st.write("No Hitting Video Available")
            else:
                for _, row in player_hitting_video.iterrows():
                    st.write(f"{row['date']} - {row['view']}:")
                    st.video(row['url'], width=250)

    #%% Display Pitching Underlying (Rapsodo data)

with pitching_underlying:

    exclude_low_intent = st.toggle("Exclude Low Intent Pitches?",value=True)
    (
        pitch_types_player_rappitch,
        player_rappitch,
        pitch_counts,
        pitch_counts_by_date,
        pitch_types_by_date,
        pitch_types_by_date_stats,
        player_rappitch_clean,
        pitch_colors
    ) = prep_rapsodo_pitching_stats()
    if len(player_rappitch) == 0 and len(player_pitching_video) == 0:
        st.write("No Pitching Data Available")
    else:
        charts, timelines, pitching_videos = st.tabs(["Charts & Data","Timelines", "Video"])
        #%% Charts and pitch type data
        with charts:
            plot, table = st.columns(2,gap="large")
            with plot:
                st.subheader("Pitch Shapes by Type", divider="yellow")

                fig = go.Figure()
                theta = np.linspace(0, 2 * np.pi, 100)

                for _, row in pitch_types_player_rappitch.iterrows():
                    hb = row['HB (trajectory)_mean']
                    vb = row['VB (trajectory)_mean']
                    hb_std = row['HB (trajectory)_std']
                    vb_std = row['VB (trajectory)_std']

                    # Dashed ±1σ ellipse for each pitch type
                    fig.add_trace(go.Scatter(
                        x=hb + hb_std * np.cos(theta),
                        y=vb + vb_std * np.sin(theta),
                        mode="lines",
                        line=dict(color=row['color'], dash="dash", width=1.5),
                        hoverinfo="skip",
                        showlegend=False,
                    ))

                    # Average point, labeled, with hover details
                    fig.add_trace(go.Scatter(
                        x=[hb],
                        y=[vb],
                        mode="markers+text",
                        text=[row['Pitch Type']],
                        textposition="middle left",
                        textfont=dict(color="white", size=13),
                        marker=dict(color=row['color'], size=13, line=dict(color="white", width=1)),
                        name=row['Pitch Type'],
                        showlegend=False,
                        customdata=[[
                            row['#'],
                            row['Velocity_mean'],
                            row['Total Spin_mean'],
                            row['Spin Efficiency (release)_mean'],
                            hb_std,
                            vb_std,
                        ]],
                        hovertemplate=(
                            "<b>%{text}</b><br>"
                            "Pitches: %{customdata[0]:.0f}<br>"
                            "Velocity: %{customdata[1]:.1f} mph<br>"
                            "Spin Rate: %{customdata[2]:.0f} rpm<br>"
                            "Spin Efficiency: %{customdata[3]:.1f}%<br>"
                            "H Break: %{x:.1f} in (±%{customdata[4]:.1f})<br>"
                            "V Break: %{y:.1f} in (±%{customdata[5]:.1f})"
                            "<extra></extra>"
                        ),
                    ))

                # Axes lines
                fig.add_hline(y=0, line=dict(color=DP_GOLD, width=1), layer="below")
                fig.add_vline(x=0, line=dict(color=DP_GOLD, width=1), layer="below")

                dp_plotly_layout(fig, "Horizontal Break (in)", "Vertical Break (in)", height=600)
                fig.update_xaxes(range=[-30, 30], dtick=10)
                fig.update_yaxes(range=[-30, 30], dtick=10, scaleanchor="x", scaleratio=1)

                st.plotly_chart(fig, theme=None)

            with table:
                pitch_types_player_rappitch.rename(columns = {
                    "Spin Efficiency (release)_mean": "Spin Efficiency",
                    "HB (trajectory)_mean": "H Break",
                    "VB (trajectory)_mean": "V Break",
                    "Velocity_mean": "Velocity",
                    "Total Spin_mean": "Spin Rate"
                }, inplace=True)

                # Function to apply color styling
                def color_pitch_type(val):
                    color = pitch_colors.get(val, "#000000")  # fallback color if missing
                    text_color = "black" if val in ["Other", "-"] else "white"
                    return f"background-color: {color}; color: {text_color}; font-weight: bold;"

                # Apply styling to the dataframe
                # Apply styling to the dataframe
                style_df = (
                    pitch_types_player_rappitch.style
                    .applymap(color_pitch_type, subset=["Pitch Type"])  # keep your original coloring
                    .set_table_styles([
                        {'selector': 'th', 'props': [('color', 'white'), ('font-weight', 'bold')]}  # header text
                    ])
                )

                st.subheader("Pitch Stats", divider = "yellow")
                st.dataframe(style_df,
                            hide_index = True,
                            column_order=("Pitch Type",
                                        "#",
                                        "Velocity",
                                        "Spin Rate",
                                        "Spin Efficiency",
                                        "H Break",
                                        "V Break"),
                            column_config={
                                "#": st.column_config.NumberColumn("#", format="%.0f"),
                                "H Break": st.column_config.NumberColumn("H Break", format="%.1f"),
                                "V Break": st.column_config.NumberColumn("V Break", format="%.1f"),
                                "Velocity": st.column_config.NumberColumn("Velocity", format="%.1f"),
                                "Spin Rate": st.column_config.NumberColumn("Spin Rate", format="%.0f"),
                                "Spin Efficiency": st.column_config.NumberColumn("Spin Efficiency", format="%.2f%%"),
                                }
                            )

                st.subheader("Release Data by Pitch Type", divider = "yellow")    
                fig_release = go.Figure()

                for _, row in pitch_types_player_rappitch.iterrows():
                    fig_release.add_trace(go.Scatter(
                        x=[row['Release Side_mean']],
                        y=[row['Release Height_mean']],
                        mode="markers",
                        marker=dict(color=row['color'], size=13, line=dict(color="white", width=1)),
                        name=row['Pitch Type'],
                        showlegend=False,
                        customdata=[[row['Pitch Type'], row['#'], row['Release Angle_mean']]],
                        hovertemplate=(
                            "<b>%{customdata[0]}</b><br>"
                            "Pitches: %{customdata[1]:.0f}<br>"
                            "Release Side: %{x:.2f} ft<br>"
                            "Release Height: %{y:.2f} ft<br>"
                            "Release Angle: %{customdata[2]:.1f}°"
                            "<extra></extra>"
                        ),
                    ))

                # Axis line yellow
                fig_release.add_vline(x=0, line=dict(color=DP_GOLD, width=1), layer="below")

                dp_plotly_layout(fig_release, "Release Side (ft)", "Release Height (ft)", height=300)
                fig_release.update_xaxes(range=[-3, 3])
                fig_release.update_yaxes(range=[3, 7], dtick=1)

                st.plotly_chart(fig_release, theme=None)
        #%% Pitching Timelines
        with timelines:
            st.subheader("Pitch Velocity by Date",divider = "yellow")
            # Filter pitch types to only those available in dataset
            available_pitch_types = sorted(pitch_types_by_date['Pitch Type'].unique())

            pitch_filter = st.multiselect(
                "Select Pitch Types",
                options=available_pitch_types,
                default=available_pitch_types
            )

            # Filter dataset to selected pitch types
            filtered_data = pitch_types_by_date[
                pitch_types_by_date['Pitch Type'].isin(pitch_filter)
            ]

            fig_vel = go.Figure()

            # Plot per pitch type with colors & ± std error bars
            for pitch in pitch_filter:
                subset = filtered_data[filtered_data['Pitch Type'] == pitch]
                if subset.empty:
                    continue
                color = subset['color'].iloc[0]

                fig_vel.add_trace(go.Scatter(
                    x=subset['Date'],
                    y=subset['Velocity_mean'],
                    mode="lines+markers",
                    name=pitch,
                    line=dict(color=color, width=2),
                    marker=dict(size=8),
                    error_y=dict(type="data", array=subset['Velocity_std'], color=color, thickness=1.5, width=4),
                    customdata=np.stack([
                        subset['Velocity_std'],
                        subset['#'],
                        subset['Total Spin_mean'],
                    ], axis=-1),
                    hovertemplate=(
                        f"<b>{pitch}</b> " "· %{x|%b %d, %Y}<br>"
                        "Velocity: %{y:.1f} mph (±%{customdata[0]:.1f})<br>"
                        "Pitches: %{customdata[1]:.0f}<br>"
                        "Spin Rate: %{customdata[2]:.0f} rpm"
                        "<extra></extra>"
                    ),
                ))

            dp_plotly_layout(fig_vel, "Date", "Velocity (mph)", height=420)
            fig_vel.update_yaxes(range=[60, 95])

            st.plotly_chart(fig_vel, theme=None)
        
        #%% Pitching Video
        with pitching_videos:
            if len(player_pitching_video) == 0:
                st.write("No Pitching Video Available")
            else:
                for _, row in player_pitching_video.iterrows():
                    st.write(f"{row['date']} - {row['view']} - {row['pitch_type']}:")
                    st.video(row['url'], width=250)
