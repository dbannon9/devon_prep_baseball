#%% Imports

import streamlit as st
from st_supabase_connection import SupabaseConnection
from auth_utils import require_user, STAFF
from db_utils import fetch_all
import batting_stats
import pitching_stats
import results_view
from swing_percentiles import NEW_GRADE_MONTH
import pandas as pd
import numpy as np
from datetime import date, time, datetime
import math
from decimal import Decimal
import os
import matplotlib.pyplot as plt
import matplotlib.colors as mcolors
from matplotlib.ticker import MultipleLocator
from dateutil.relativedelta import relativedelta

#%% Connect to Supabase
db = st.connection("supabase",type=SupabaseConnection)

#%% Check login and user type
current_user = require_user(db, STAFF)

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
players = fetch_table_data('players')
rapsodo_hitting = fetch_table_data('rapsodo_hitting')
rapsodo_pitching = fetch_table_data('rapsodo_pitching')
swings = fetch_table_data('swings')
dk_curves = fetch_table_data('dk_curves')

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

#%% Leaderboard Page

st.title("Team Leaderboards")

batting_log, pitching_log, game_info = results_view.load_game_logs(db.client)
all_games = pd.concat([batting_log[['season', 'level']], pitching_log[['season', 'level']]]).drop_duplicates()
years = sorted(all_games['season'].unique(), reverse=True)
levels = [level for level in batting_stats.LEVEL_ORDER if level in set(all_games['level'])]

with st.container(border=True):
    year_box, level_box, classes_box, inactive_box = st.columns([1.3, 1.7, 5, 2], vertical_alignment="bottom")
    year_select = year_box.selectbox("Year", [*years, "All"], help="For the Results tabs. The Underlying tabs go by date.")
    level_select = level_box.selectbox("Level", ["All", *levels], index=1 if levels else 0,     # Varsity comes first
                                       help="For the Results tabs. Swing and Rapsodo data has no level.")
    classes_select = classes_box.multiselect("Current Classes", options=active_classes, default=active_classes)
    inactive_toggle = inactive_box.toggle("Include inactive players", value=False)

# Leaving the classes empty means all four. Inactive players have no class to pick, so the toggle alone adds them.
players_reset = players_show.reset_index()
in_class = players_reset['class'].isin(classes_select or active_classes)
filtered_players = players_reset[in_class | (~players_reset['active'] & inactive_toggle)]

#%% Create Tabs
# Made up front because the data prep below needs the dates picked inside them

def select_dates(key):
    today = date.today()
    school_year_start = date(today.year - (today.month < NEW_GRADE_MONTH), NEW_GRADE_MONTH, 1)
    dates_select = st.date_input("Select Dates",
                                 value=[school_year_start, today],
                                 max_value=today+relativedelta(days=1),
                                 key=key,
                                 help="Starts on this school year (from July 1). Pick any range, even across years."
                                 )
    # Mid-change, only the first date is picked
    end = dates_select[1] if len(dates_select) == 2 else today
    return pd.to_datetime(dates_select[0]), pd.to_datetime(end)

hitting, pitching = st.tabs(["Hitting", "Pitching"])

with hitting:
    st.header("Hitting Leaders", divider="yellow")
    hitting_results, hitting_underlying = st.tabs(["Results", "Underlying"])
    with hitting_underlying:
        hitting_start, hitting_end = select_dates("hitting_dates")

with pitching:
    st.header("Pitching Leaders", divider="yellow")
    pitching_results, pitching_underlying = st.tabs(["Results", "Underlying"])
    with pitching_underlying:
        pitching_start, pitching_end = select_dates("pitching_dates")

#%% Game Results

