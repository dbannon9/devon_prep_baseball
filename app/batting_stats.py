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

# How a ball was hit. Pop-ups count as fly balls; bunts are left out altogether.
BALL_TYPES = {'ground ball': 'GB', 'hard ground ball': 'GB', 'line drive': 'LD', 'fly ball': 'FB', 'pop fly': 'FB'}
TYPE_FROM_RESULT = {'Ground Out': 'GB', "Fielder's Choice": 'GB', 'Line Out': 'LD', 'Fly Out': 'FB', 'Pop Out': 'FB',
                    'Infield Fly': 'FB', 'Sacrifice Fly': 'FB', 'Sac Fly': 'FB', 'Home Run': 'FB'}
# Where it was hit, going by who fielded it. Catchers are left out: those balls barely go anywhere.
LEFT_SIDE = {'third baseman', 'shortstop', 'left fielder'}
RIGHT_SIDE = {'first baseman', 'second baseman', 'right fielder'}
MIDDLE = {'pitcher', 'center fielder'}

# batted = every ball hit; typed = we know how; handed = we know the batter's side; located = handed, and we know where
BATTED_BALL_COUNTS = ['batted', 'typed', 'GB', 'LD', 'FB', 'handed', 'located', 'Pull', 'Cent', 'Oppo']
# Below this share of known balls, show a blank. Older imports only know the type
# on outs, and a rate built from outs alone would be wrong, not just rough.
MIN_KNOWN = 0.8

COUNTS = ['PA', 'AB', 'H', '1B', '2B', '3B', 'HR', 'BB', 'IBB', 'HBP', 'K', 'SF', 'SH', 'R', 'RBI', 'SB', 'CS',
          *BATTED_BALL_COUNTS]
COUNTING_COLUMNS = ['G', 'PA', 'H', '1B', '2B', '3B', 'HR', 'BB', 'HBP', 'R', 'RBI', 'SB', 'CS']
RATE_COLUMNS = ['BA', 'OBP', 'SLG', 'OPS', 'wOBA', 'BB%', 'K%', 'ISO', 'BABIP',
                'Pull%', 'Cent%', 'Oppo%']
LOG_COLUMNS = ['player_id', 'game_id', 'season', 'date', 'level', 'home_away', 'is_scrimmage', 'pitcher_hand', 'count', 'count_group',
               *COUNTS, 'woba_points']

# Balls-strikes before the last pitch, grouped from the hitter's side. Pitching turns Ahead and Behind around.
COUNT_GROUPS = {
    'Ahead': ['1-0', '2-0', '3-0', '2-1', '3-1'],
    'Even': ['0-0', '1-1', '3-2'],
    'Behind': ['0-1', '0-2', '1-2', '2-2'],
}
RUNNING_COLUMNS = ['R', 'SB', 'CS']         # not part of how an at bat ended, so they can't be split by count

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


def pa_counts(result, season):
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


def final_count(pa, events):
    """The count the last pitch was thrown on, like '1-2', or None if we don't know it."""
    pitches = [e for e in events if e['is_pitch']]
    if not pitches:     # an automatic intentional walk ends before any pitch
        return '0-0' if pa['result'] == 'Intentional Walk' else None
    last = max(pitches, key=lambda e: e['event_index'])
    balls, strikes = last.get('balls_before'), last.get('strikes_before')
    if pd.isna(balls) or pd.isna(strikes):
        return None
    # Some GameChanger hit by pitches list the pitch that hit him as ball 4 too
    return f'{min(int(balls), 3)}-{min(int(strikes), 2)}'


def count_columns(pa, events, groups):
    count = final_count(pa, events)
    return {'count': count, 'count_group': next((name for name, counts in groups.items() if count in counts), None)}


