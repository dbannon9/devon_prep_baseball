import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import batting_stats as bs

PLAYERS = [
    {'id': 1, 'first_name': 'Adam', 'last_name': 'Ash', 'gc_name_full_1': None},
    {'id': 2, 'first_name': 'Ben', 'last_name': 'Birch', 'gc_name_full_1': None},
    {'id': 3, 'first_name': 'Cal', 'last_name': 'Cedar', 'gc_name_full_1': None},
    {'id': 4, 'first_name': 'Dan', 'last_name': 'Dogwood', 'gc_name_full_1': 'Danny Dogwood, #4'},
]
GAME = {'id': 1, 'date': '2026-04-01', 'level': 'Varsity', 'is_devon_home': True}


def pa(id, batter, result, is_pa=True, game_id=1):
    return {'id': id, 'game_id': game_id, 'inning': 'Top 1st', 'batter_id': batter, 'result': result,
            'is_plate_appearance': is_pa, 'pitcher_handedness': 'R'}


def event(pa_id, index=1, before=(None,) * 3, after=(None,) * 3, runs=0, text='In play', pitch=True, bases=None):
    e = {'plate_appearance_id': pa_id, 'event_index': index, 'is_pitch': pitch, 'description': text, 'runs_scored': runs,
         'bases_before': bases or ''.join(str(i + 1) if r else '-' for i, r in enumerate(before))}
    for i in range(3):
        e[f'runner_{i + 1}b_before_id'], e[f'runner_{i + 1}b_after_id'] = before[i], after[i]
    return e


def stats(pas, events, games=(GAME,)):
    log, unknown = bs.batting_log(games, pas, events, PLAYERS)
    return bs.summarize(log, ['player_id']).set_index('player_id'), unknown


def test_rates_by_hand():
    results = ['Single', 'Double', 'Home Run', 'Strikeout', 'Dropped 3rd Strike', 'Ground Out', 'Error',
               'Walk', 'Intentional Walk', 'Hit By Pitch', 'Sacrifice Fly', 'Sacrifice Bunt']
    s, _ = stats([pa(i, 1, r) for i, r in enumerate(results)], [])
    row = s.loc[1]
    assert (row.PA, row.AB, row.H, row.BB, row.HBP, row.K) == (12, 7, 3, 2, 1, 2)
    assert row.BA == pytest.approx(3 / 7)
    assert row.OBP == pytest.approx(6 / 11)
    assert row.SLG == pytest.approx(7 / 7)
    assert row.ISO == pytest.approx(4 / 7)
    assert row.BABIP == pytest.approx(2 / 5)       # AB 7 - K 2 - HR 1 + SF 1
    assert row['K%'] == pytest.approx(2 / 12)
    assert row.wOBA == pytest.approx((.890 + 1.261 + 2.049 + .698 + .729) / 10)   # IBB left out


def test_runner_out_is_not_a_plate_appearance():
    s, _ = stats([pa(1, 1, 'Single'), pa(2, 2, 'Runner Out', is_pa=False)], [])
    assert list(s.index) == [1]


def test_home_run_scores_everyone():
    s, unknown = stats([pa(1, 1, 'Home Run')], [event(1, before=(2, None, 3), runs=3)])
    assert s.loc[1, ['R', 'RBI']].tolist() == [1, 3]
    assert s.loc[2, 'R'] == s.loc[3, 'R'] == 1 and unknown == 0


def test_lead_runner_scores_when_another_is_out():
    s, _ = stats([pa(1, 1, "Fielder's Choice")], [event(1, before=(2, None, 3), after=(1, None, None), runs=1)])
    assert s.loc[3, 'R'] == 1 and s.loc[1, 'RBI'] == 1
    assert 2 not in s.index


def test_no_rbi_on_wild_pitch_error_or_double_play():
    pas = [pa(1, 1, 'Walk'), pa(2, 1, 'Error'), pa(3, 1, 'Double Play')]
    s, _ = stats(pas, [
        event(1, 1, before=(None, None, 3), runs=1, text='Cal Cedar scores on wild pitch', pitch=False),
        event(1, 2, after=(1, None, None), text='Ball 4'),
        event(2, before=(None, None, 2), after=(1, None, None), runs=1),
        event(3, before=(2, None, 3), runs=1),
    ])
    assert s.loc[1, 'RBI'] == 0 and s.loc[3, 'R'] == 2


