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


def test_db_rows_keep_runner_out_with_next_batter():
    _, pas, *_ = parse()
    rows = gcp.to_db_rows(pas, game_id=99)
    assert len(rows) == 10 and all(r['game_id'] == 99 for r in rows)
    assert rows[-1]['result'] == 'Runner Out' and pas[-1]['batter_name'] is None  # no later Top PA in sample
    assert [r['is_plate_appearance'] for r in rows] == [True] * 9 + [False]
    assert set(rows[0]) == {'game_id', 'is_plate_appearance', *gcp.PA_TABLE_COLUMNS}


def test_pitch_counts():
    assert gcp.count_pitches('Ball 1, Foul, #3 steals 2nd, Strike 2 looking, In play.') == (1, 3, 4)


def test_batted_ball_and_opponent_hands():
    _, pas, *_ = parse()
    assert (pas[8]['contact_type'], pas[8]['fielder']) == ('ground ball', 'left fielder')
    assert gcp.batted_ball('A Smith grounds out to shortstop B Jones.') == ('ground ball', 'shortstop')
    assert gcp.batted_ball('A Smith flies into a double play to center fielder, #5 out at home.') == ('fly ball', 'center fielder')
    assert gcp.batted_ball('A Smith strikes out swinging, B Jones pitching.') == (None, None)
    assert gcp.batted_ball('A Smith grounds out, shortstop B Jones to first baseman C Brown.') == ('ground ball', 'shortstop')
    assert gcp.batted_ball('A Smith out on sacrifice fly to left fielder B Jones, C Brown scores.') == ('fly ball', 'left fielder')
    assert gcp.batted_ball('A Smith sacrifices to pitcher B Jones, C Brown advances to 3rd.') == ('bunt', 'pitcher')
    assert gcp.batted_ball('A Smith homers on a fly ball to center field, B Jones scores.') == ('fly ball', 'center fielder')
    assert gcp.batted_ball('A Smith hits a ground ball and reaches on an error, B Jones scores.') == ('ground ball', None)
    gcp.apply_opponent_hands(pas, {'#9': 'S'}, {'#12': 'L'})
    assert pas[0]['batter_handedness'] == 'R'   # switch hitter vs lefty C Brown
    assert pas[1]['pitcher_handedness'] == 'L'
    assert pas[1]['batter_handedness'] == 'R'   # Devon switch hitter E Fox vs lefty #12


def test_pitch_events_count_and_runners():
    _, pas, *_ = parse()
    assert gcp.build_pitch_events(pas) == []
    so = pas[6]  # #3 strikes out: Strike 1 looking, Foul, Strike 3 swinging
    assert [(e['pitch_result'], e['strikes_after']) for e in so['events']] == [
        ('called_strike', 1), ('foul', 2), ('swinging_strike', 3)]
    walk = pas[7]  # B Jones in for pitcher, then four balls
    assert walk['events'][0]['is_pitch'] is False
    assert walk['events'][-1]['runner_1b_after'] == '#8'
    single = pas[8]  # #5 singles, #8 scores
    last = single['events'][-1]
    assert (last['runner_1b_before'], last['runner_1b_after'], last['runs_scored']) == ('#8', '#5', 1)
    hr = pas[3]
    assert hr['events'][-1]['runs_scored'] == 1 and hr['events'][-1]['runner_1b_after'] is None
    gcp.attach_event_player_ids(pas, gcp.build_name_lookup(PLAYERS, roster='Varsity'))
    assert (last['bases_before'], last['bases_after']) == ('1--', '1--')
    assert pas[1]['events'][0]['batter_id'] == 2 and pas[0]['events'][0]['pitcher_id'] == 3
    assert pas[0]['events'][0]['runner_1b_after_id'] is None  # opponent runners never get ids
    rows = gcp.to_pitch_rows(single, plate_appearance_id=7)
    assert rows[0]['plate_appearance_id'] == 7 and set(rows[0]) == {'plate_appearance_id', *gcp.PITCH_TABLE_COLUMNS}