def batted_ball_counts(pa):
    """What kind of ball was put in play and which way it went."""
    result, contact, fielder = pa['result'], pa.get('contact_type'), pa.get('fielder')
    not_hit = WALKS | STRIKEOUTS | SAC_BUNTS | {'Hit By Pitch', "Catcher's Interference"}
    if result in not_hit or contact == 'bunt':
        return {}
    c = {'batted': 1}
    kind = BALL_TYPES.get(contact) or TYPE_FROM_RESULT.get(result)
    if kind:
        c.update({'typed': 1, kind: 1})
    hand = pa.get('batter_handedness')
    if hand in ('R', 'L') and fielder != 'catcher':
        c['handed'] = 1
        pull_side = LEFT_SIDE if hand == 'R' else RIGHT_SIDE
        if fielder in LEFT_SIDE | RIGHT_SIDE | MIDDLE:
            way = 'Cent' if fielder in MIDDLE else 'Pull' if fielder in pull_side else 'Oppo'
            c.update({'located': 1, way: 1})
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
            'is_scrimmage': bool(game.get('is_scrimmage')),
            'pitcher_hand': {'R': 'RHP', 'L': 'LHP'}.get(pa.get('pitcher_handedness'), 'Unknown'),
        }
        events = sorted(events_by_pa.get(pa['id'], []), key=lambda e: e['event_index'])

        if pa['is_plate_appearance']:
            counts = {**pa_counts(pa['result'], season), **batted_ball_counts(pa)}
            counts['RBI'] = _rbi(pa['result'], events[-1] if events else None)
            rows.append({**shared, 'player_id': batter, **count_columns(pa, events, COUNT_GROUPS), **counts})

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


def rate(top, bottom):
    return top / bottom.where(bottom > 0)       # no chances = blank, not zero


def add_up(log, by, columns):
    """Sum `columns` and count games for each group. `by` = [] gives one total row."""
    groups = by or (lambda _: 0)
    grouped = log.groupby(groups, sort=False)
    out = grouped[columns].sum()
    out.insert(0, 'G', grouped['game_id'].nunique())
    return out.reset_index(drop=not by)


def add_batted_ball_rates(out):
    for kinds, known, of in ((('GB', 'LD', 'FB'), 'typed', 'batted'), (('Pull', 'Cent', 'Oppo'), 'located', 'handed')):
        enough = out[known] >= MIN_KNOWN * out[of]
        for kind in kinds:
            out[f'{kind}%'] = rate(out[kind], out[known]).where(enough)


def babip(out):
    return rate(out['H'] - out['HR'], out['AB'] - out['K'] - out['HR'] + out['SF'])


def summarize(log, by):
    """Counting and rate stats for each group. `by` is a list of log columns; [] gives one total row."""
    out = add_up(log, by, [*COUNTS, 'woba_points'])
    total_bases = out['1B'] + 2 * out['2B'] + 3 * out['3B'] + 4 * out['HR']
    out['BA'] = rate(out['H'], out['AB'])
    out['OBP'] = rate(out['H'] + out['BB'] + out['HBP'], out['AB'] + out['BB'] + out['HBP'] + out['SF'])
    out['SLG'] = rate(total_bases, out['AB'])
    out['OPS'] = out['OBP'] + out['SLG']
    out['wOBA'] = rate(out['woba_points'], out['AB'] + out['BB'] - out['IBB'] + out['SF'] + out['HBP'])
    out['BB%'] = rate(out['BB'], out['PA'])
    out['K%'] = rate(out['K'], out['PA'])
    out['ISO'] = out['SLG'] - out['BA']
    out['BABIP'] = babip(out)
    add_batted_ball_rates(out)
    return out


# --- Display helpers -------------------------------------------------------

# App yellow text on a lighter navy than the other rows
TOTAL_ROW_STYLE = 'background-color: #1b3a6b; color: #f1d71c'
# One level's share of the season above it: a shade lighter than a season row, with softer text
LEVEL_ROW_STYLE = 'background-color: #0d2145; color: #b8c4d9'
LEVEL_INDENT = '\u2003'

BLANK_NOTE = 'Blank when too many of the balls have no record of it.'
BATTED_BALL_HELP = {
    'GB%': f'Ground balls / balls hit, not counting bunts. {BLANK_NOTE}',
    'LD%': f'Line drives / balls hit, not counting bunts. {BLANK_NOTE}',
    'FB%': f'Fly balls and pop-ups / balls hit, not counting bunts. {BLANK_NOTE}',
    'Pull%': f"Balls hit to the batter's own side (left for a righty), by who fielded it. {BLANK_NOTE}",
    'Cent%': f'Balls fielded by the center fielder or pitcher. {BLANK_NOTE}',
    'Oppo%': f'Balls hit to the opposite side (right for a righty), by who fielded it. {BLANK_NOTE}',
}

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
    **BATTED_BALL_HELP,
}