def show_results(kind, log, stats, hand_field, hand_label, minimum, rates_sort, standard_sort):
    """Leaderboards from game data. `minimum` is (label, column, default, size of one unit in that column)."""
    if log.empty:
        st.write("No Game Data Available")
        return

    panel = st.expander("Filters and splits")
    minimum_box, *boxes = panel.columns([1.6, 3, 3, 3, 2.5], vertical_alignment="bottom")
    label, column, default, unit = minimum
    least = minimum_box.number_input(label, min_value=0, value=default, key=f"{kind}_minimum",
                                     help="Only for the Rates table. Standard shows everyone.")
    def in_top_box(log):
        log = log[log['player_id'].isin(filtered_players['id'])]
        if year_select != "All":
            log = log[log['season'] == year_select]
        return log if level_select == "All" else log[log['level'] == level_select]

    log, split_levels, split_counts, standard = results_view.filter_games(
        log, game_info, kind, stats, {'home_away': "Home / Away"}, (hand_field, hand_label), panel, boxes,
        "Gives each player a row for every level he played at. Set Level to All to use it.",
        scope=in_top_box, can_split=level_select == "All")
    if split_counts:
        log = log[log['count_group'].notna()]
    if log.empty:
        st.write("No games match these filters")
        return

    leaders = batting_stats.leaderboard(log, stats.summarize, players_show, None if year_select == "All" else year_select,
                                        split_levels, split_counts)
    labels = ['Player', 'Class', 'Level', *(['Count'] if split_counts else [])]
    options = {'pinned': ['Player'], 'help': {'Class': "Today's class" if year_select == "All" else "Class during that season"}}

    qualified = leaders[leaders[column] >= least * unit].sort_values(rates_sort, ascending=False)
    results_view.show_table("Rates", qualified, stats, stats.RATE_COLUMNS, labels, **options)
    results_view.show_table("Standard", leaders.sort_values(standard_sort, ascending=False), stats,
                            standard, labels, **options)

with hitting_results:
    show_results("batting", batting_log, batting_stats, 'pitcher_hand', "Pitcher Hand", ("Min PA", 'PA', 10, 1), 'OPS', 'PA')

with pitching_results:      # innings are kept as outs
    show_results("pitching", pitching_log, pitching_stats, 'batter_hand', "Batter Hand", ("Min IP", 'IP', 5, 3), 'K%', 'IP')

#%% Prepare DK Data


# filter data by dates selected
swings['created_date'] = pd.to_datetime(swings['created_date'], errors='coerce')
filtered_swings = swings[
    (swings['created_date'] >= pd.to_datetime(hitting_start)) & 
    (swings['created_date'] <= pd.to_datetime(hitting_end)) &
    (swings['player_id'].isin(filtered_players['id']))
]

# merge for id purposes
dkhit = filtered_swings.merge(filtered_players,left_on='player_id', right_on='id', how='left')

# group by id
dkhit_group = dkhit.groupby('player_id').agg(
    hand_speed_max=('max_hand_speed', 'max'),
    hand_speed_avg=('max_hand_speed', 'mean'),
    hand_speed_90=('max_hand_speed', lambda x: np.percentile(x, 90)),
    hand_speed_std=('max_hand_speed', 'std'),

    barrel_speed_max=('max_barrel_speed', 'max'),
    barrel_speed_avg=('max_barrel_speed', 'mean'),
    barrel_speed_90=('max_barrel_speed', lambda x: np.percentile(x, 90)),
    barrel_speed_std=('max_barrel_speed', 'std'),

    attack_angle_avg=('attack_angle', 'mean'),
    attack_angle_std=('attack_angle', 'std'),

    impact_momentum_avg=('impact_momentum', 'mean'),
    impact_momentum_std=('impact_momentum', 'std'),

    trigger_to_impact_avg=('trigger_to_impact', 'mean'),
    trigger_to_impact_std=('trigger_to_impact', 'std'),

    hand_cast_avg=('hand_cast', 'mean'),
    hand_cast_std=('hand_cast', 'std'),

    barrel_x_avg=('barrel_x', 'mean'),
    barrel_x_std=('barrel_x', 'std'),

    barrel_y_avg=('barrel_y', 'mean'),
    barrel_y_std=('barrel_y', 'std'),

    barrel_z_avg=('barrel_z', 'mean'),
    barrel_z_std=('barrel_z', 'std')
).reset_index()

# join full_name back on
dkhit_group = dkhit_group.merge(
    filtered_players[['id', 'full_name', 'class']], 
    left_on='player_id',
    right_on='id',
    how='left'
)

