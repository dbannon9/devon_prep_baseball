"""Season batting stats from play-by-play.

Everything here comes from three tables: games, plate_appearances and pitches.
`batting_log` turns them into one row per thing a hitter did (a plate
appearance, a run, a steal), and `summarize` adds those rows up by whatever
you group on, so any filter or split is just a filter on the log.

No Streamlit or Supabase here, so it can be tested on its own.

Runs, steals and RBI aren't stored directly:
- Runs: a runner who was on base before a scoring play and isn't afterwards.
  If someone was also put out on the play, the lead runners get the runs.
- SB / CS: "steals" and "caught stealing" events.
- RBI: runs on the pitch that ended the plate appearance, by the usual rules
  (none on errors or double plays, one on a bases-loaded walk). Wild pitches,
  passed balls and steals of home are separate events, so they never count.
"""

import re

import pandas as pd

# FanGraphs' MLB weights by season (fangraphs.com/guts.aspx?type=cn). A season
# that isn't listed uses the closest one that is.
WOBA_WEIGHTS = {
    2024: {'uBB': .689, 'HBP': .720, '1B': .882, '2B': 1.254, '3B': 1.590, 'HR': 2.050},
    2025: {'uBB': .691, 'HBP': .722, '1B': .882, '2B': 1.252, '3B': 1.584, 'HR': 2.037},
    2026: {'uBB': .698, 'HBP': .729, '1B': .890, '2B': 1.261, '3B': 1.596, 'HR': 2.049},
}

HITS = {'Single': '1B', 'Double': '2B', 'Triple': '3B', 'Home Run': 'HR'}
WALKS = {'Walk', 'Intentional Walk'}
STRIKEOUTS = {'Strikeout', 'Dropped 3rd Strike'}
SAC_FLIES = {'Sacrifice Fly', 'Sac Fly'}
SAC_BUNTS = {'Sacrifice Bunt', 'Sac Bunt'}
NOT_AT_BATS = WALKS | SAC_FLIES | SAC_BUNTS | {'Hit By Pitch', "Catcher's Interference"}
FORCED_IN = WALKS | {'Hit By Pitch', "Catcher's Interference"}
NO_RBI = STRIKEOUTS | {'Error', 'Double Play', 'FC Double Play', 'Triple Play'}

COUNTS = ['PA', 'AB', 'H', '1B', '2B', '3B', 'HR', 'BB', 'IBB', 'HBP', 'K', 'SF', 'SH', 'R', 'RBI', 'SB', 'CS']
COUNTING_COLUMNS = ['G', 'PA', 'H', '1B', '2B', '3B', 'HR', 'BB', 'HBP', 'R', 'RBI', 'SB', 'CS']
RATE_COLUMNS = ['BA', 'OBP', 'SLG', 'OPS', 'wOBA', 'BB%', 'K%', 'ISO', 'BABIP']
LOG_COLUMNS = ['player_id', 'game_id', 'season', 'date', 'level', 'home_away', 'pitcher_hand', *COUNTS, 'woba_points']

CLASS_BY_YEARS_LEFT = {0: 'Senior', 1: 'Junior', 2: 'Sophomore', 3: 'Freshman'}

BASES = {'1st': 1, '2nd': 2, '3rd': 3, 'home': 4}
STEAL_RE = re.compile(r'^(?P<name>.+?) steals (?P<base>2nd|3rd|home)\b')
CAUGHT_RE = re.compile(r'^(?P<name>.+?) (?:caught|out) stealing (?P<base>2nd|3rd|home)\b')
# Some GameChanger imports lost the courtesy runner's player link; his name is still in the text.
COURTESY_RE = re.compile(r'^Courtesy runner (?P<name>.+?) in for ')


def season_of(date):
    """The spring a game belongs to: fall ball counts toward the next season."""
    date = pd.Timestamp(date)
    return date.year + (date.month >= 8)


def class_in_season(grad_year, season):
    """A player's class during that season, not today."""
    if pd.isna(grad_year):
        return 'Unknown'
    left = int(grad_year) - int(season)
    return CLASS_BY_YEARS_LEFT.get(left, 'Grad' if left < 0 else 'Middle')


def woba_weights(season):
    return WOBA_WEIGHTS[min(WOBA_WEIGHTS, key=lambda year: (abs(year - season), -year))]


