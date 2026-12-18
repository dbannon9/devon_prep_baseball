"""Run with: python -m pytest tests/  (or python tests/test_gc_parser.py)"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import gc_parser as gcp

# Synthetic export in GameChanger's newest-first layout (made-up names).
SAMPLE = """Bottom 2nd - Devon Prep Varsity Tide
A Smith at bat
Top 2nd - Visitors
Runner Out
3 Outs
#5 out due to offensive interference.
Half-inning ended by out on the base paths.
Single
VIS 1 - DVNP 2
Ball 1, In play.
#5 singles on a ground ball to left fielder A Smith, #8 scores.
Walk
2 Outs
B Jones in for pitcher C Brown, Ball 1, Ball 2, Ball 3, Ball 4.
#8 walks, B Jones pitching.
Strikeout
2 Outs
Strike 1 looking, Foul, Strike 3 swinging.
#3 strikes out swinging, C Brown pitching.
Ground Out
1 Out
In play.
#1 grounds out to shortstop D Lee.
Bottom 1st - Devon Prep Varsity Tide
Fly Out
VIS 0 - DVNP 2 | 3 Outs
In play.
D Lee flies out to center fielder #4, A Smith scores after tagging up.
Home Run
VIS 0 - DVNP 1
Ball 1, Ball 2, In play.
A Smith homers on a fly ball to left field.
Strikeout
2 Outs
Strike 1 looking, Strike 2 swinging, Strike 3 swinging.
Bunts Galore strikes out swinging, #12 pitching.
Strikeout
1 Out
Lineup changed: #12 in at pitcher, Ball 1, Strike 1 looking, Strike 2 looking, Strike 3 looking.
E Fox strikes out looking, #12 pitching.
Top 1st - Visitors
Ground Out
3 Outs
Lineup changed: C Brown in at pitcher, In play.
#9 grounds out to first baseman A Smith."""

PLAYERS = [
    {'id': 1, 'roster': 'Varsity', 'bats': 'Right', 'throws': 'Right', 'gc_name_initial_1': 'A Smith'},
    {'id': 2, 'roster': 'Varsity', 'bats': 'Switch', 'throws': 'Right', 'gc_name_with_number_1': 'Eli Fox, #7', 'gc_name_initial_1': 'E Fox'},
    {'id': 3, 'roster': 'Varsity', 'bats': 'Left', 'throws': 'Left', 'gc_name_initial_1': 'C Brown'},
    {'id': 4, 'roster': 'Varsity', 'bats': 'Right', 'throws': 'Right', 'gc_name_initial_1': 'B Jones'},
    {'id': 5, 'roster': 'Junior Varsity', 'bats': 'Right', 'throws': 'Right', 'gc_name_initial_1': 'D Lee'},
    {'id': 6, 'roster': 'Varsity', 'bats': 'Left', 'throws': 'Right', 'gc_name_initial_1': 'D Lee'},
]


def parse():
    game = gcp.parse_gc_text(SAMPLE)
    pas, home, dev, oth = gcp.build_plate_appearances(game, 'DVNP')
    gcp.attach_player_ids(pas, gcp.build_name_lookup(PLAYERS, roster='Varsity'))
    return game, pas, home, dev, oth


def test_order_and_game_facts():
    game, pas, home, dev, oth = parse()
    assert home is True
    assert (dev, oth) == (2, 1)
    assert [p['inning'] for p in pas][:2] == ['Top 1st', 'Bottom 1st']
    assert [p['result'] for p in pas] == [
        'Ground Out', 'Strikeout', 'Strikeout', 'Home Run', 'Fly Out',
        'Ground Out', 'Strikeout', 'Walk', 'Single', 'Runner Out']
    assert game.warnings == []


def test_outs_and_score_carry_forward():
    _, pas, *_ = parse()
    hr, fly = pas[3], pas[4]
    assert (hr['outs_before'], hr['outs_after']) == (2, 2)
    assert (hr['devon_score_before'], hr['devon_score_after']) == (0, 1)
    assert (fly['outs_after'], fly['devon_score_after']) == (3, 2)
    single = pas[8]
    assert (single['other_score_before'], single['other_score_after']) == (0, 1)
    assert single['outs_before'] == 2


def test_batters_pitchers_and_ids():
    _, pas, *_ = parse()
    first = pas[0]
    assert (first['batter_name'], first['pitcher_name'], first['pitcher_id']) == ('#9', 'C Brown', 3)
    assert first['batter_id'] is None  # opponents are never matched
    fox = pas[1]
    assert (fox['batter_name'], fox['batter_id'], fox['pitcher_name']) == ('E Fox', 2, '#12')
    assert pas[2]['batter_name'] == 'Bunts Galore'
    assert pas[7]['pitcher_name'] == 'B Jones' and pas[7]['pitcher_id'] == 4
    assert pas[4]['batter_id'] == 6  # duplicate "D Lee" resolved by roster


def test_db_rows_skip_runner_out():
    _, pas, *_ = parse()
    rows = gcp.to_db_rows(pas, game_id=99)
    assert len(rows) == 9 and all(r['game_id'] == 99 for r in rows)
    assert set(rows[0]) == {'game_id', *gcp.PA_TABLE_COLUMNS}


def test_pitch_counts():
    assert gcp.count_pitches('Ball 1, Foul, #3 steals 2nd, Strike 2 looking, In play.') == (1, 3, 4)


def test_batted_ball_and_opponent_hands():
    _, pas, *_ = parse()
    assert (pas[8]['contact_type'], pas[8]['fielder']) == ('ground ball', 'left fielder')
    gcp.apply_opponent_hands(pas, {'#9': 'S'}, {'#12': 'L'})
    assert pas[0]['batter_handedness'] == 'R'   # switch hitter vs lefty C Brown
    assert pas[1]['pitcher_handedness'] == 'L'
    assert pas[1]['batter_handedness'] == 'R'   # Devon switch hitter E Fox vs lefty #12


if __name__ == '__main__':
    for name, fn in list(globals().items()):
        if name.startswith('test_'):
            fn()
    print('ok')
