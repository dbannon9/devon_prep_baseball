"""Diamond Kinetics percentiles, scored against the grade a player was in when they took the swing."""

import pandas as pd

# The curves in dk_curves, by years left until graduation
GRADES = ['Senior', 'Junior', 'Sophomore', 'Freshman', '8th', '7th', '6th']
NEW_GRADE_MONTH = 7     # players move up a grade on July 1
PERCENTILES = [1, 10, 20, 30, 40, 50, 60, 70, 80, 90, 99]


def grade_on(grad_year, day):
    """Grade on a given day. Past graduation counts as Senior and below 6th as 6th: no curves beyond those."""
    school_year = day.year + (day.month >= NEW_GRADE_MONTH)     # named for the spring it ends in
    left = int(grad_year) - school_year
    return GRADES[min(max(left, 0), len(GRADES) - 1)]


def find_curve(curves, grade, metric):
    return curves[(curves['class'] == grade) & (curves['metric'] == metric)].iloc[0]


def get_percentile(value, curve_row):
    values = [curve_row[f"p_{p}"] for p in PERCENTILES]

    # linear interpolation
    if value <= values[0]:
        return PERCENTILES[0]
    if value >= values[-1]:
        return PERCENTILES[-1]

    for i in range(1, len(values)):
        if value < values[i]:
            # interpolate between two percentile points
            lower_p, upper_p = PERCENTILES[i-1], PERCENTILES[i]
            lower_v, upper_v = values[i-1], values[i]
            interp = lower_p + (value - lower_v) * (upper_p - lower_p) / (upper_v - lower_v)
            return round(interp, 1)
    return None


def average_percentile(swings, column, metric, curves):
    """Percentile of a player's average. Swings from two grades are scored apart, then averaged by swing count."""
    known = swings.dropna(subset=[column])
    if known.empty:
        return None
    total = 0
    for grade, group in known.groupby('grade'):
        total += get_percentile(round(group[column].mean(), 1), find_curve(curves, grade, metric)) * len(group)
    return round(total / len(known), 1)
