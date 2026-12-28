"""Match charted pitches to the scored pitches of the same game.

One student scores and another charts, on separate devices, so either can miss
a pitch. Each half inning is aligned like two versions of the same text: keep
the order, allow gaps, and only pair pitches whose results agree.

No Streamlit or Supabase dependency, so it can be tested on its own.
"""

GAP = -1
# The charting screen has one "foul" button; the scorebook splits it out.
SAME = {'foul_tip': 'foul', 'foul_bunt': 'foul'}


def _similarity(chart, scored):
    """Score for pairing two pitches, or None if their results disagree."""
    if chart['pitch_result'] != SAME.get(scored['pitch_result'], scored['pitch_result']):
        return None
    score = 2
    if (chart['balls_before'], chart['strikes_before']) == (scored['balls_before'], scored['strikes_before']):
        score += 2
    for who in ('pitcher_id', 'batter_id'):
        if chart.get(who) and scored.get(who):
            score += 1 if chart[who] == scored[who] else -2
    return score


def _align(chart, scored):
    n, m = len(chart), len(scored)
    best = [[(i + j) * GAP if not (i and j) else 0 for j in range(m + 1)] for i in range(n + 1)]
    pairable = {}
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            sim = _similarity(chart[i - 1], scored[j - 1])
            options = [best[i - 1][j] + GAP, best[i][j - 1] + GAP]
            if sim is not None:
                pairable[i, j] = best[i - 1][j - 1] + sim
                options.append(pairable[i, j])
            best[i][j] = max(options)
    pairs, i, j = [], n, m
    while i and j:
        if pairable.get((i, j)) == best[i][j]:
            pairs.append((chart[i - 1], scored[j - 1]))
            i, j = i - 1, j - 1
        elif best[i][j] == best[i - 1][j] + GAP:
            i -= 1
        else:
            j -= 1
    return pairs[::-1]


def match_pitches(charted, scored):
    """[{'charted_id', 'pitch_id'}] for every confident pair.

    charted: charted_pitches rows in pitch_number order.
    scored: pitches rows in game order, each with its plate appearance's 'inning';
            rows with is_pitch False are ignored.
    """
    links = []
    for inning in dict.fromkeys(c['inning'] for c in charted if c['inning']):
        pairs = _align([c for c in charted if c['inning'] == inning],
                       [s for s in scored if s['inning'] == inning and s['is_pitch']])
        links += [{'charted_id': c['id'], 'pitch_id': s['id']} for c, s in pairs]
    return links
