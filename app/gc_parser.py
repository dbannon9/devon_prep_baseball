"""Parse a GameChanger play-by-play text dump into plate appearances.

GameChanger's play-by-play export lists the game newest-first. Each half
inning starts with a header like "Top 3rd - Haverford School", followed by
one block per play:

    Single                                   <- result line (gc_pa_results)
    HVRF 1 - DVNP 3 | 1 Out                  <- optional: score and/or outs AFTER the play
    Ball 1, Strike 1 looking, In play.       <- pitch sequence (may hold mid-PA events)
    A Smith singles on a ground ball ...     <- description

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
    'FC Double Play',
]

INNING_ORDINALS = {
    1: '1st', 2: '2nd', 3: '3rd', 4: '4th', 5: '5th', 6: '6th', 7: '7th', 8: '8th',
    9: '9th', 10: '10th', 11: '11th', 12: '12th', 13: '13th', 14: '14th', 15: '15th',
}

# Results that are not plate appearances: the half inning ended on the bases,
# and the batter comes back up to lead off the next inning.
# The export can end mid at bat ("A Smith at bat" + pitches), e.g. a walk-off
# run on a passed ball. That's kept as a non-PA play so its pitches and runs count.
UNFINISHED_AT_BAT = 'Unfinished At Bat'
NON_PA_RESULTS = {'Runner Out', UNFINISHED_AT_BAT}

HEADER_RE = re.compile(r'^(Top|Bottom) (\d+)(?:st|nd|rd|th) - (.+)$')
SCORE_RE = re.compile(r'^([A-Z0-9.]+) (\d+) - ([A-Z0-9.]+) (\d+)$')   # "ST.J 3 - DVNP 1" has a dot
OUTS_RE = re.compile(r'^(\d) Outs?$')
PITCH_RE = re.compile(r'\b(Ball \d|Strike \d (?:looking|swinging)|Foul(?: tip)?|In play)\b')
HALF_ENDED_RE = re.compile(r'^Half-inning ended', re.I)
AT_BAT_RE = re.compile(r'^(?P<name>.+) at bat$')
# Fallback for result names not in GC_PA_RESULTS: every word capitalized, no punctuation.
RESULT_LIKE_RE = re.compile(r"^[A-Z][A-Za-z']*(?: [A-Z0-9][A-Za-z']*){0,3}$")

# Batter name = everything before the first lowercase verb ("strikes", "walks",
# "singles", "is hit by pitch", "grounds into", "out due to", ...).
BATTER_RE = re.compile(r'^(#\d+|[A-Z#][^,]*?)\s+(?=[a-z])')
BLANK_PITCHING_RE = re.compile(r'(?:^|, )pitching\b')
PITCHING_RE = re.compile(r'(?:^|, )([^,]+?) pitching\b')
# "Lineup changed: C Brown in at pitcher" / "B Jones in for pitcher C Brown"
# but not "Pinch runner B Jones in for pitcher C Brown", which puts a runner on base.
NOT_A_RUNNER = r'(?!(?:Pinch|Courtesy) runner )'
NEW_PITCHER_RES = [
    re.compile(rf'(?:^|, |: ){NOT_A_RUNNER}([^,:]+?) in at pitcher\b'),
    re.compile(rf'(?:^|, |: ){NOT_A_RUNNER}([^,:]+?) in for pitcher\b'),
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
    batter: str | None = None         # only for an unfinished at bat, from its "A Smith at bat" line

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
    # The web page's text uses non-breaking spaces, which would hide the inning headers.
    text = text.replace('\u00a0', ' ').replace('\r\n', '\n').replace('\r', '\n')
    return [ln.strip() for ln in text.split('\n') if ln.strip()]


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
        at_bat = None
        for line in h['lines']:
            if not plays_raw and at_bat is None and AT_BAT_RE.match(line):
                # "A Smith at bat": the export ends mid at bat (newest play comes first).
                at_bat = AT_BAT_RE.match(line).group('name').strip()
                plays_raw.append([UNFINISHED_AT_BAT])
            elif not plays_raw and _is_pitch_sequence(line):
                continue  # pitches with no "at bat" line before them: nothing to attach them to
            elif line in GC_PA_RESULTS:
                plays_raw.append([line])
            elif RESULT_LIKE_RE.match(line):
                game.warnings.append(f"{h['half']} {h['num']}: treated unknown line {line!r} as a play result; add it to GC_PA_RESULTS if that's right.")
                plays_raw.append([line])
            elif plays_raw:
                plays_raw[-1].append(line)
            else:
                game.warnings.append(f"{h['half']} {h['num']}: ignored line {line!r}")

        if plays_raw and plays_raw[0] == [UNFINISHED_AT_BAT]:
            plays_raw.pop(0)  # nothing happened yet in the unfinished at bat
        for raw in reversed(plays_raw):  # oldest play first
            block = PlayBlock(half=h['half'], inning_num=h['num'], batting_team=h['team'], result=raw[0])
            if raw[0] == UNFINISHED_AT_BAT:
                block.batter = at_bat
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

            if block.result == UNFINISHED_AT_BAT:
                block.pitch_sequence = ', '.join(rest) or None
            elif len(rest) >= 2:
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


def apply_pitcher_overrides(pas, overrides):
    """Set the pitcher on PAs the coach edited ({pa index: name}).

    Each edit also fills forward to later PAs against the same team until GC
    names a pitcher again, so fixing the first PA of a stint fixes the stint.
    """
    for idx in sorted(overrides):
        name = (overrides[idx] or '').strip()
        if not name or not 0 <= idx < len(pas):
            continue
        half = pas[idx]['half']
        pas[idx]['pitcher_name'] = name
        for pa in pas[idx + 1:]:
            if pa['half'] != half:
                continue
            if pa['pitcher_named'] or pa.get('pitcher_overridden'):
                break
            pa['pitcher_name'] = name
        pas[idx]['pitcher_overridden'] = True
    return pas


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
CONTACT_VERBS = {'grounds': 'ground ball', 'flies': 'fly ball', 'lines': 'line drive', 'pops': 'pop fly', 'bunts': 'bunt',
                 'sacrifice fly': 'fly ball', 'sacrifices': 'bunt'}
CONTACT_VERB_RE = re.compile(rf"\b({'|'.join(CONTACT_VERBS)})\b")
FIELDER_RE = re.compile(r'\b(pitcher|catcher|first baseman|second baseman|third baseman|shortstop|left fielder|center fielder|right fielder)\b')
HOMER_FIELD_RE = re.compile(r'\bto (left|center|right) field\b')


def batted_ball(description):
    """(contact type, first fielder) from a description, e.g. ('line drive', 'center fielder')."""
    if not description:
        return None, None
    first_clause, *rest = description.split(', ')
    c = CONTACT_RE.search(first_clause)
    f = FIELDER_RE.search(first_clause)
    # "grounds out to shortstop" has no contact phrase, but the verb says it.
    v = None if c else CONTACT_VERB_RE.search(first_clause)
    contact = c.group(1) if c else CONTACT_VERBS[v.group(1)] if v else None
    if contact and not f and rest:
        # "grounds out, shortstop A Smith to first baseman B Jones": the first name fielded it.
        f = FIELDER_RE.match(rest[0])
    if f:
        return contact, f.group(1)
    # "homers on a fly ball to center field"
    over = HOMER_FIELD_RE.search(first_clause)
    return contact, (f'{over.group(1)} fielder' if over else None)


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

        seq_changes = _pitchers_from_sequence(p.pitch_sequence)
        for name in seq_changes:
            pitcher[p.half] = name
        named = _pitcher_from_description(p.description)
        if named:
            pitcher[p.half] = named
        elif p.description and BLANK_PITCHING_RE.search(p.description):
            # "A Smith walks, pitching." - GC has no name or number for this
            # pitcher, so it's someone new. Leave it unknown for the coach to set.
            if pitcher[p.half] is not None:
                game.warnings.append(f"{p.inning}: GC didn't name the pitcher; set it in the plate appearance table.")
            pitcher[p.half] = None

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
            'batter_name': p.batter or (batter_name(p.description) if p.result not in NON_PA_RESULTS else None),
            'pitcher_name': pitcher[p.half],
            'pitcher_named': bool(seq_changes or named),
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

    # A "Runner Out" play ends the half inning with the batter still at the
    # plate; that batter leads off his team's next half inning.
    for i, pa in enumerate(pas):
        if not pa['is_pa'] and not pa['batter_name']:
            pa['batter_name'] = next((q['batter_name'] for q in pas[i + 1:] if q['half'] == pa['half'] and q['is_pa']), None)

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
            if m:  # "Eli Fox, #7" -> "Eli Fox" and "#7"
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


AUTO_LINK_THRESHOLD = 0.90


def _player_aliases(row):
    first, last = (row.get('first_name') or '').strip(), (row.get('last_name') or '').strip()
    aliases = set()
    if first and last:
        aliases |= {f'{first} {last}', f'{first[0]} {last}'}
    for col in GC_NAME_COLS:
        raw = row.get(col)
        if raw and isinstance(raw, str):
            aliases.add(raw.strip())
            m = re.match(r'^(.*?),\s*#\d+$', raw.strip())
            if m:
                aliases.add(m.group(1).strip())
    return {a.lower() for a in aliases if a}


def _player_label(row):
    return f"{row.get('first_name', '')} {row.get('last_name', '')} ({row.get('roster') or 'no roster'})".strip()


def fuzzy_match_names(names, player_rows, roster=None, threshold=AUTO_LINK_THRESHOLD, top_n=5):
    """Match GC names to players.

    Returns {gc_name: {'player_id', 'score', 'auto', 'suggestions'}} where
    suggestions is [(player_id, label, score), ...] best first. A name is
    auto-linked when its best score is >= threshold and clearly beats the
    runner-up; otherwise player_id is None and the coach picks.
    Players off the selected roster are scored 5 points lower.
    """
    from difflib import SequenceMatcher

    rows = [r for r in player_rows if r.get('id') is not None]
    exact = build_name_lookup(rows, roster=roster)
    out = {}
    for name in names:
        if not name:
            continue
        hit = exact.get(name.lower())
        scored = []
        for row in rows:
            best = max((SequenceMatcher(None, name.lower(), a).ratio() for a in _player_aliases(row)), default=0)
            if roster and row.get('roster') != roster:
                best -= 0.05
            scored.append((row['id'], _player_label(row), round(max(best, 0), 3)))
        scored.sort(key=lambda t: -t[2])
        if hit:
            out[name] = {'player_id': hit['id'], 'score': 1.0, 'auto': True, 'suggestions': scored[:top_n]}
            continue
        top = scored[0] if scored else (None, None, 0)
        runner_up = scored[1][2] if len(scored) > 1 else 0
        auto = top[2] >= threshold and top[2] - runner_up >= 0.03
        out[name] = {'player_id': top[0] if auto else None, 'score': top[2], 'auto': auto, 'suggestions': scored[:top_n]}
    return out


def lookup_with_links(player_rows, roster, links):
    """Exact GC-name lookup plus {gc_name: player_id} links chosen by fuzzy match or the coach."""
    lookup = build_name_lookup(player_rows, roster=roster)
    by_id = {r['id']: r for r in player_rows}
    for name, pid in links.items():
        if name and pid in by_id:
            lookup[name.lower()] = by_id[pid]
    return lookup


def next_free_gc_name_column(row):
    """First empty gc_name_full_*/gc_name_initial_* column, to remember a confirmed link."""
    for col in GC_NAME_COLS[3:] + GC_NAME_COLS[:3]:
        if not row.get(col):
            return col
    return None


def devon_names(pas):
    """GC names on Devon's side: batters when Devon bats, pitchers when Devon fields."""
    names = [pa['batter_name'] for pa in pas if pa['devon_batting'] and pa['batter_name']]
    names += [pa['pitcher_name'] for pa in pas if pa['devon_batting'] is False and pa['pitcher_name']]
    return list(dict.fromkeys(names))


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
    'other_score_before', 'other_score_after', 'contact_type', 'fielder', 'description',
]


