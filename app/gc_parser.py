"""Parse a GameChanger play-by-play text dump into plate appearances.

GameChanger's play-by-play export lists the game newest-first. Each half
inning starts with a header like "Top 3rd - Haverford School", followed by
one block per play:

    Single                                   <- result line (gc_pa_results)
    HVRF 1 - DVNP 3 | 1 Out                  <- optional: score and/or outs AFTER the play
    Ball 1, Strike 1 looking, In play.       <- pitch sequence (may hold mid-PA events)
    C Tesfaye singles on a ground ball ...   <- description

Some blocks are missing lines (a runner out with no pitches, a truncated
last play), so the parser classifies lines rather than relying on position.

This module has no Streamlit or Supabase dependency so it can be tested on
its own: `parse_gc_text(text)` returns a ParsedGame.
"""

import re
from dataclasses import dataclass, field

GC_PA_RESULTS = [
    'Strikeout', 'Walk', 'Single', 'Double', 'Triple', 'Home Run', 'Fly Out',
    'Ground Out', 'Line Out', "Fielder's Choice", 'Runner Out', 'Double Play',
    'Triple Play', 'Pop Out', 'Hit By Pitch', "Catcher's Interference",
    'Intentional Walk', 'Error', 'Sacrifice Fly', 'Sacrifice Bunt',
    'Sac Fly', 'Sac Bunt', 'Dropped 3rd Strike', 'Infield Fly', 'Batter Out',
]

INNING_ORDINALS = {
    1: '1st', 2: '2nd', 3: '3rd', 4: '4th', 5: '5th', 6: '6th', 7: '7th', 8: '8th',
    9: '9th', 10: '10th', 11: '11th', 12: '12th', 13: '13th', 14: '14th', 15: '15th',
}

# Results that are not plate appearances: the half inning ended on the bases,
# and the batter comes back up to lead off the next inning.
NON_PA_RESULTS = {'Runner Out'}

HEADER_RE = re.compile(r'^(Top|Bottom) (\d+)(?:st|nd|rd|th) - (.+)$')
SCORE_RE = re.compile(r'^([A-Z0-9]+) (\d+) - ([A-Z0-9]+) (\d+)$')
OUTS_RE = re.compile(r'^(\d) Outs?$')
PITCH_RE = re.compile(r'\b(Ball \d|Strike \d (?:looking|swinging)|Foul(?: tip)?|In play)\b')
HALF_ENDED_RE = re.compile(r'^Half-inning ended', re.I)
AT_BAT_RE = re.compile(r' at bat$')
# Fallback for result names not in GC_PA_RESULTS: every word capitalized, no punctuation.
RESULT_LIKE_RE = re.compile(r"^[A-Z][A-Za-z']*(?: [A-Z0-9][A-Za-z']*){0,3}$")

# Batter name = everything before the first lowercase verb ("strikes", "walks",
# "singles", "is hit by pitch", "grounds into", "out due to", ...).
BATTER_RE = re.compile(r'^(#\d+|[A-Z#][^,]*?)\s+(?=[a-z])')
PITCHING_RE = re.compile(r'(?:^|, )([^,]+?) pitching\b')
# "Lineup changed: L Jung in at pitcher" / "B Doyle in for pitcher L Jung"
NEW_PITCHER_RES = [
    re.compile(r'(?:^|, |: )([^,:]+?) in at pitcher\b'),
    re.compile(r'(?:^|, |: )([^,:]+?) in for pitcher\b'),
]


@dataclass
class PlayBlock:
    half: str                 # 'Top' / 'Bottom'
    inning_num: int
    batting_team: str         # team name from the half-inning header
    result: str
    score_line: tuple | None = None   # (abbrev_a, score_a, abbrev_b, score_b) after the play
    outs_line: int | None = None      # outs after the play, when GC printed it
    pitch_sequence: str | None = None
    description: str | None = None
    ended_half_on_bases: bool = False

    @property
    def inning(self):
        return f"{self.half} {INNING_ORDINALS.get(self.inning_num, f'{self.inning_num}th')}"