# column rename
dkhit_group.rename(columns={
    'full_name': 'Player',
    'class': 'Class',

    'hand_speed_max': 'Max Hand Speed',
    'hand_speed_avg': 'Avg Hand Speed',
    'hand_speed_90': '90p Hand Speed',
    'hand_speed_std': 'Std Hand Speed',

    'barrel_speed_max': 'Max Barrel Speed',
    'barrel_speed_avg': 'Avg Barrel Speed',
    'barrel_speed_90': '90p Barrel Speed',
    'barrel_speed_std': 'Std Barrel Speed',

    'attack_angle_avg': 'Avg Attack Angle',
    'attack_angle_std': 'Std Attack Angle',

    'impact_momentum_avg': 'Avg Impact',
    'impact_momentum_std': 'Std Impact',

    'trigger_to_impact_avg': 'Avg Trigger',
    'trigger_to_impact_std': 'Std Trigger',

    'hand_cast_avg': 'Avg Hand Cast',
    'hand_cast_std': 'Std Hand Cast',

    'barrel_x_avg': 'Avg Barrel X',
    'barrel_x_std': 'Std Barrel X',

    'barrel_y_avg': 'Avg Barrel Y',
    'barrel_y_std': 'Std Barrel Y',

    'barrel_z_avg': 'Avg Barrel Z',
    'barrel_z_std': 'Std Barrel Z'
}, inplace=True)

dkhit_group.sort_values(by='Avg Barrel Speed', ascending=False, inplace=True)
dkhit_group = dkhit_group.round(2)

#%% Prepare Rapsodo Hitting Data

# filter data by dates selected
rapsodo_hitting['Date'] = pd.to_datetime(rapsodo_hitting['Date'], errors='coerce')
filtered_rapsodo_hitting = rapsodo_hitting[
    (rapsodo_hitting['Date'] >= pd.to_datetime(hitting_start)) & 
    (rapsodo_hitting['Date'] <= pd.to_datetime(hitting_end))
]

# merge for id purposes
raphit = filtered_rapsodo_hitting.merge(filtered_players,left_on='Player ID', right_on='rapsodo_id', how='left')
raphit['ExitVelocity'] = pd.to_numeric(raphit['ExitVelocity'], errors='coerce')[raphit['ExitVelocity']!="-"]

# group by id
raphit_group = raphit.groupby('rapsodo_id').agg(
    ExitVelocity_max=('ExitVelocity', 'max'),
    ExitVelocity_avg=('ExitVelocity', 'mean'),
    ExitVelocity_90th_percentile=('ExitVelocity', lambda x: np.percentile(x, 90))
).reset_index()

# join full_name back on
raphit_group = raphit_group.merge(
    players_show[['rapsodo_id', 'full_name', 'class']], 
    on='rapsodo_id', 
    how='left'
)

# col rename
raphit_group.rename(columns={
    'full_name': 'Player',
    'class': 'Class',
    'ExitVelocity_max': 'Max EV',
    'ExitVelocity_avg': 'Average EV',
    'ExitVelocity_90th_percentile': '90th pct EV',
}, inplace=True)

# sort
raphit_group.sort_values(by='Average EV', ascending=False, inplace=True)

# Define custom colormap (deep navy replacing white)
colors = ["blue", "black", "red"]  # Adjust as needed
custom_cmap = mcolors.LinearSegmentedColormap.from_list("custom_coolwarm", colors)

# Function to apply color gradient
def highlight_ev(df):
    return df.style.background_gradient(
        cmap=custom_cmap,  # Use the custom colormap
        subset=['Max EV', 'Average EV', '90th pct EV']
    ).format({'Max EV': '{:.1f}', 'Average EV': '{:.1f}', '90th pct EV': '{:.1f}'})

#%% Prepare Rapsodo Pitching Data

# Merge player data
rappitch = rapsodo_pitching.merge(
    filtered_players, left_on='Player ID', right_on='rapsodo_id', how='inner'
).rename(columns={'id': 'player_id'})

# Convert Date
rappitch['Date'] = pd.to_datetime(rappitch['Date'], errors='coerce')
rappitch = rappitch[
    (rappitch['Date'] >= pd.to_datetime(pitching_start)) &
    (rappitch['Date'] <= pd.to_datetime(pitching_end))
]

# Clean up data (no need to filter by pitch type)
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

# Convert to numeric
for col in numeric_cols:
    rappitch[col] = pd.to_numeric(rappitch[col], errors='coerce')

# Group by player
player_release_stats = (
    rappitch
    .groupby('full_name')[['Release Side', 'Release Height']]
    .agg(['mean'])
    .reset_index()
)