def to_db_rows(pas, game_id):
    """Rows for the plate_appearances table, in game order.

    "Runner Out" plays are included so their pitches have a parent row, with
    is_plate_appearance = False so PA/AB counts can filter them out.
    """
    return [{'game_id': game_id, 'is_plate_appearance': pa['is_pa'], **{c: pa[c] for c in PA_TABLE_COLUMNS}} for pa in pas]


# --- Pitch-by-pitch events and base runners -------------------------------

PITCH_RESULTS = {
    'ball': 'ball',
    'looking': 'called_strike',
    'swinging': 'swinging_strike',
    'foul tip': 'foul_tip',
    'foul bunt': 'foul_bunt',
    'foul': 'foul',
    'in play': 'in_play',
}
PITCH_TOKEN_RE = re.compile(r'^(Ball \d|Strike \d (?:looking|swinging)|Foul(?: tip| bunt)?|In play)$', re.I)
BASE_NUM = {'1st': 1, '2nd': 2, '3rd': 3, 'home': 4}

# Where the batter ends up for each result (4 = scored). Outs are absent.
BATTER_DEST = {
    'Single': 1, 'Double': 2, 'Triple': 3, 'Home Run': 4, 'Walk': 1, 'Intentional Walk': 1,
    'Hit By Pitch': 1, 'Error': 1, "Catcher's Interference": 1, "Fielder's Choice": 1,
}

