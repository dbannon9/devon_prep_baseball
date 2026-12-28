import os
import sys
from datetime import date

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'app'))
import swing_percentiles as sp


def curve(grade, scale):
    return {'class': grade, 'metric': 'hand_speed', **{f'p_{p}': p * scale for p in sp.PERCENTILES}}


CURVES = pd.DataFrame([curve('Sophomore', 1), curve('Junior', 2)])


def test_grade_changes_on_july_1():
    assert sp.grade_on(2028, date(2026, 6, 30)) == 'Sophomore'
    assert sp.grade_on(2028, date(2026, 7, 1)) == 'Junior'
    assert sp.grade_on(2028, date(2027, 1, 15)) == 'Junior'


def test_grade_past_graduation_and_too_young():
    assert sp.grade_on(2026, date(2026, 6, 30)) == 'Senior'
    assert sp.grade_on(2026, date(2026, 12, 1)) == 'Senior'
    assert sp.grade_on(2035, date(2026, 12, 1)) == '6th'


def test_average_percentile_scores_each_grade_apart():
    swings = pd.DataFrame({'speed': [40, 40, 40, 40, None], 'grade': ['Sophomore'] * 3 + ['Junior'] * 2})
    assert sp.average_percentile(swings[:3], 'speed', 'hand_speed', CURVES) == 40
    assert sp.average_percentile(swings, 'speed', 'hand_speed', CURVES) == 35    # (3 x 40th + 1 x 20th) / 4
    assert sp.average_percentile(swings[4:], 'speed', 'hand_speed', CURVES) is None