def test_walk_rbi_only_with_bases_loaded():
    s, _ = stats([pa(1, 1, 'Walk'), pa(2, 1, 'Walk')], [
        event(1, before=(2, 3, 4), after=(1, 2, 3), runs=1, text='Ball 4'),
        event(2, before=(None, None, 4), after=(1, None, None), runs=1, text='Ball 4'),
    ])
    assert s.loc[1, 'RBI'] == 1


def test_steals_and_caught_stealing_but_not_pickoffs():
    s, _ = stats([pa(1, 1, 'Strikeout')], [
        event(1, 1, before=(2, None, None), after=(None, 2, None), text='B Birch steals 2nd', pitch=False),
        event(1, 2, before=(None, 2, None), text='Ben Birch caught stealing 3rd, catcher #9', pitch=False),
        event(1, 3, before=(3, None, None), text='Cal Cedar picked off at 1st, pitcher #4', pitch=False),
    ])
    assert s.loc[2, ['SB', 'CS']].tolist() == [1, 1]
    assert 3 not in s.index


def test_courtesy_runner_without_a_player_link_still_gets_his_run():
    s, unknown = stats([pa(1, 1, 'Double')], [
        event(1, 1, before=(2, 3, None), after=(None, 3, None), text='Courtesy runner Danny Dogwood in for Ben Birch', pitch=False),
        event(1, 2, before=(None, 3, None), after=(None, 1, None), runs=2, bases='12-'),
    ])
    assert s.loc[4, 'R'] == s.loc[3, 'R'] == 1 and s.loc[4, 'PA'] == 0
    assert unknown == 0


def test_run_with_no_known_runner_is_reported():
    _, unknown = stats([pa(1, 1, 'Single')], [event(1, after=(1, None, None), runs=1, bases='--3')])
    assert unknown == 1


def test_seasons_classes_and_empty_data():
    assert bs.season_of('2026-05-01') == 2026 and bs.season_of('2026-09-20') == 2027
    assert [bs.class_in_season(2027, y) for y in (2024, 2026, 2027, 2028)] == ['Freshman', 'Junior', 'Senior', 'Grad']
    assert bs.class_in_season(None, 2026) == 'Unknown'
    assert bs.woba_weights(2030) == bs.WOBA_WEIGHTS[2026]
    log, _ = bs.batting_log([], [], [], [])
    assert log.empty


def test_total_row_and_formatting():
    log, _ = bs.batting_log([GAME, {**GAME, 'id': 2, 'date': '2027-04-01'}],
                            [pa(1, 1, 'Single'), pa(2, 1, 'Strikeout', game_id=2)], [], PLAYERS)
    assert bs.summarize(log, []).loc[0, ['G', 'PA', 'H']].tolist() == [2, 2, 1]
    assert (bs.format_average(.3125), bs.format_average(1.05), bs.format_percent(.125)) == ('.312', '1.050', '12.5%')
    assert bs.format_average(float('nan')) == '–'


def test_season_table_splits_levels_under_their_season():
    games = [GAME, {**GAME, 'id': 2, 'level': 'Junior Varsity'}, {**GAME, 'id': 3, 'date': '2025-04-01', 'level': 'Junior Varsity'}]
    pas = [pa(1, 1, 'Single'), pa(2, 1, 'Strikeout'), pa(3, 1, 'Single', game_id=2), pa(4, 1, 'Walk', game_id=3)]
    log, _ = bs.batting_log(games, pas, [], PLAYERS)

    together = bs.season_table(log, bs.summarize, 2027)
    assert together[['Season', 'Class', 'Level', 'PA']].values.tolist() == [
        ['2026', 'Junior', '2 Levels', 3], ['2025', 'Sophomore', 'JV', 1], ['Total', '', '2 Levels', 4]]

    split = bs.season_table(log, bs.summarize, 2027, split_levels=True)
    assert [s.strip() for s in split['Season']] == ['2026', '2026', '2026', '2025', 'Total']
    assert split['Level'].tolist() == ['2 Levels', 'Varsity', 'JV', 'JV', '2 Levels']
    assert split['PA'].tolist() == [3, 2, 1, 1, 4]
    assert split['BA'].tolist()[:3] == pytest.approx([2 / 3, 1 / 2, 1])
    bs.style_table(split[['Season', 'Class', 'Level', 'PA', 'BA']]).to_html()


def test_scrimmages_are_marked_and_count_as_games():
    games = [GAME, {**GAME, 'id': 2, 'is_scrimmage': True}, {**GAME, 'id': 3, 'is_scrimmage': None}]
    log, _ = bs.batting_log(games, [pa(g, 10, 'Single', game_id=g) for g in (1, 2, 3)], [], [])
    assert dict(zip(log['game_id'], log['is_scrimmage'])) == {1: False, 2: True, 3: False}
    assert bs.summarize(log, [])['G'].item() == 3