RUNNER_PATTERNS = [
    # (regex on one clause, action) where action is a base number, 'score', 'out' or 'sub'
    # "Courtesy runner B Jones in for C Brown", "Pinch runner B Jones in for pitcher C Brown"
    (re.compile(r'^(?:Lineup changed: )?(?:Courtesy|Pinch) runner (?P<n>.+?) in for (?:pinch runner |runner )?'
                r'(?:pitcher |catcher |first baseman |second baseman |third baseman |shortstop |left fielder '
                r'|center fielder |right fielder |designated hitter )?(?P<o>.+)$', re.I), 'sub'),
    (re.compile(r'^(?P<n>.+?) in for (?:pinch runner |runner )?(?P<o>(?!pitcher\b|at\b).+)$'), 'sub'),
    (re.compile(r'^(?P<n>.+?) (?:scores|steals home|advances to home)\b'), 'score'),
    (re.compile(r'^(?P<n>.+?) (?:picked off|caught stealing|thrown out|out)\b'), 'out'),
    (re.compile(r'^(?P<n>.+?) (?:steals|advances to|remains at|held up at|to) (?P<b>1st|2nd|3rd)\b'), 'base'),
]


ANON_RE = re.compile(
    r'^(?P<verb>scores|steals|advances to|remains at|held up at|caught stealing|out stealing|picked off at|out at)'
    r'(?: (?P<b>1st|2nd|3rd|home))?\b')
