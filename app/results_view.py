"""The game results filters and tables shared by the Player Summary and Leaderboards pages."""

import streamlit as st

import batting_stats
import game_list
import pitching_stats
from db_utils import fetch_all


ALL_COUNTS = [f'{balls}-{strikes}' for balls in range(4) for strikes in range(3)]


# Kept for five minutes so changing a filter doesn't reload every pitch
@st.cache_data(ttl=300, show_spinner="Loading game stats...")
def load_game_logs(_client):
    games, plate_appearances, pitches, players = [
        fetch_all(_client, t) for t in ("games", "plate_appearances", "pitches", "players")]
    batting, _ = batting_stats.batting_log(games, plate_appearances, pitches, players)
    return batting, pitching_stats.pitching_log(games, plate_appearances, pitches), game_list.game_table(games)


def filter_games(log, games, key, stats, filters, hand, panel, boxes, split_help, scope=None, can_split=True):
    """Draw every game filter and return (log, split levels?, split counts?, columns for the Standard table).

    `panel` is the expander that holds the filters. In it, `boxes` get a multiselect for each of `filters`
    ({log column: label}), `hand` (column, label) and the count, in that order. The game picker and the toggles share
    the row below. What's picked, and any notes, go under the panel so they show when it's closed. `scope` narrows the
    log by choices made elsewhere.
    """
    *filter_boxes, count_box = boxes
    hand_field, hand_label = hand
    # Leaving a filter empty means everything
    picks = {field: col.multiselect(label, sorted(log[field].dropna().unique()), placeholder="All", key=f"{key}_{field}")
             for col, (field, label) in zip(filter_boxes, {**filters, hand_field: hand_label}.items())}
    counts = count_box.multiselect("Count", [*stats.COUNT_GROUPS, *ALL_COUNTS], placeholder="All", key=f"{key}_count",
                                   help="The count the at bat ended on (balls-strikes). " + "; ".join(
                                       f"{name}: {', '.join(group)}" for name, group in stats.COUNT_GROUPS.items()))
    games_column, toggle_column = panel.columns([4, 5], vertical_alignment="bottom")
    games_box = games_column.container(horizontal=True, vertical_alignment="bottom")
    toggle_box = toggle_column.container(horizontal=True, horizontal_alignment="right")
    split_levels = toggle_box.toggle("Split levels", key=f"{key}_split_levels", help=split_help, disabled=not can_split)
    split_counts = toggle_box.toggle("Split counts", key=f"{key}_split_counts",
                                     help="Adds Ahead, Even and Behind rows, by the count each at bat ended on")
    scrimmages = toggle_box.toggle("Include scrimmages", value=True, key=f"{key}_scrimmages")

    if scope:
        log = scope(log)
    if not scrimmages:
        log = log[~log['is_scrimmage'].astype(bool)]
    hands = picks.pop(hand_field)
    for field, picked in picks.items():
        if picked:
            log = log[log[field].isin(picked)]

    log, games_picked, missing = pick_games(log, games, key, games_box)
    unknown = []
    if hands:
        unknown = game_list.games_without_hands(log, hand_field, 'PA' if 'PA' in log else 'TBF')
        log = log[log[hand_field].isin(hands)]
    active = [*(value for picked in (*picks.values(), hands, counts) for value in picked), *games_picked]
    active += [name for name, on in (("Split levels", split_levels and can_split), ("Split counts", split_counts),
                                     ("No scrimmages", not scrimmages)) if on]
    if active:
        st.caption(":material/filter_alt: " + ", ".join(active))
    if missing:
        show_note("Stats don't include", missing)
    if len(unknown):
        show_note("L/R splits unavailable for", games.loc[games.index.isin(unknown), 'label'])
    if counts:
        picked = {c for pick in counts for c in stats.COUNT_GROUPS.get(pick, [pick])}
        log = log[log['count'].isin(picked)]
    return log, split_levels and can_split, split_counts, standard_columns(stats, bool(hands), bool(counts) or split_counts)


