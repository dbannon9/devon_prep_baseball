import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'app'))
from chart_matching import match_pitches


def pitch(i, result, count=(0, 0), inning='Top 1st', **kw):
    return {'id': i, 'pitch_result': result, 'balls_before': count[0], 'strikes_before': count[1],
            'inning': inning, 'is_pitch': True, **kw}


AB = [('ball', (0, 0)), ('foul', (1, 0)), ('called_strike', (1, 1)), ('ball', (1, 2)), ('in_play', (2, 2))]
SCORED = [pitch(100 + i, r, c) for i, (r, c) in enumerate(AB)]


def pairs(charted, scored=SCORED):
    return [(l['charted_id'], l['pitch_id']) for l in match_pitches(charted, scored)]


def test_identical():
    assert pairs([pitch(i, r, c) for i, (r, c) in enumerate(AB)]) == [(i, 100 + i) for i in range(5)]


def test_charter_missed_a_pitch():
    charted = [pitch(i, r, c) for i, (r, c) in enumerate(AB) if i != 1]
    assert pairs(charted) == [(0, 100), (2, 102), (3, 103), (4, 104)]


def test_disagreement_is_not_linked():
    charted = [pitch(i, r, c) for i, (r, c) in enumerate(AB)]
    charted[2]['pitch_result'] = 'swinging_strike'
    assert pairs(charted) == [(0, 100), (1, 101), (3, 103), (4, 104)]


def test_foul_tip_and_non_pitches():
    scored = [pitch(1, 'foul_tip'), {**pitch(2, None), 'is_pitch': False}, pitch(3, 'ball', (0, 1))]
    assert pairs([pitch(10, 'foul'), pitch(11, 'ball', (0, 1))], scored) == [(10, 1), (11, 3)]


def test_innings_do_not_mix():
    assert pairs([pitch(1, 'ball', inning='Bottom 1st')]) == []