def test_mid_pa_pitching_change():
    _, pas, *_ = parse()
    gcp.build_pitch_events(pas)
    walk = pas[7]  # "B Jones in for pitcher C Brown" before the first pitch
    assert [e['pitcher_name'] for e in walk['events']] == ['B Jones'] * 5


def test_fuzzy_match():
    players = [
        {'id': 1, 'first_name': 'Sam', 'last_name': 'Porter', 'roster': 'Varsity', 'gc_name_full_1': 'Sam Porter'},
        {'id': 2, 'first_name': 'Ben', 'last_name': 'Hale', 'roster': 'Varsity'},
        {'id': 3, 'first_name': 'Bo', 'last_name': 'Hale', 'roster': 'Junior Varsity'},
        {'id': 4, 'first_name': 'Max', 'last_name': 'Garrison', 'roster': 'Varsity'},
    ]
    m = gcp.fuzzy_match_names(['Sam Porter', 'Sim Porter', 'B Hale', 'B Hlae', 'Max Garrisson', '#4'], players, roster='Varsity')
    assert (m['Sam Porter']['score'], m['Sam Porter']['player_id']) == (1.0, 1)
    assert m['Sim Porter']['auto'] and m['Sim Porter']['player_id'] == 1
    assert m['B Hale']['player_id'] == 2                 # roster beats the JV Hale
    assert not m['B Hlae']['auto'] and m['B Hlae']['suggestions'][0][0] == 2
    assert m['Max Garrisson']['player_id'] == 4
    assert m['#4']['player_id'] is None
    assert gcp.next_free_gc_name_column(players[0]) == 'gc_name_full_2'


BLANK_PITCHER = """Top 2nd - Visitors
Strikeout
3 Outs
Strike 1 looking, Strike 2 looking, Strike 3 looking.
#5 strikes out looking, pitching.
Walk
Ball 1, Ball 2, Ball 3, Ball 4.
#4 walks, pitching.
Bottom 1st - Devon Prep Varsity Tide
Strikeout
3 Outs
Strike 1 looking, Strike 2 looking, Strike 3 looking.
A Smith strikes out looking, #12 pitching.
Top 1st - Visitors
Ground Out
3 Outs
Lineup changed: C Brown in at pitcher, In play.
#9 grounds out to first baseman A Smith."""


def test_blank_pitcher_and_override_fill_forward():
    game = gcp.parse_gc_text(BLANK_PITCHER)
    pas, *_ = gcp.build_plate_appearances(game, 'DVNP')
    assert [p['pitcher_name'] for p in pas] == ['C Brown', '#12', None, None]
    assert any("didn't name the pitcher" in w for w in game.warnings)
    gcp.apply_pitcher_overrides(pas, {2: 'D Gray'})
    assert [p['pitcher_name'] for p in pas] == ['C Brown', '#12', 'D Gray', 'D Gray']
    gcp.build_pitch_events(pas)
    assert {e['pitcher_name'] for e in pas[3]['events']} == {'D Gray'}


# Newer GC exports leave opponent names out entirely.
UNNAMED = """Top 1st - Visitors
Ground Out
3 Outs
advances to 3rd on the same pitch, In play.
grounds out to second baseman A Smith.
Single
VIS 1 - DVNP 0
Ball 1, steals 2nd, In play.
singles on a line drive to left fielder D Lee, scores.
Walk
2 Outs
Ball 1, Ball 2, Ball 3, Ball 4.
walks, C Brown pitching.
Strikeout
2 Outs
Ball 1, caught stealing 2nd, catcher B Jones, Strike 1 looking, Strike 2 looking, Strike 3 looking.
strikes out looking, C Brown pitching.
Single
In play.
singles on a line drive to left fielder D Lee."""


def test_unnamed_runners():
    game = gcp.parse_gc_text(UNNAMED)
    pas, *_ = gcp.build_plate_appearances(game, 'DVNP')
    assert gcp.build_pitch_events(pas) == []
    assert all(pa['batter_name'] is None for pa in pas)
    bases = lambda e, w: ''.join('x' if e[f'runner_{b}b_{w}'] else '-' for b in (1, 2, 3))
    ends = [bases(pa['events'][-1], 'after') for pa in pas]
    # single, caught stealing + K, walk, single (steal 2nd, scores), ground out (runner to 3rd)
    assert ends == ['x--', '---', 'x--', 'x--', '--x']
    assert pas[3]['runs_on_play'] == 1