def show_note(text, labels):
    short, full = game_list.list_games(labels)
    st.caption(f":material/info: {text} {short}", help=full)


def pick_games(log, games, key, box):
    """Presets and a list where a click leaves a game out. Games left out stay out when the other filters change.

    Returns (log, what's picked, missing games to mention).
    """
    preset = box.segmented_control("Games", ["All", "Conference", "Non-Conference"], default="All", key=f"{key}_preset")
    pool = games[games.index.isin(log['game_id'])]
    if preset in ("Conference", "Non-Conference"):
        pool = pool[pool['conference'] == (preset == "Conference")]
    log = log[log['game_id'].isin(pool.index)]
    if pool.empty:
        return log, [f"{preset} games"] if preset in ("Conference", "Non-Conference") else [], []

    left_out = st.session_state.setdefault(f"{key}_left_out", set())
    # The box needs a new key whenever its list changes, or Streamlit would reset it to an old list
    box_key = f"{key}_games_{hash(tuple(pool.index))}"

    def remember():
        left_out.difference_update(pool.index)
        left_out.update(set(pool.index) - set(st.session_state[box_key]))

    def pick(ids):
        st.session_state[box_key] = ids
        remember()

    # A popover because Streamlit doesn't allow an expander inside another one
    with box.popover("Games included"):
        with st.container(horizontal=True):
            st.button("Select all", key=f"{box_key}_all", on_click=pick, args=(list(pool.index),))
            st.button("Clear all", key=f"{box_key}_none", on_click=pick, args=([],))
        # Set here rather than with `default`, which Streamlit warns about once the buttons have changed the value
        st.session_state.setdefault(box_key, [g for g in pool.index if g not in left_out])
        included = st.pills("Games included", list(pool.index), selection_mode="multi", format_func=pool['label'].get,
                            key=box_key, on_change=remember, label_visibility="collapsed")
    picked = [f"{preset} games"] if preset in ("Conference", "Non-Conference") else []
    if len(included) < len(pool):
        picked.append(f"{len(included)} of {len(pool)} games")
    # None of the missing games are conference games
    missing = game_list.missing_games(log, games) if preset != "Conference" else []
    return log[log['game_id'].isin(included)], picked, missing


def standard_columns(stats, by_hand, by_count):
    """Leave out what can't be split: a win isn't for righties or lefties, and a steal has no final count."""
    left_out = list(getattr(stats, 'GAME_COUNTS', [])) if by_hand or by_count else []
    if by_count:
        left_out += getattr(stats, 'RUNNING_COLUMNS', [])
    columns = [c for c in stats.COUNTING_COLUMNS if c not in left_out]
    if by_count and 'IP' in columns:        # few innings end up in each count, so show the batters too
        columns.insert(columns.index('IP'), 'TBF')
    return columns


# Streamlit unpins everything if the pinned columns' set widths pass 60% of the table (100 each if not set).
# These widths and short class names keep all three pinned on a phone.
PINNED_WIDTHS = {'Season': 75, 'Class': 50, 'Level': 75}
SHORT_CLASS = {'Freshman': 'Fr', 'Sophomore': 'So', 'Junior': 'Jr', 'Senior': 'Sr', 'Middle': 'MS'}


def show_table(title, table, stats, columns, labels, pinned, help=None):
    """`labels` are the columns before the stats. Those in `pinned` stay put when the table scrolls sideways."""
    help = {**stats.STAT_HELP, **(help or {})}
    table = table.assign(Class=table['Class'].replace(SHORT_CLASS))
    st.subheader(title, divider="yellow")
    st.dataframe(
        batting_stats.style_table(table[[*labels, *columns]]),
        hide_index=True,
        # Show a player's whole table: the default height hides the Total once counts are split
        height=35 * (len(table) + 1) + 3 if 'Season' in labels else 'auto',
        column_config={c: st.column_config.Column(help=help.get(c), pinned=c in pinned,
                                                  width=PINNED_WIDTHS.get(c) if c in pinned else None)
                       for c in [*labels, *columns]},
    )
