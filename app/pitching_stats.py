"""Season pitching stats from play-by-play, built the same way as batting_stats.

W, L and SV aren't in the data, so they're worked out from the high school
scoring rules:
- Win: the pitcher of record when Devon took the lead for good. A starter needs
  4 innings (3 if the game ended before the 7th); if he fell short, the win goes
  to the reliever who got the most outs. That last part is the scorer's call in
  the rule book, so it's our best guess.
- Loss: whoever put the go-ahead run on base, for the lead that held up.
- Save: finished a win he didn't get credit for, never lost the lead, and either
  came in up 3 or less and pitched an inning, came in with the tying run on
  base, at bat or on deck, or pitched 3 innings.
"""

import re

import pandas as pd

import batting_stats
from batting_stats import (BATTED_BALL_COUNTS, BATTED_BALL_HELP, add_batted_ball_rates, add_up, babip,
                           batted_ball_counts, count_columns, pa_counts, rate, season_of)

GAME_COUNTS = ['GS', 'W', 'L', 'SV']        # belong to a whole game, so they can't be split by batter
COUNTS = ['TBF', 'AB', 'H', 'HR', 'BB', 'K', 'SF', 'IP', *GAME_COUNTS, *BATTED_BALL_COUNTS]     # IP is in outs
COUNTING_COLUMNS = ['G', 'GS', 'IP', 'W', 'L', 'SV']
RATE_COLUMNS = ['K%', 'BB%', 'GB%', 'LD%', 'FB%', 'BABIP', 'Pull%', 'Cent%', 'Oppo%']
LOG_COLUMNS = ['player_id', 'game_id', 'season', 'level', 'home_away', 'is_scrimmage', 'batter_hand', 'count', 'count_group', *COUNTS]

# The hitter being ahead means the pitcher is behind
COUNT_GROUPS = {'Ahead': batting_stats.COUNT_GROUPS['Behind'], 'Even': batting_stats.COUNT_GROUPS['Even'],
                'Behind': batting_stats.COUNT_GROUPS['Ahead']}

STAT_HELP = {
    'TBF': 'Batters faced',
    'GS': 'Games started',
    'IP': 'Innings pitched: 4.2 is four innings and two outs',
    'W': "Win, by high school rules: a starter needs 4 innings. Worked out from the score, so it can differ from the official book.",
    'L': "Loss: he put the go-ahead run on base. Worked out from the score, so it can differ from the official book.",
    'SV': "Save. Worked out from the score, so it can differ from the official book.",
    'K%': 'Strikeouts / batters faced',
    'BB%': 'Walks / batters faced, including intentional',
    'BABIP': 'Batting average on balls in play against him: (H - HR) / (AB - K - HR + SF)',
    **BATTED_BALL_HELP,
}


def _opponent_batting(pa):
    return pd.isna(pa['batter_id'])


def _losing_pitcher(pas, events_by_pa):
    """Who put the last go-ahead run on base."""
    loser, half, on_base = None, None, []
    for pa in pas:
        if not _opponent_batting(pa):
            continue
        if pa['inning'] != half:
            half, on_base = pa['inning'], []        # pitchers responsible for each runner, lead runner first
        pitcher, score, devon = pa['pitcher_id'], pa['other_score_before'], pa['devon_score_before']
        for e in sorted(events_by_pa.get(pa['id'], []), key=lambda e: e['event_index']):
            pitcher = e.get('pitcher_id') if not pd.isna(e.get('pitcher_id')) else pitcher
            for _ in range(int(e['runs_scored'])):
                responsible = on_base.pop(0) if on_base else pitcher
                score += 1
                if score == devon + 1:
                    loser = responsible
            now_on = sum(base != '-' for base in e['bases_after'] or '')
            while len(on_base) > now_on:
                # Caught stealing takes the runner. On a force the batter takes his place, so the
                # earlier pitcher stays responsible.
                on_base.pop(-1 if e['is_pitch'] else 0)
            on_base += [pitcher] * (now_on - len(on_base))
        if score <= devon < pa['other_score_after']:        # runs the pitch events didn't show
            loser = pa['pitcher_id']
    return loser


def _winning_pitcher(pas, outs, starter):
    winner, last_pitcher = None, starter
    for pa in pas:
        if _opponent_batting(pa):
            last_pitcher = pa['pitcher_id']
        elif pa['devon_score_before'] <= pa['other_score_before'] and pa['devon_score_after'] > pa['other_score_after']:
            winner = last_pitcher
    innings = max(int(re.search(r'\d+', pa['inning']).group()) for pa in pas)
    relievers = {p: n for p, n in outs.items() if p != starter}
    if winner == starter and outs[starter] < (12 if innings >= 7 else 9) and relievers:
        winner = max(relievers, key=relievers.get)
    return winner