@dataclass
class ParsedGame:
    plays: list = field(default_factory=list)          # every PlayBlock, chronological
    team_names: list = field(default_factory=list)     # header team names, [away, home] when known
    abbrevs: list = field(default_factory=list)        # abbreviations seen in score lines
    warnings: list = field(default_factory=list)

    @property
    def away_team(self):
        return next((p.batting_team for p in self.plays if p.half == 'Top'), None)

    @property
    def home_team(self):
        return next((p.batting_team for p in self.plays if p.half == 'Bottom'), None)


def _clean_lines(text):
    return [ln.strip() for ln in text.replace('\r\n', '\n').replace('\r', '\n').split('\n') if ln.strip()]


def _is_pitch_sequence(line):
    return bool(PITCH_RE.search(line)) or line.startswith('Lineup changed') or 'Pickoff attempt' in line


def parse_blocks(text):
    """Split the raw text into PlayBlocks in chronological order."""
    lines = _clean_lines(text)
    game = ParsedGame()

    # Group into half innings (still newest-first at this point).
    halves = []
    current = None
    for line in lines:
        m = HEADER_RE.match(line)
        if m:
            current = {'half': m.group(1), 'num': int(m.group(2)), 'team': m.group(3).strip(), 'lines': []}
            halves.append(current)
        elif current is None:
            game.warnings.append(f"Ignored line before the first inning header: {line!r}")
        else:
            current['lines'].append(line)

    for h in reversed(halves):  # oldest half inning first
        # Split this half inning into plays; each play starts with a result line.
        plays_raw = []
        for line in h['lines']:
            if line in GC_PA_RESULTS:
                plays_raw.append([line])
            elif RESULT_LIKE_RE.match(line):
                game.warnings.append(f"{h['half']} {h['num']}: treated unknown line {line!r} as a play result; add it to GC_PA_RESULTS if that's right.")
                plays_raw.append([line])
            elif AT_BAT_RE.search(line) and not plays_raw:
                continue  # "C Leckman at bat": in-progress PA at the end of the export
            elif plays_raw:
                plays_raw[-1].append(line)
            else:
                game.warnings.append(f"{h['half']} {h['num']}: ignored line {line!r}")

        for raw in reversed(plays_raw):  # oldest play first
            block = PlayBlock(half=h['half'], inning_num=h['num'], batting_team=h['team'], result=raw[0])
            rest = []
            for line in raw[1:]:
                if HALF_ENDED_RE.match(line):
                    block.ended_half_on_bases = True
                    continue
                state = line.split(' | ')
                score_m = SCORE_RE.match(state[0])
                outs_m = OUTS_RE.match(state[-1])
                if score_m or (outs_m and len(state) == 1):
                    if score_m:
                        a, sa, b, sb = score_m.groups()
                        block.score_line = (a, int(sa), b, int(sb))
                        for ab in (a, b):
                            if ab not in game.abbrevs:
                                game.abbrevs.append(ab)
                    if outs_m:
                        block.outs_line = int(outs_m.group(1))
                    continue
                rest.append(line)

            if len(rest) >= 2:
                block.pitch_sequence = ', '.join(rest[:-1])
                block.description = rest[-1]
            elif len(rest) == 1:
                if _is_pitch_sequence(rest[0]):
                    block.pitch_sequence = rest[0]
                else:
                    block.description = rest[0]
            if block.description is None and block.result not in NON_PA_RESULTS:
                game.warnings.append(f"{block.inning}: '{block.result}' has no description line; batter unknown.")
            game.plays.append(block)

    for p in game.plays:
        if p.batting_team not in game.team_names:
            game.team_names.append(p.batting_team)
    return game


def batter_name(description):
    if not description:
        return None
    m = BATTER_RE.match(description)
    return m.group(1).strip() if m else None


def _pitcher_from_description(description):
    if not description:
        return None
    m = PITCHING_RE.search(description)
    return m.group(1).strip() if m else None


def _pitchers_from_sequence(seq):
    """Pitchers who entered during this PA, in order."""
    if not seq:
        return []
    found = []
    for rx in NEW_PITCHER_RES:
        for m in rx.finditer(seq):
            found.append((m.start(), m.group(1).strip()))
    return [name for _, name in sorted(found)]