def test_leaderboard_rows_line_up_with_their_players_and_levels():
    games = [GAME, {**GAME, 'id': 2, 'level': 'Junior Varsity'}]
    pas = [pa(1, 2, 'Strikeout'), pa(2, 1, 'Single', game_id=2), pa(3, 2, 'Double', game_id=2)]
    log, _ = bs.batting_log(games, pas, [], PLAYERS)
    players = pd.DataFrame({'full_name': ['Adam Ash', 'Ben Birch'], 'grad_year': [2026, 2028], 'class': ['Grad', 'Junior']}, index=[1, 2])
    show = ['Player', 'Class', 'Level', 'PA', 'H']

    together = bs.leaderboard(log, bs.summarize, players, season=2026)
    assert sorted(together[show].values.tolist()) == [['Adam Ash', 'Senior', 'JV', 1, 1], ['Ben Birch', 'Sophomore', '2 Levels', 2, 1]]

    split = bs.leaderboard(log, bs.summarize, players, split_levels=True)
    assert sorted(split[show].values.tolist()) == [
        ['Adam Ash', 'Grad', 'JV', 1, 1], ['Ben Birch', 'Junior', 'JV', 1, 1], ['Ben Birch', 'Junior', 'Varsity', 1, 0]]
    bs.style_table(split[[*show, 'BA']]).to_html()


def pitch(pa_id, balls, strikes, index=1, **more):
    return {**event(pa_id, index, **more), 'balls_before': balls, 'strikes_before': strikes}


def test_count_groups_cover_every_count_once():
    counts = [c for group in bs.COUNT_GROUPS.values() for c in group]
    assert sorted(counts) == [f'{b}-{s}' for b in range(4) for s in range(3)]


def test_count_is_the_one_the_last_pitch_was_thrown_on():
    pas = [pa(1, 1, 'Strikeout'), pa(2, 1, 'Single'), pa(3, 1, 'Hit By Pitch'), pa(4, 1, 'Intentional Walk'), pa(5, 1, 'Single')]
    log, _ = bs.batting_log([GAME], pas, [
        pitch(1, 0, 1, 1), pitch(1, 0, 2, 2), pitch(1, 3, 0, 3, pitch=False),   # a steal isn't a pitch
        pitch(2, 1, 0), pitch(3, 4, 2)], PLAYERS)
    assert log['count'].tolist() == ['0-2', '1-0', '3-2', '0-0', None]
    assert log['count_group'].tolist() == ['Behind', 'Ahead', 'Even', 'Even', None]


def test_split_counts_rows():
    games = [GAME, {**GAME, 'id': 2, 'date': '2025-04-01'}, {**GAME, 'id': 3, 'level': 'Junior Varsity'}]
    pas = [pa(1, 1, 'Single'), pa(2, 1, 'Strikeout'), pa(3, 1, 'Single', game_id=2), pa(4, 1, 'Single', game_id=3)]
    log, _ = bs.batting_log(games, pas, [pitch(1, 2, 0), pitch(2, 0, 2), pitch(3, 0, 0), pitch(4, 0, 0)], PLAYERS)
    i = bs.LEVEL_INDENT
    table = bs.season_table(log, bs.summarize, 2026, split_counts=True)
    assert table['Season'].tolist() == ['2026', f'{i}Ahead', f'{i}Even', f'{i}Behind', '2025', f'{i}Even',
                                        'Total', f'{i}Ahead', f'{i}Even', f'{i}Behind']
    assert table['PA'].tolist() == [3, 1, 1, 1, 1, 1, 4, 1, 2, 1]
    both = bs.season_table(log[log['season'] == 2026], bs.summarize, 2026, split_levels=True, split_counts=True)
    assert both['Season'].tolist() == ['2026', f'{i}2026', f'{i}Ahead', f'{i}Behind', f'{i}2026', f'{i}Even']

    players = pd.DataFrame({'full_name': ['Adam Ash'], 'grad_year': [2026], 'class': ['Senior']}, index=[1])
    leaders = bs.leaderboard(log, bs.summarize, players, split_counts=True).set_index('Count')
    assert leaders['PA'].to_dict() == {'Ahead': 1, 'Behind': 1, 'Even': 2}
    assert leaders.loc['Behind', 'K%'] == 1