def _saving_pitcher(pas, events_by_pa, outs, winner):
    ours = [pa for pa in pas if _opponent_batting(pa)]
    closer = ours[-1]['pitcher_id']
    if closer == winner:
        return None
    entered = next(pa for pa in ours if pa['pitcher_id'] == closer)
    since = [pa for pa in pas if pa['id'] >= entered['id']]
    lead = entered['devon_score_before'] - entered['other_score_before']
    if lead <= 0 or any(pa['devon_score_after'] <= pa['other_score_after'] for pa in since):
        return None
    events = sorted(events_by_pa.get(entered['id'], []), key=lambda e: e['event_index'])
    runners = sum(base != '-' for base in (events[0]['bases_before'] or '')) if events else 0
    if (lead <= 3 and outs[closer] >= 3) or lead <= runners + 2 or outs[closer] >= 9:
        return closer
    return None


def decisions(game, pas, events_by_pa):
    """{'GS': pitcher, 'W': ..., 'L': ..., 'SV': ...} for one game, using only the ones that apply."""
    pas = sorted(pas, key=lambda pa: pa['id'])
    ours = [pa for pa in pas if _opponent_batting(pa) and not pd.isna(pa['pitcher_id'])]
    if not ours:
        return {}
    starter = ours[0]['pitcher_id']
    out = {'GS': starter}
    # A pitcher we can't name would throw off who got what, so stop at the start.
    if len(ours) < sum(_opponent_batting(pa) for pa in pas):
        return out
    outs = {}
    for pa in ours:
        outs[pa['pitcher_id']] = outs.get(pa['pitcher_id'], 0) + pa['outs_after'] - pa['outs_before']
    devon, other = game.get('devon_score'), game.get('opponent_score')
    if devon is None or other is None or devon == other:
        return out
    if devon > other:
        out['W'] = _winning_pitcher(pas, outs, starter)
        out['SV'] = _saving_pitcher(pas, events_by_pa, outs, out['W'])
    else:
        out['L'] = _losing_pitcher(pas, events_by_pa)
    return {stat: pitcher for stat, pitcher in out.items() if pitcher is not None}


def pitching_log(games, plate_appearances, pitches):
    """One row per batter faced, plus one per start and decision. Takes lists of dicts from the database."""
    events_by_pa, pas_by_game = {}, {}
    for e in pitches:
        events_by_pa.setdefault(e['plate_appearance_id'], []).append(e)
    for pa in plate_appearances:
        pas_by_game.setdefault(pa['game_id'], []).append(pa)

    rows = []
    for game in games:
        pas = pas_by_game.get(game['id'])
        if not pas or not game.get('date'):
            continue
        season = season_of(game['date'])
        shared = {
            'game_id': game['id'], 'season': season, 'level': game.get('level') or 'Unknown',
            'home_away': {True: 'Home', False: 'Away'}.get(game.get('is_devon_home'), 'Unknown'),
            'is_scrimmage': bool(game.get('is_scrimmage')),
        }
        for pa in pas:
            if not _opponent_batting(pa) or pd.isna(pa['pitcher_id']):
                continue
            row = {**shared, 'player_id': int(pa['pitcher_id']), 'IP': pa['outs_after'] - pa['outs_before'],
                   'batter_hand': {'R': 'RHB', 'L': 'LHB'}.get(pa.get('batter_handedness'), 'Unknown')}
            if pa['is_plate_appearance']:
                counts = pa_counts(pa['result'], season)
                row |= count_columns(pa, events_by_pa.get(pa['id'], []), COUNT_GROUPS)
                row |= {'TBF': 1, **{c: counts.get(c, 0) for c in ('AB', 'H', 'HR', 'BB', 'K', 'SF')}, **batted_ball_counts(pa)}
            rows.append(row)
        for stat, pitcher in decisions(game, pas, events_by_pa).items():
            rows.append({**shared, 'player_id': int(pitcher), stat: 1})

    log = pd.DataFrame(rows, columns=LOG_COLUMNS)
    log[COUNTS] = log[COUNTS].fillna(0).astype(int)
    return log


def summarize(log, by):
    """Counting and rate stats for each group. `by` is a list of log columns; [] gives one total row."""
    out = add_up(log, by, COUNTS)
    out['K%'] = rate(out['K'], out['TBF'])
    out['BB%'] = rate(out['BB'], out['TBF'])
    out['BABIP'] = babip(out)
    add_batted_ball_rates(out)
    return out