KNOWN_ACTION_RE = re.compile(r'Lineup changed|Pickoff attempt|in at |in for |Balk|Wild pitch|Passed ball', re.I)


def _clauses(text):
    return [c.strip().rstrip('.') for c in (text or '').split(', ') if c.strip().rstrip('.')]


class Bases:
    def __init__(self):
        self.on = {1: None, 2: None, 3: None}
        self.runs = 0
        self.outs = 0

    def snapshot(self):
        return dict(self.on)

    def _remove(self, name):
        for b, n in self.on.items():
            if n == name:
                self.on[b] = None
                return b
        return None

    def place(self, name, base):
        """Put a runner on a base, pushing a forced runner ahead of him."""
        if base >= 4:
            self.runs += 1
            return
        occupant = self.on[base]
        if occupant and occupant != name:
            self.place(occupant, base + 1)
        self.on[base] = name

    def _lead_below(self, base):
        """Highest occupied base below `base` (the runner GC most likely means)."""
        return next((b for b in (3, 2, 1) if b < base and self.on[b]), None)

    def _apply_unnamed(self, clause):
        """Runner clause with no name ("scores", "advances to 3rd", "steals 2nd"),
        which newer GC exports print for opponents. Pick the runner by position."""
        m = ANON_RE.match(clause)
        if not m:
            return False
        verb, target = m.group('verb'), BASE_NUM.get(m.group('b') or '', 4)
        if verb in ('remains at', 'held up at'):
            return True
        if verb == 'picked off at':
            frm = target if self.on.get(target) else self._lead_below(4)
        else:  # scores / advances / steals / caught stealing / out at
            frm = self._lead_below(target)
        if frm is None:
            return True
        runner, self.on[frm] = self.on[frm], None
        if verb in ('caught stealing', 'picked off at', 'out at', 'out stealing'):
            self.outs += 1
        elif target >= 4:
            self.runs += 1
        else:
            self.on[target] = runner
        return True

    def apply_clause(self, clause):
        """Apply one runner clause. Returns True if it was a runner event."""
        if clause[:1].islower():
            return self._apply_unnamed(clause)
        for rx, action in RUNNER_PATTERNS:
            m = rx.match(clause)
            if not m:
                continue
            name = m.group('n').strip()
            if action == 'sub':
                old = m.group('o').strip()
                for b, n in self.on.items():
                    if n == old:
                        self.on[b] = name
                        return True
                return False  # a defensive sub, not a pinch runner
            self._remove(name)
            if action == 'score':
                self.runs += 1
            elif action == 'out':
                self.outs += 1
            else:
                self.on[BASE_NUM[m.group('b')]] = name
            return True
        return False