CONTACT_RE = re.compile(r'\b(hard ground ball|ground ball|line drive|fly ball|pop fly|bunt)\b')
FIELDER_RE = re.compile(r'\b(pitcher|catcher|first baseman|second baseman|third baseman|shortstop|left fielder|center fielder|right fielder)\b')


def batted_ball(description):
    """(contact type, first fielder) from a description, e.g. ('line drive', 'center fielder')."""
    if not description:
        return None, None
    first_clause = description.split(', ')[0]
    c = CONTACT_RE.search(first_clause)
    f = FIELDER_RE.search(first_clause)
    return (c.group(1) if c else None), (f.group(1) if f else None)


def count_pitches(seq):
    """Balls, strikes (incl. fouls and balls in play) and total pitches in a pitch sequence."""
    if not seq:
        return 0, 0, 0
    tokens = PITCH_RE.findall(seq)
    balls = sum(t.startswith('Ball') for t in tokens)
    strikes = len(tokens) - balls
    return balls, strikes, len(tokens)


def build_plate_appearances(game, devon_abbrev, devon_team_match='Devon'):
    """Walk the plays in order, carrying score/outs/pitcher state.

    Returns a list of dicts. Names are raw GC text; matching to player ids is
    done by the caller (it needs the players table).
    """
    devon_is_home = None
    if game.home_team and devon_team_match.lower() in game.home_team.lower():
        devon_is_home = True
    elif game.away_team and devon_team_match.lower() in game.away_team.lower():
        devon_is_home = False

    pas = []
    devon_score = other_score = 0
    outs = 0
    last_half = None
    # Pitcher on the mound for each fielding side, keyed by the half the side fields in:
    # 'Top' -> home team is pitching, 'Bottom' -> away team is pitching.
    pitcher = {'Top': None, 'Bottom': None}

    for p in game.plays:
        half_key = (p.inning_num, p.half)
        if half_key != last_half:
            outs = 0
            last_half = half_key

        for name in _pitchers_from_sequence(p.pitch_sequence):
            pitcher[p.half] = name
        named = _pitcher_from_description(p.description)
        if named:
            pitcher[p.half] = named

        dev_before, oth_before, outs_before = devon_score, other_score, outs
        if p.score_line:
            a, sa, b, sb = p.score_line
            if a == devon_abbrev:
                devon_score, other_score = sa, sb
            elif b == devon_abbrev:
                devon_score, other_score = sb, sa
            else:
                game.warnings.append(f"{p.inning}: score line {a} {sa} - {b} {sb} has no '{devon_abbrev}'; check Devon's GC abbreviation.")
        if p.outs_line is not None:
            outs = p.outs_line

        devon_batting = None if devon_is_home is None else (p.half == 'Bottom') == devon_is_home
        balls, strikes, pitches = count_pitches(p.pitch_sequence)
        contact, fielder = batted_ball(p.description)
        pas.append({
            'inning': p.inning,
            'half': p.half,
            'devon_batting': devon_batting,
            'result': p.result,
            'is_pa': p.result not in NON_PA_RESULTS,
            'batter_name': batter_name(p.description),
            'pitcher_name': pitcher[p.half],
            'outs_before': outs_before,
            'outs_after': outs,
            'devon_score_before': dev_before,
            'devon_score_after': devon_score,
            'other_score_before': oth_before,
            'other_score_after': other_score,
            'balls': balls,
            'strikes': strikes,
            'pitches': pitches,
            'contact_type': contact,
            'fielder': fielder,
            'pitch_sequence': p.pitch_sequence,
            'description': p.description,
        })

    # Back-fill the starting pitcher for PAs before the first time GC named one.
    for half in ('Top', 'Bottom'):
        first = next((pa['pitcher_name'] for pa in pas if pa['half'] == half and pa['pitcher_name']), None)
        for pa in pas:
            if pa['half'] != half:
                continue
            if pa['pitcher_name']:
                break
            pa['pitcher_name'] = first

    return pas, devon_is_home, devon_score, other_score


# --- Player matching -------------------------------------------------------