def format_average(value):
    """.312, the way baseball writes it."""
    if pd.isna(value):
        return '–'
    text = f'{value:.3f}'
    return text[1:] if text.startswith('0') else text


def format_percent(value):
    return '–' if pd.isna(value) else f'{value:.1%}'


def format_innings(outs):
    """IP is kept as outs so it adds and sorts correctly; 14 outs reads 4.2."""
    return f'{int(outs) // 3}.{int(outs) % 3}'


LEVEL_ORDER = ['Varsity', 'Junior Varsity', 'Freshman']


def _level_label(log):
    levels = log['level'].unique()
    if len(levels) == 1:
        return 'JV' if levels[0] == 'Junior Varsity' else levels[0]     # the full name gets cut off in the table
    return f'{len(levels)} Levels'


def season_table(log, summarize, grad_year, split_levels=False, split_counts=False):
    """One row per season, newest first, then a Total row when there's more than one season.

    With split_levels, a season played at two or more levels is followed by an indented row for each one.
    With split_counts, Ahead, Even and Behind rows follow each season (or each of its levels) and the Total.
    """
    def row(rows, label, player_class):
        out = summarize(rows, [])
        for i, (name, value) in enumerate((('Season', label), ('Class', player_class), ('Level', _level_label(rows)))):
            out.insert(i, name, value)
        return out

    def add(rows, label, player_class, with_counts=True):
        table.append(row(rows, label, player_class))
        if split_counts and with_counts:
            for group in COUNT_GROUPS:
                in_group = rows[rows['count_group'] == group]
                if len(in_group):
                    table.append(row(in_group, LEVEL_INDENT + group, player_class))

    table = []
    seasons = sorted(log['season'].unique(), reverse=True)
    for season in seasons:
        in_season = log[log['season'] == season]
        player_class = class_in_season(grad_year, season)
        levels = sorted(in_season['level'].unique(), key=lambda v: (LEVEL_ORDER.index(v) if v in LEVEL_ORDER else 9, v))
        show_levels = split_levels and len(levels) > 1
        add(in_season, str(season), player_class, with_counts=not show_levels)
        for level in levels if show_levels else []:
            add(in_season[in_season['level'] == level], f'{LEVEL_INDENT}{season}', player_class)
    if len(seasons) > 1:
        add(log, 'Total', '')
    return pd.concat(table, ignore_index=True)


def leaderboard(log, summarize, players, season=None, split_levels=False, split_counts=False):
    """One row per player, or one for each level and/or count group he has with the splits on.

    `players` is indexed by id with full_name, grad_year and class (today's). Pass the season to show the class
    each player was in then.
    """
    by = ['player_id', *(['level'] if split_levels else []), *(['count_group'] if split_counts else [])]
    out = summarize(log, by)
    who = players.loc[out['player_id']]
    labels = log.groupby(by, sort=False)[['level']].apply(lambda rows: _level_label(rows))
    out['Player'] = who['full_name'].to_numpy()
    out['Class'] = who['class'].to_numpy() if season is None else [class_in_season(y, season) for y in who['grad_year']]
    out['Level'] = labels.to_numpy()     # same groups in the same order as summarize
    if split_counts:
        out['Count'] = out['count_group']
    return out


def _row_style(row):
    if 'Season' not in row:         # leaderboards have no special rows
        style = ''
    elif row['Season'] == 'Total':
        style = TOTAL_ROW_STYLE
    else:
        style = LEVEL_ROW_STYLE if row['Season'].startswith(LEVEL_INDENT) else ''
    return [style] * len(row)


def style_table(df):
    """Format the rates and color the Total and level rows. Numbers stay numbers underneath, so sorting still works."""
    formats = {c: format_percent for c in df.columns if c.endswith('%')}
    formats |= {c: format_average for c in ('BA', 'OBP', 'SLG', 'OPS', 'wOBA', 'ISO', 'BABIP') if c in df.columns}
    if 'IP' in df.columns:
        formats['IP'] = format_innings
    return df.style.format(formats, na_rep='–').apply(_row_style, axis=1)