# Quirks of the web Plays page (made-up names): non-breaking spaces, a dotted
# abbreviation, a courtesy runner who scores, a pinch runner for the pitcher,
# "FC Double Play", and an export that ends with a walk-off passed ball mid at bat.
QUIRKS = """Bottom 2nd\u00a0-\u00a0Devon Prep Varsity Tide
G Hall at bat
ST.J 2 - DVNP 3
Ball 1, Ball 2, F Ray scores on passed ball.
Single
ST.J 2 - DVNP 2
Lineup changed: Pinch runner F Ray in for pitcher C Brown, In play.
D Lee singles on a ground ball to left fielder #4, F Ray advances to 3rd.
Walk
1 Out
Ball 1, Ball 2, Ball 3, Ball 4.
C Brown walks, #12 pitching.
Fly Out
1 Out
In play.
B Jones flies out to center fielder #4.
Top 2nd - St. Joe
FC Double Play
ST.J 2 - DVNP 2 | 3 Outs
In play.
#3 grounds into a double play, shortstop D Lee to second baseman B Jones.
Bottom 1st - Devon Prep Varsity Tide
Single
ST.J 2 - DVNP 2 | 3 Outs
Ball 1, In play.
B Jones singles on a line drive to right fielder #9, H Kim scores, A Smith out at home.
Single
ST.J 2 - DVNP 1 | 2 Outs
Lineup changed: Courtesy runner H Kim in for E Fox, In play.
A Smith singles on a ground ball to shortstop #6, H Kim advances to 2nd.
Double
2 Outs
In play.
E Fox doubles on a fly ball to left fielder #7.
Home Run
ST.J 2 - DVNP 1 | 2 Outs
In play.
D Lee homers on a fly ball to left field.
Strikeout
2 Outs
Strike 1 looking, Strike 2 looking, Strike 3 looking.
C Brown strikes out looking, #12 pitching.
Strikeout
1 Out
Strike 1 looking, Strike 2 looking, Strike 3 looking.
B Jones strikes out looking, #12 pitching.
Top 1st - St. Joe
Home Run
ST.J 2 - DVNP 0 | 0 Outs
In play.
#1 homers on a fly ball to left field, #2 scores.
Single
In play.
#2 singles on a ground ball to left fielder E Fox, C Brown pitching."""


def test_web_page_quirks():
    game = gcp.parse_gc_text(QUIRKS)
    assert [p.inning_num for p in game.plays][0] == 1 and game.home_team == 'Devon Prep Varsity Tide'
    assert 'ST.J' in game.abbrevs
    assert not any('FC Double Play' in w or 'ignored line' in w for w in game.warnings)
    pas, home, dev, oth = gcp.build_plate_appearances(game, 'DVNP')
    assert (dev, oth) == (3, 2)
    assert gcp.build_pitch_events(pas) == []

    # The courtesy runner is tracked under his own name and his run counts.
    b1 = [pa for pa in pas if pa['inning'] == 'Bottom 1st']
    assert b1[-2]['events'][-1]['runner_2b_after'] == 'H Kim'
    assert b1[-1]['runs_on_play'] == 1

    # A pinch runner for the pitcher doesn't become the pitcher.
    assert all('runner' not in (pa['pitcher_name'] or '') for pa in pas)
    assert [pa['pitcher_name'] for pa in pas if pa['half'] == 'Bottom'][-2] == '#12'

    # The unfinished at bat is kept (not a PA) so the walk-off run and its pitches count.
    last = pas[-1]
    assert (last['result'], last['is_pa'], last['batter_name']) == (gcp.UNFINISHED_AT_BAT, False, 'G Hall')
    assert last['runs_on_play'] == 1 and sum(e['is_pitch'] for e in last['events']) == 2


if __name__ == '__main__':
    for name, fn in list(globals().items()):
        if name.startswith('test_'):
            fn()
    print('ok')