GC_NAME_COLS = [
    'gc_name_with_number_1', 'gc_name_with_number_2', 'gc_name_with_number_3',
    'gc_name_full_1', 'gc_name_full_2', 'gc_name_full_3',
    'gc_name_initial_1', 'gc_name_initial_2', 'gc_name_initial_3',
]


def build_name_lookup(player_rows, roster=None):
    """Map lowercased GC name -> player row.

    player_rows: iterable of dicts with 'id', 'roster', 'bats', 'throws' and the gc_name_* columns.
    When a name maps to more than one player, players on `roster` win; a
    name that is still ambiguous is left out so it never matches the wrong kid.
    """
    candidates = {}
    for row in player_rows:
        for col in GC_NAME_COLS:
            raw = row.get(col)
            if not raw or not isinstance(raw, str):
                continue
            aliases = {raw.strip()}
            m = re.match(r'^(.*?),\s*(#\d+)$', raw.strip())
            if m:  # "Brady Doyle, #18" -> "Brady Doyle" and "#18"
                aliases |= {m.group(1).strip(), m.group(2)}
            for alias in aliases:
                candidates.setdefault(alias.lower(), {})[row['id']] = row

    lookup = {}
    for alias, rows in candidates.items():
        rows = list(rows.values())
        if len(rows) > 1 and roster:
            on_roster = [r for r in rows if r.get('roster') == roster]
            rows = on_roster or rows
        if len(rows) == 1:
            lookup[alias] = rows[0]
    return lookup


def _hand(value):
    if not value or not isinstance(value, str):
        return None
    return value.strip()[:1].upper() or None   # 'Right' -> 'R', 'Left' -> 'L', 'Switch' -> 'S'


def attach_player_ids(pas, lookup):
    """Fill batter_id/pitcher_id and handedness for Devon's side of each PA."""
    for pa in pas:
        pa['batter_id'] = pa['pitcher_id'] = None
        pa['batter_handedness'] = pa['pitcher_handedness'] = None
        if pa['devon_batting'] is None:
            continue
        batter = lookup.get((pa['batter_name'] or '').lower()) if pa['devon_batting'] else None
        pitcher = lookup.get((pa['pitcher_name'] or '').lower()) if not pa['devon_batting'] else None
        if batter:
            pa['batter_id'] = batter['id']
            pa['batter_handedness'] = _hand(batter.get('bats'))
        if pitcher:
            pa['pitcher_id'] = pitcher['id']
            pa['pitcher_handedness'] = _hand(pitcher.get('throws'))
        # A switch hitter bats from the side opposite the pitcher's arm.
        if pa['batter_handedness'] == 'S' and pa['pitcher_handedness'] in ('R', 'L'):
            pa['batter_handedness'] = 'L' if pa['pitcher_handedness'] == 'R' else 'R'
    return pas


def apply_opponent_hands(pas, batter_hands, pitcher_hands):
    """Fill handedness for opponents from {gc name: 'R'/'L'/'S'} dicts the coach entered."""
    for pa in pas:
        if pa['devon_batting'] is None:
            continue
        if not pa['devon_batting'] and pa['batter_name']:
            pa['batter_handedness'] = batter_hands.get(pa['batter_name']) or None
        if pa['devon_batting'] and pa['pitcher_name']:
            pa['pitcher_handedness'] = pitcher_hands.get(pa['pitcher_name']) or None
        if pa['batter_handedness'] == 'S' and pa['pitcher_handedness'] in ('R', 'L'):
            pa['batter_handedness'] = 'L' if pa['pitcher_handedness'] == 'R' else 'R'
    return pas


PA_TABLE_COLUMNS = [
    'inning', 'batter_id', 'pitcher_id', 'batter_handedness', 'pitcher_handedness', 'result',
    'outs_before', 'outs_after', 'devon_score_before', 'devon_score_after',
    'other_score_before', 'other_score_after',
]


def to_db_rows(pas, game_id):
    """Rows for the plate_appearances table (true plate appearances only)."""
    return [{'game_id': game_id, **{c: pa[c] for c in PA_TABLE_COLUMNS}} for pa in pas if pa['is_pa']]


def parse_gc_text(text):
    return parse_blocks(text)