# Flatten multi-index columns
player_release_stats.columns = ['_'.join(col).rstrip('_') for col in player_release_stats.columns.values]


#%% Display Hitting Underlying

with hitting_underlying:

    # DK first

    st.subheader("Diamond Kinetics Leaderboard",divider = "yellow")
    if len(dkhit_group) == 0:
        st.write("No Data Available for Selected Dates and Classes")
    else:
        st.dataframe(dkhit_group[['Player', 'Class', 'Avg Attack Angle', 'Std Attack Angle', 'Avg Barrel Speed', 'Std Barrel Speed', 'Avg Hand Speed', 'Std Hand Speed', 'Avg Trigger', 'Std Trigger', 'Avg Impact','Std Impact']],
                        hide_index=True,
                        column_config={
                            "Player": st.column_config.Column(pinned=True),
                            "Avg Attack Angle": st.column_config.NumberColumn("Avg Attack Angle", format="%.2f"),
                            "Std Attack Angle": st.column_config.NumberColumn("Std Attack Angle", format="%.2f"),
                            "Avg Barrel Speed": st.column_config.NumberColumn("Avg Barrel Speed", format="%.2f"),
                            "Std Barrel Speed": st.column_config.NumberColumn("Std Barrel Speed", format="%.2f"),
                            "Avg Hand Speed": st.column_config.NumberColumn("Avg Hand Speed", format="%.2f"),
                            "Std Hand Speed": st.column_config.NumberColumn("Std Hand Speed", format="%.2f"),
                            "Avg Trigger": st.column_config.NumberColumn("Avg Trigger", format="%.2f"),
                            "Std Trigger": st.column_config.NumberColumn("Std Trigger", format="%.2f"),
                            "Avg Impact": st.column_config.NumberColumn("Avg Impact", format="%.2f"),
                            "Std Impact": st.column_config.NumberColumn("Std Impact", format="%.2f"),
                        },
        )

    #%% Display scatter of barrel speed vs trigger

    st.subheader("Barrel Speed vs. Trigger to Impact", divider="yellow")
    show_names = st.toggle("Show Player Names?",value=True)

    batspeed_fig, ax = plt.subplots(figsize=(10, 5))
    batspeed_fig.patch.set_facecolor("#000e29")
    ax.set_facecolor("#000e29")

    # Scatter plot
    ax.scatter(
        dkhit_group['Avg Trigger'],
        dkhit_group['Avg Barrel Speed'],
        color="#f1d71c",
        edgecolor="white",
        s=90,
        alpha=0.9,
        zorder=5
    )

    # Optional labels
    for _, row in dkhit_group.iterrows():
        if show_names:
            ax.text(
                row['Avg Trigger'],
                row['Avg Barrel Speed'],
                row['Player'],
                fontsize=10,
                color="white",
                ha="left",
                va="bottom",
                alpha=0.9
            )

    # Lock Axes
    ax.set_ylim(45, 70)
    ax.set_xlim(150, 240)

    # Define middle points for quadrants
    x_mid = dkhit_group['Avg Trigger'].median()  # or a fixed value
    y_mid = dkhit_group['Avg Barrel Speed'].median()

    # Draw vertical and horizontal lines
    ax.axvline(x_mid, color="white", linestyle="--", linewidth=1.2)
    ax.axhline(y_mid, color="white", linestyle="--", linewidth=1.2)

    # Color quadrants (light alpha so points still visible)
    ax.fill_betweenx([y_mid, 75], ax.get_xlim()[0], x_mid, color="#1b7e00", alpha=0.3)  # Top left
    ax.fill_betweenx([y_mid, 75], x_mid, ax.get_xlim()[1], color="#f1d71c", alpha=0.3)  # Top right
    ax.fill_betweenx([45, y_mid], x_mid, ax.get_xlim()[1], color="#ff0000", alpha=0.3)  # Bottom right
    ax.fill_betweenx([45, y_mid], ax.get_xlim()[0], x_mid, color="#f1d71c", alpha=0.3)  # Bottom left

    # Offsets to keep text inside the plot
    offset_x = 2   # units of X-axis (ms)
    offset_y = 1   # units of Y-axis (mph)

    ax.text(150 + offset_x, 70 - offset_y, "Short and Powerful", color="white", fontsize=8, weight="bold", ha="left", va="top") # Top-left
    ax.text(240 - offset_x, 70 - offset_y, "Powerful, but Lacking Quickness", color="white", fontsize=8, weight="bold", ha="right", va="top") # Top-right
    ax.text(240 - offset_x, 45 + offset_y, "Long and Slow", color="white", fontsize=8, weight="bold", ha="right", va="bottom") # Bottom-right
    ax.text(150 + offset_x, 45 + offset_y, "Quick to the Ball, but Lacking Impact", color="white", fontsize=8, weight="bold", ha="left", va="bottom") # Bottom-left

    # Labels
    ax.set_xlabel("Avg Trigger (ms)", color="white", fontsize=14, labelpad=10)
    ax.set_ylabel("Avg Barrel Speed (mph)", color="white", fontsize=14, labelpad=10)

    # Grid & ticks
    ax.grid(True, color="lightgray", linestyle="--", linewidth=0.5, alpha=0.5)
    ax.tick_params(colors="white", labelsize=12)

    # Spines
    for spine in ax.spines.values():
        spine.set_color("white")

    # Render
    st.pyplot(batspeed_fig, use_container_width=True)


    #%% Rapsodo Hitting

    # st.subheader("Rapsodo Leaderboard", divider = "yellow")
    # if len(raphit_group) == 0:
    #     st.write("No Data Available for Selected Dates and Classes")
    # else:
    #     st.dataframe(
    #         highlight_ev(raphit_group[['Player', 'Class', 'Average EV', '90th pct EV', 'Max EV']]),
    #         hide_index=True,
    #     )

    #%% Show definitions doc

    st.subheader("Diamond Kinetics Data Definitions", divider = "yellow")
    st.pdf(r'app/documents/dk_definitions.pdf',height=600)