def name_lookup(players):
    """Lowercased name -> player id. Names shared by two players are left out."""
    found = {}
    for p in players:
        first, last = (p.get('first_name') or '').strip(), (p.get('last_name') or '').strip()
        names = {f'{first} {last}', f'{first[:1]} {last}'}
        names |= {v for k, v in p.items() if k.startswith('gc_name_') and isinstance(v, str)}
        for name in names:
            found.setdefault(re.sub(r',\s*#\d+$', '', name).strip().lower(), set()).add(p['id'])
    return {name: next(iter(ids)) for name, ids in found.items() if name and len(ids) == 1}


def _id(value):
    return None if pd.isna(value) else int(value)


def _runners(event, when):
    return {b: _id(event[f'runner_{b}b_{when}_id']) for b in (1, 2, 3)}


def _pa_counts(result, season):
    c = {'PA': 1, 'AB': int(result not in NOT_AT_BATS)}
    if result in HITS:
        c.update({'H': 1, HITS[result]: 1})
    elif result in WALKS:
        c.update({'BB': 1, 'IBB': int(result == 'Intentional Walk')})
    elif result == 'Hit By Pitch':
        c['HBP'] = 1
    elif result in STRIKEOUTS:
        c['K'] = 1
    elif result in SAC_FLIES:
        c['SF'] = 1
    elif result in SAC_BUNTS:
        c['SH'] = 1
    # Each PA uses its own season's weights, so multi-year totals add up correctly.
    weights = woba_weights(season)
    c['woba_points'] = (sum(weights[hit] * c.get(hit, 0) for hit in HITS.values())
                        + weights['uBB'] * (c.get('BB', 0) - c.get('IBB', 0)) + weights['HBP'] * c.get('HBP', 0))
    return c


def _rbi(result, last_event):
    if result in NO_RBI or last_event is None:
        return 0
    runs = int(last_event['runs_scored'])
    if result in FORCED_IN:
        return min(runs, int(last_event['bases_before'] == '123'))
    return runs


def _scorers(event, batter_id, courtesy):
    """Who scored on this event, lead runner first. None = scored, but we can't tell who."""
    runs = int(event['runs_scored'])
    if not runs:
        return []
    before, after = _runners(event, 'before'), _runners(event, 'after')
    still_on = set(after.values())
    lineup = []
    for base in (3, 2, 1):
        if before[base] is not None:
            lineup.append(before[base])
        elif str(event['bases_before'])[base - 1] != '-':     # someone's there without a player link
            lineup.append(courtesy)
    gone = [pid for pid in lineup if pid is None or pid not in still_on]
    if batter_id not in still_on:
        gone.append(batter_id)
    return (gone + [None] * runs)[:runs]


def batting_log(games, plate_appearances, pitches, players):
    """One row per batter/runner contribution. Takes lists of dicts straight from the database.

    Returns (log, unknown_runs), where unknown_runs counts runs we couldn't credit to a player.
    """
    games = {g['id']: g for g in games if g.get('date')}
    names = name_lookup(players)
    events_by_pa = {}
    for e in pitches:
        events_by_pa.setdefault(e['plate_appearance_id'], []).append(e)

    rows, unknown_runs = [], 0
    half, courtesy = None, None
    for pa in sorted(plate_appearances, key=lambda p: (p['game_id'] or 0, p['id'])):
        batter, game = _id(pa['batter_id']), games.get(pa['game_id'])
        if batter is None or game is None:      # opponent batting
            continue
        if half != (pa['game_id'], pa['inning']):
            half, courtesy = (pa['game_id'], pa['inning']), None
        season = season_of(game['date'])
        shared = {
            'game_id': pa['game_id'], 'season': season, 'date': pd.Timestamp(game['date']),
            'level': game.get('level') or 'Unknown',
            'home_away': {True: 'Home', False: 'Away'}.get(game.get('is_devon_home'), 'Unknown'),
            'pitcher_hand': {'R': 'RHP', 'L': 'LHP'}.get(pa.get('pitcher_handedness'), 'Unknown'),
        }
        events = sorted(events_by_pa.get(pa['id'], []), key=lambda e: e['event_index'])

        if pa['is_plate_appearance']:
            counts = _pa_counts(pa['result'], season)
            counts['RBI'] = _rbi(pa['result'], events[-1] if events else None)
            rows.append({**shared, 'player_id': batter, **counts})

        for e in events:
            text = e.get('description') or ''
            if not e['is_pitch']:
                if m := COURTESY_RE.match(text):
                    courtesy = names.get(m['name'].lower())
                    if courtesy is not None:    # he played, even if he does nothing else
                        rows.append({**shared, 'player_id': courtesy})
                for pattern, stat in ((STEAL_RE, 'SB'), (CAUGHT_RE, 'CS')):
                    if m := pattern.match(text):
                        runner = names.get(m['name'].lower()) or _runners(e, 'before').get(BASES[m['base']] - 1)
                        if runner is not None:
                            rows.append({**shared, 'player_id': runner, stat: 1})
            for runner in _scorers(e, batter, courtesy):
                if runner is None:
                    unknown_runs += 1
                else:
                    rows.append({**shared, 'player_id': runner, 'R': 1})
            # Pinch runners count as having played.
            on_base = {r for r in _runners(e, 'after').values() if r is not None}
            rows += [{**shared, 'player_id': r} for r in on_base - {batter}]

    log = pd.DataFrame(rows, columns=LOG_COLUMNS)
    log[COUNTS] = log[COUNTS].fillna(0).astype(int)
    log['woba_points'] = log['woba_points'].fillna(0.0).astype(float)
    return log, unknown_runs