def _pitch_result(token):
    t = token.lower()
    for key, val in PITCH_RESULTS.items():
        if key in t:
            return val
    return None


def build_pitch_events(pas):
    """Add pa['events']: one dict per pitch or mid-PA action, with count, outs and runners.

    Also returns warnings where the count or runs don't line up with what GC printed.
    """
    warnings = []
    bases, last_half = Bases(), None
    mound = {'Top': None, 'Bottom': None}   # pitcher at the end of the previous PA, per fielding side
    for pa in pas:
        key = (pa['inning'])
        if key != last_half:
            bases, last_half = Bases(), key
        bases.runs = 0
        bases.outs = pa['outs_before']
        balls = strikes = 0
        events = []
        changes_mid_pa = bool(_pitchers_from_sequence(pa['pitch_sequence']))
        pitcher_now = (mound[pa['half']] or pa['pitcher_name']) if changes_mid_pa else pa['pitcher_name']

        def add(is_pitch, description, result=None, after_hook=None):
            nonlocal balls, strikes
            before = dict(balls_before=balls, strikes_before=strikes, outs_before=bases.outs,
                          runs_before=bases.runs, **{f'runner_{b}b_before': n for b, n in bases.on.items()})
            if result == 'ball':
                balls = min(balls + 1, 4)
            elif result in ('called_strike', 'swinging_strike', 'foul_tip', 'foul_bunt'):
                strikes = min(strikes + 1, 3)
            elif result == 'foul' and strikes < 2:
                strikes += 1
            if after_hook:
                after_hook()
            events.append({
                'event_index': len(events) + 1,
                'batter_name': pa['batter_name'],
                'pitcher_name': pitcher_now,
                'is_pitch': is_pitch,
                'pitch_result': result,
                'description': description,
                **{k: v for k, v in before.items() if k != 'runs_before'},
                'balls_after': balls, 'strikes_after': strikes, 'outs_after': bases.outs,
                **{f'runner_{b}b_after': n for b, n in bases.on.items()},
                'runs_scored': bases.runs - before['runs_before'],
            })

        for token in _clauses(pa['pitch_sequence']):
            if PITCH_TOKEN_RE.match(token):
                result = _pitch_result(token)
                add(True, token, result)
                gc_num = re.match(r'^(Ball|Strike) (\d)', token)
                if gc_num:
                    expected = balls if gc_num.group(1) == 'Ball' else strikes
                    if int(gc_num.group(2)) != expected:
                        warnings.append(f"{pa['inning']}, {pa['batter_name']}: count drifted at '{token}' (tracked {balls}-{strikes}).")
            else:
                new_pitchers = _pitchers_from_sequence(token)
                if new_pitchers:
                    pitcher_now = new_pitchers[-1]
                matched = []
                add(False, token, None, after_hook=lambda t=token: matched.append(bases.apply_clause(t)))
                if not matched[0] and not KNOWN_ACTION_RE.search(token) and len(events) > 1:
                    # Trailing detail like "pitcher #4" after "picked off at 2nd": fold it in.
                    extra = events.pop()
                    events[-1]['description'] += ', ' + extra['description']

        # The play itself: batter result plus runner movement from the description.
        def finish():
            clauses = _clauses(pa['description'])
            if pa['is_pa'] and clauses:
                clauses = clauses[1:]           # first clause is the batter
            for c in clauses:
                bases.apply_clause(c)
            dest = BATTER_DEST.get(pa['result'])
            already_moved = pa['batter_name'] and pa['batter_name'] in bases.on.values()  # "X advances to 2nd on the throw"
            if pa['is_pa'] and dest and not already_moved:
                bases.place(pa['batter_name'] or f"unnamed batter {id(pa)}", dest)
            elif pa['is_pa'] and not dest:
                bases.outs += 1 if pa['outs_after'] > bases.outs else 0
            bases.outs = max(bases.outs, pa['outs_after'])  # GC's printed outs win (double plays etc.)

        if pa['result'] == 'Hit By Pitch':
            add(True, 'Hit by pitch', 'hit_by_pitch', after_hook=finish)
        elif events and events[-1]['is_pitch'] and (pa['result'] not in NON_PA_RESULTS):
            # Movement on the play belongs to the last pitch (ball 4, strike 3, in play).
            last = events.pop()
            bases.on = {b: last[f'runner_{b}b_before'] for b in (1, 2, 3)}
            bases.outs, bases.runs = last['outs_before'], bases.runs - last['runs_scored']
            balls, strikes = last['balls_before'], last['strikes_before']
            add(True, last['description'], last['pitch_result'], after_hook=finish)
        elif pa['description']:
            add(False, pa['description'], None, after_hook=finish)
        else:
            finish()
            if events:  # fold the end-of-play state into the last event
                events[-1].update({'outs_after': bases.outs, **{f'runner_{b}b_after': n for b, n in bases.on.items()}})

        bat_before = pa['devon_score_before'] if pa['devon_batting'] else pa['other_score_before']
        bat_after = pa['devon_score_after'] if pa['devon_batting'] else pa['other_score_after']
        if pa['devon_batting'] is not None and bases.runs != bat_after - bat_before:
            warnings.append(f"{pa['inning']}, {pa['batter_name']}: tracked {bases.runs} run(s) but the score changed by {bat_after - bat_before}.")
        pa['events'] = events
        pa['runs_on_play'] = bases.runs
        mound[pa['half']] = pa['pitcher_name']
        if bases.outs >= 3:
            bases.on = {1: None, 2: None, 3: None}
    return warnings


