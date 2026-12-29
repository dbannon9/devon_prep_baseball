import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import game_list as gl

GAMES = [
    {'id': 1, 'date': '2025-03-15', 'level': 'Varsity', 'opponent_name': "Cardinal O'Hara Varsity Lions Varsity",
     'is_devon_home': True, 'is_in_conference': True},
    {'id': 2, 'date': '2025-04-02', 'level': 'Junior Varsity', 'opponent_name': 'La Salle College Junior Varsity',
     'is_devon_home': False, 'is_in_conference': False},
    {'id': 3, 'date': '2026-03-10', 'level': 'Varsity', 'opponent_name': 'Father Judge', 'is_devon_home': True,
     'is_in_conference': True, 'is_scrimmage': True},
]


def test_game_table():
    table = gl.game_table(GAMES)
    assert table['label'].to_dict() == {3: '3/10/26 vs Father Judge', 2: '4/2/25 @ La Salle College (JV)', 1: "3/15/25 vs Cardinal O'Hara"}
    assert list(table.index) == [3, 2, 1]
    assert table['conference'].to_dict() == {1: True, 2: False, 3: False}       # a scrimmage isn't a conference game
    assert gl.game_table([]).empty


def test_missing_games_only_for_what_is_shown_and_not_loaded():
    table = gl.game_table(GAMES)
    log = pd.DataFrame({'season': [2025, 2026], 'level': ['Junior Varsity', 'Varsity']})
    assert gl.missing_games(log, table) == ["3/26/25 vs St. Joseph's Prep (JV)", '4/5/25 vs Archmere Academy (JV)', '5/10/25 vs Upper Merion (JV)']
    assert gl.missing_games(log.iloc[1:], table) == []


def test_games_without_hands_ignores_rows_that_are_not_plate_appearances():
    log = pd.DataFrame({'game_id': [1, 1, 2, 3], 'pitcher_hand': ['RHP', 'Unknown', 'Unknown', 'LHP'], 'PA': [1, 0, 1, 1]})
    assert list(gl.games_without_hands(log, 'pitcher_hand', 'PA')) == [2]


def test_long_lists_go_in_the_tooltip():
    assert gl.list_games(['a', 'b']) == ('a, b', None)
    assert gl.list_games('abcdef') == ('6 games', '- a\n- b\n- c\n- d\n- e\n- f')
