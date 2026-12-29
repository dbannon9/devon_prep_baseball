"""The game results filters and tables shared by the Player Summary and Leaderboards pages."""

import streamlit as st

import batting_stats
import pitching_stats
from db_utils import fetch_all


# Kept for five minutes so changing a filter doesn't reload every pitch
@st.cache_data(ttl=300, show_spinner="Loading game stats...")
def load_game_logs(_client):
    games, plate_appearances, pitches, players = [
        fetch_all(_client, t) for t in ("games", "plate_appearances", "pitches", "players")]
    batting, _ = batting_stats.batting_log(games, plate_appearances, pitches, players)
    return batting, pitching_stats.pitching_log(games, plate_appearances, pitches)


def filter_games(log, key, filters, boxes, split_help, can_split=True):
    """Draw a multiselect for each of `filters` ({log column: label}) in `boxes`, then the toggles in the last box.

    Returns (log, split levels?).
    """
    *filter_boxes, toggle_box = boxes
    for col, (field, label) in zip(filter_boxes, filters.items()):
        # Leaving a filter empty means everything
        picked = col.multiselect(label, sorted(log[field].dropna().unique()), placeholder="All", key=f"{key}_{field}")
        if picked:
            log = log[log[field].isin(picked)]
    split_levels = toggle_box.toggle("Split levels", key=f"{key}_split_levels", help=split_help, disabled=not can_split)
    if not toggle_box.toggle("Include scrimmages", value=True, key=f"{key}_scrimmages"):
        log = log[~log['is_scrimmage'].astype(bool)]
    return log, split_levels and can_split


def standard_columns(stats, split_by_hand):
    """A win can't be split between righties and lefties, so drop whole-game stats when a hand is picked."""
    whole_game = getattr(stats, 'GAME_COUNTS', []) if split_by_hand else []
    return [c for c in stats.COUNTING_COLUMNS if c not in whole_game]


# Streamlit unpins everything if the pinned columns' set widths pass 60% of the table (100 each if not set).
# These widths and short class names keep all three pinned on a phone.
PINNED_WIDTHS = {'Season': 65, 'Class': 50, 'Level': 75}
SHORT_CLASS = {'Freshman': 'Fr', 'Sophomore': 'So', 'Junior': 'Jr', 'Senior': 'Sr', 'Middle': 'MS'}


def show_table(title, table, stats, columns, labels, pinned, help=None):
    """`labels` are the columns before the stats. Those in `pinned` stay put when the table scrolls sideways."""
    help = {**stats.STAT_HELP, **(help or {})}
    table = table.assign(Class=table['Class'].replace(SHORT_CLASS))
    st.subheader(title, divider="yellow")
    st.dataframe(
        batting_stats.style_table(table[[*labels, *columns]]),
        hide_index=True,
        column_config={c: st.column_config.Column(help=help.get(c), pinned=c in pinned,
                                                  width=PINNED_WIDTHS.get(c) if c in pinned else None)
                       for c in [*labels, *columns]},
    )