def attach_event_player_ids(pas, lookup):
    """Player ids on each event for Devon's side: batter and runners when Devon bats, pitcher when Devon fields."""
    def pid(name):
        row = lookup.get((name or '').lower())
        return row['id'] if row else None

    for pa in pas:
        for e in pa.get('events', []):
            devon_bat = pa['devon_batting']
            e['batter_id'] = pid(e['batter_name']) if devon_bat else None
            e['pitcher_id'] = pid(e['pitcher_name']) if devon_bat is False else None
            for when in ('before', 'after'):
                # Occupancy for both teams, e.g. '1-3' = runners on 1st and 3rd, '---' = empty
                e[f'bases_{when}'] = ''.join(str(b) if e[f'runner_{b}b_{when}'] else '-' for b in (1, 2, 3))
                for b in (1, 2, 3):
                    e[f'runner_{b}b_{when}_id'] = pid(e[f'runner_{b}b_{when}']) if devon_bat else None
    return pas


PITCH_TABLE_COLUMNS = [
    'batter_id', 'pitcher_id',
    'runner_1b_before_id', 'runner_2b_before_id', 'runner_3b_before_id',
    'runner_1b_after_id', 'runner_2b_after_id', 'runner_3b_after_id',
    'event_index', 'is_pitch', 'pitch_result', 'description',
    'balls_before', 'strikes_before', 'balls_after', 'strikes_after', 'outs_before', 'outs_after',
    'bases_before', 'bases_after', 'runs_scored',
]


def to_pitch_rows(pa, plate_appearance_id):
    return [{'plate_appearance_id': plate_appearance_id, **{c: e.get(c) for c in PITCH_TABLE_COLUMNS}} for e in pa['events']]


def parse_gc_text(text):
    return parse_blocks(text)