#%% Display Pitching Underlying

with pitching_underlying:
    # Rapsodo Pitching
    st.subheader("Release Points by Pitcher", divider="yellow")
    if len(player_release_stats) == 0:
        st.write("No Data Available for Selected Dates and Classes")
    else:
        chart, table = st.columns(2,gap='large')

        with chart:

                # Create figure
                fig_release, ax_release = plt.subplots(figsize=(8, 3))
                fig_release.patch.set_facecolor("#000e29")
                ax_release.set_facecolor("#000e29")

                # Scatter plot: X = Release Side, Y = Release Height
                ax_release.scatter(
                    player_release_stats['Release Side_mean'],
                    player_release_stats['Release Height_mean'],
                    color="#f1d71c",
                    edgecolor="white",
                    s=80,
                    zorder=3
                )

                # Add player names next to points
                for _, row in player_release_stats.iterrows():
                    ax_release.text(
                        row['Release Side_mean'] + 0.05,  # small offset
                        row['Release Height_mean'],
                        row['full_name'],
                        color='white',
                        fontsize=10,
                        va='center'
                    )

                # Axes limits
                ax_release.set_xlim(-3, 3)
                ax_release.set_ylim(3, 7)
                ax_release.yaxis.set_major_locator(MultipleLocator(1))

                # Axis line and grid
                ax_release.axvline(0, color="#f1d71c", linewidth=0.8)
                ax_release.grid(True, color='lightgray', linestyle='--', linewidth=0.5)
                ax_release.tick_params(colors='white', labelsize=12)

                # Labels
                ax_release.set_xlabel('Release Side (ft)', color='white', fontsize=14, labelpad=10)
                ax_release.set_ylabel('Release Height (ft)', color='white', fontsize=14, labelpad=10)

                # White spines
                for spine in ax_release.spines.values():
                    spine.set_color('white')

                # Display in Streamlit
                st.pyplot(fig_release)

        with table:
            player_release_stats.rename(columns = {
                "full_name": "Player",
                "Release Side_mean": "Release Side",
                "Release Height_mean": "Release Height"
            }, inplace=True)
            st.dataframe(player_release_stats,
                        hide_index = True,
                        column_order=("Player",
                                    "Release Side",
                                    "Release Height"),
                        column_config={
                        "Release Side": st.column_config.NumberColumn("Release Side", format="%.1f"),
                        "Release Height": st.column_config.NumberColumn("Release Height", format="%.1f"),
                        }
                        )
