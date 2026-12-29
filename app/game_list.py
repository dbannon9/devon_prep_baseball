"""Names and notes for the games behind the stats: which are included, and what's missing from them."""

import re

import pandas as pd

# Played, but never scored in a way we could load. A game drops off this list by itself once it's in the database.
MISSING_GAMES = [
    ('2025-03-26', 'Junior Varsity', "St. Joseph's Prep"),
    ('2025-04-02', 'Junior Varsity', 'La Salle College'),
    ('2025-04-05', 'Junior Varsity', 'Archmere Academy'),
    ('2025-05-10', 'Junior Varsity', 'Upper Merion'),
]
MOST_LISTED = 5     # a longer list goes in the tooltip


def _label(date, opponent, level, home):
    school = re.split(r'\s+(?:Junior )?Varsity\b', opponent or 'Unknown')[0]    # "Father Judge Varsity Crusaders"
    day = pd.Timestamp(date)
    where = '@' if home is False else 'vs'
    team = {'Junior Varsity': ' (JV)', 'Freshman': ' (Fr)'}.get(level, '')
    return f"{day.month}/{day.day}/{day:%y} {where} {school}{team}"


def game_table(games):
    """One row per game, newest first, indexed by id. Takes a list of dicts from the database."""
    rows = [{
        'id': g['id'], 'date': g['date'], 'level': g.get('level'),
        'label': _label(g['date'], g.get('opponent_name'), g.get('level'), g.get('is_devon_home')),
        'conference': bool(g.get('is_in_conference')) and not g.get('is_scrimmage'),
    } for g in games if g.get('date')]
    table = pd.DataFrame(rows, columns=['id', 'date', 'level', 'label', 'conference'])
    return table.sort_values(['date', 'id'], ascending=False).set_index('id')


def missing_games(log, games):
    """Labels of the games we never got, for the seasons and levels in `log`."""
    loaded = set(zip(games['date'], games['level']))
    shown = set(zip(log['season'], log['level']))
    return [_label(date, opponent, level, None) for date, level, opponent in MISSING_GAMES
            if (int(date[:4]), level) in shown and (date, level) not in loaded]


def games_without_hands(log, hand_field, count):
    """Ids of the games with no left/right for some of the plate appearances in `log`. `count` is PA or TBF."""
    return log.loc[(log[hand_field] == 'Unknown') & (log[count] > 0), 'game_id'].unique()


def list_games(labels):
    """(short text, full list or None) for a note about some games."""
    labels = list(labels)
    if len(labels) <= MOST_LISTED:
        return ', '.join(labels), None
    return f'{len(labels)} games', '\n'.join(f'- {label}' for label in labels)