def summarize(log, by):
    """Counting and rate stats for each group. `by` is a list of log columns; [] gives one total row."""
    if by:
        grouped = log.groupby(by, sort=False)
        out = grouped[[*COUNTS, 'woba_points']].sum()
        out.insert(0, 'G', grouped['game_id'].nunique())
        out = out.reset_index()
    else:
        out = log[[*COUNTS, 'woba_points']].sum().to_frame().T
        out.insert(0, 'G', log['game_id'].nunique())
        out[COUNTS] = out[COUNTS].astype(int)

    def rate(top, bottom):
        return top / bottom.where(bottom > 0)       # no chances = blank, not zero

    total_bases = out['1B'] + 2 * out['2B'] + 3 * out['3B'] + 4 * out['HR']
    out['BA'] = rate(out['H'], out['AB'])
    out['OBP'] = rate(out['H'] + out['BB'] + out['HBP'], out['AB'] + out['BB'] + out['HBP'] + out['SF'])
    out['SLG'] = rate(total_bases, out['AB'])
    out['OPS'] = out['OBP'] + out['SLG']
    out['wOBA'] = rate(out['woba_points'], out['AB'] + out['BB'] - out['IBB'] + out['SF'] + out['HBP'])
    out['BB%'] = rate(out['BB'], out['PA'])
    out['K%'] = rate(out['K'], out['PA'])
    out['ISO'] = out['SLG'] - out['BA']
    out['BABIP'] = rate(out['H'] - out['HR'], out['AB'] - out['K'] - out['HR'] + out['SF'])
    return out


# --- Display helpers -------------------------------------------------------

# App yellow text on a lighter navy than the other rows
TOTAL_ROW_STYLE = 'background-color: #1b3a6b; color: #f1d71c'

STAT_HELP = {
    'G': 'Games he batted or ran in. Defense-only games are not counted.',
    'PA': 'Plate appearances',
    'BB': 'Walks, including intentional',
    'HBP': 'Hit by pitch',
    'R': 'Runs, tracked from the base runners in the play-by-play',
    'RBI': 'Runs that scored on his plate appearance, by the usual rules. A run that scored on a throwing error during a hit may still be counted.',
    'SB': 'Stolen bases',
    'CS': 'Caught stealing. Pickoffs are not counted.',
    'BA': 'Hits / at-bats',
    'OBP': '(H + BB + HBP) / (AB + BB + HBP + SF)',
    'SLG': 'Total bases / at-bats',
    'OPS': 'OBP + SLG',
    'wOBA': "Like OBP, but each way of reaching counts by how much it's worth in runs. Uses FanGraphs' MLB weights for that season.",
    'BB%': 'Walks / plate appearances',
    'K%': 'Strikeouts / plate appearances',
    'ISO': 'Extra-base power: SLG - BA',
    'BABIP': 'Batting average on balls in play: (H - HR) / (AB - K - HR + SF)',
}


def format_average(value):
    """.312, the way baseball writes it."""
    if pd.isna(value):
        return '–'
    text = f'{value:.3f}'
    return text[1:] if text.startswith('0') else text


def format_percent(value):
    return '–' if pd.isna(value) else f'{value:.1%}'


def _highlight_total(row):
    return [TOTAL_ROW_STYLE if row['Season'] == 'Total' else ''] * len(row)


def style_table(df):
    """Format the rates and color the Total row. Numbers stay numbers underneath, so sorting still works."""
    formats = {c: format_percent if c.endswith('%') else format_average for c in RATE_COLUMNS if c in df.columns}
    return df.style.format(formats).apply(_highlight_total, axis=1)
