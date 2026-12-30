import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import batting_stats as bs
import pitching_stats as ps

A, B, C = 1, 2, 3       # our pitchers


class Game:
    """Builds a game half inning by half inning, keeping score and outs."""
    def __init__(self, home=True):
        self.home, self.pas, self.events = home, [], []
        self.devon = self.other = 0

    def _add(self, half, pitcher, result, outs, runs, hand=None, events=(), **extra):
        ours_up = pitcher is None
        before = (self.devon, self.other)
        if ours_up:
            self.devon += runs
        else:
            self.other += runs
        last = self.pas[-1] if self.pas else None
        start = last['outs_after'] if last and last['inning'] == half else 0
        pa = {'id': len(self.pas) + 1, 'game_id': 1, 'inning': half, 'batter_id': 99 if ours_up else None,
              'pitcher_id': pitcher, 'result': result, 'is_plate_appearance': result != 'Runner Out',
              'batter_handedness': hand, 'outs_before': start, 'outs_after': start + outs,
              'devon_score_before': before[0], 'devon_score_after': self.devon,
              'other_score_before': before[1], 'other_score_after': self.other, **extra}
        self.pas.append(pa)
        for i, (bases_before, bases_after, scored) in enumerate(events or [('---', '---', runs)]):
            self.events.append({'plate_appearance_id': pa['id'], 'event_index': i + 1, 'is_pitch': True, 'pitcher_id': pitcher,
                                'bases_before': bases_before, 'bases_after': bases_after, 'runs_scored': scored})

    def pitch(self, inning, pitcher, outs=3, runs=0):
        half = f"{'Top' if self.home else 'Bottom'} {inning}th"
        if runs:
            self._add(half, pitcher, 'Home Run', 0, runs)
        for _ in range(outs):
            self._add(half, pitcher, 'Strikeout', 1, 0)

    def bat(self, inning, runs=0):
        half = f"{'Bottom' if self.home else 'Top'} {inning}th"
        self._add(half, None, 'Home Run' if runs else 'Strikeout', 0 if runs else 1, runs)

    def face(self, inning, pitcher, result, outs=0, runs=0, before='---', after='---', **extra):
        half = f"{'Top' if self.home else 'Bottom'} {inning}th"
        self._add(half, pitcher, result, outs, runs, events=[(before, after, runs)], **extra)

    def game(self):
        return {'id': 1, 'date': '2026-04-01', 'level': 'Varsity', 'is_devon_home': self.home,
                'devon_score': self.devon, 'opponent_score': self.other}

    def decisions(self):
        by_pa = {}
        for e in self.events:
            by_pa.setdefault(e['plate_appearance_id'], []).append(e)
        return ps.decisions(self.game(), self.pas, by_pa)

    def stats(self):
        log = ps.pitching_log([self.game()], self.pas, self.events)
        return ps.summarize(log, ['player_id']).set_index('player_id')


def innings(g, pitchers, runs_for=None):
    """pitchers: one per inning. runs_for: {inning: devon runs}."""
    for i, p in enumerate(pitchers, 1):
        if g.home:
            g.pitch(i, p)
            g.bat(i, (runs_for or {}).get(i, 0))
        else:
            g.bat(i, (runs_for or {}).get(i, 0))
            g.pitch(i, p)


def test_starter_win_and_one_inning_save():
    g = Game()
    innings(g, [A] * 6 + [B], {1: 2})
    assert g.decisions() == {'GS': A, 'W': A, 'SV': B}


def test_starter_needs_four_innings_so_top_reliever_wins():
    g = Game()
    innings(g, [A] * 3 + [B] * 3 + [C], {1: 5})
    assert g.decisions() == {'GS': A, 'W': B}          # up 5, so no save for C


def test_starter_needs_only_three_innings_in_a_short_game():
    g = Game()
    innings(g, [A] * 3 + [B] * 2, {1: 9})
    assert g.decisions()['W'] == A


def test_win_goes_to_pitcher_of_record_when_lead_was_taken_for_good():
    g = Game()
    g.pitch(1, A); g.bat(1, 1)
    g.pitch(2, A, runs=1); g.bat(2)
    g.pitch(3, B); g.bat(3, 1)
    for i in range(4, 8):
        g.pitch(i, C); g.bat(i)
    assert g.decisions() == {'GS': A, 'W': B, 'SV': C}


def test_road_starter_gets_the_win_when_we_score_before_he_pitches():
    g = Game(home=False)
    innings(g, [A] * 7, {1: 1})
    assert g.decisions() == {'GS': A, 'W': A}


def test_save_with_tying_run_on_deck():
    def finish(lead):
        g = Game()
        innings(g, [A] * 6, {1: lead})
        g.pitch(7, A, outs=2); g.pitch(7, B, outs=1)
        return g.decisions().get('SV')
    assert finish(2) == B and finish(3) is None


def test_blown_lead_is_not_a_save():
    g = Game()
    innings(g, [A] * 6, {1: 1})
    g.pitch(7, B, runs=1); g.bat(7, 1)
    assert g.decisions() == {'GS': A, 'W': B}


def test_loss_goes_to_the_pitcher_who_put_the_runner_on():
    g = Game()
    g.face(1, A, 'Walk', after='1--')
    g.face(1, B, 'Double', runs=1, before='1--', after='-2-')
    g.pitch(1, B)
    g.bat(1)
    assert g.decisions() == {'GS': A, 'L': A}


def test_loss_after_a_force_stays_with_the_first_pitcher():
    g = Game()
    g.face(1, A, 'Walk', after='1--')
    g.face(1, B, "Fielder's Choice", outs=1, before='1--', after='1--')
    g.face(1, B, 'Triple', runs=1, before='1--', after='--3')
    assert g.decisions()['L'] == A


def test_unnamed_pitcher_means_no_win_or_loss():
    g = Game()
    innings(g, [A] * 6, {1: 2})
    g.pitch(7, None)
    g.pas[-1]['batter_id'] = g.pas[-2]['batter_id'] = g.pas[-3]['batter_id'] = None
    assert g.decisions() == {'GS': A}


def test_rates_and_innings():
    g = Game()
    for result, outs in [('Strikeout', 1), ('Walk', 0), ('Single', 0), ('Ground Out', 1), ('Runner Out', 1)]:
        g.face(1, A, result, outs=outs)
    g.face(2, A, 'Fly Out', outs=1)
    s = g.stats().loc[A]
    assert (s.G, s.TBF, s.IP) == (1, 5, 4)
    assert s['K%'] == s['BB%'] == pytest.approx(.2)
    assert s.BABIP == pytest.approx(1 / 3)
    assert bs.format_innings(s.IP) == '1.1'


def test_batted_ball_types_and_directions():
    g = Game()
    for contact, fielder, hand in [('hard ground ball', 'shortstop', 'R'), ('line drive', 'left fielder', 'L'),
                                   ('pop fly', 'first baseman', 'L'), ('fly ball', 'center fielder', 'R'),
                                   ('bunt', 'pitcher', 'R')]:
        g.face(1, A, 'Single', contact_type=contact, fielder=fielder, hand=hand)
    s = g.stats().loc[A]
    assert s[['GB%', 'LD%', 'FB%']].tolist() == [.25, .25, .5]
    assert s[['Pull%', 'Cent%', 'Oppo%']].tolist() == [.5, .25, .25]


def test_rates_stay_blank_when_only_outs_have_a_type():
    g = Game()
    for result in ('Ground Out', 'Fly Out', 'Single', 'Single'):
        g.face(1, A, result, hand='R')
    assert g.stats().loc[A, ['GB%', 'LD%', 'FB%', 'Pull%', 'Cent%', 'Oppo%']].isna().all()


def test_scrimmages_are_marked():
    g = Game()
    g.pitch(1, A)
    for extra, expected in (({}, False), ({'is_scrimmage': None}, False), ({'is_scrimmage': True}, True)):
        assert set(ps.pitching_log([{**g.game(), **extra}], g.pas, g.events)['is_scrimmage']) == {expected}


def test_pitcher_is_ahead_when_the_hitter_is_behind():
    g = Game()
    for result in ('Strikeout', 'Walk', 'Single'):
        g.face(1, 1, result)
    for e, (balls, strikes) in zip(g.events, [(0, 2), (3, 1), (3, 2)]):
        e.update(balls_before=balls, strikes_before=strikes)
    log = ps.pitching_log([g.game()], g.pas, g.events)
    log = log[log['TBF'] > 0]
    assert log['count'].tolist() == ['0-2', '3-1', '3-2']
    assert log['count_group'].tolist() == ['Ahead', 'Behind', 'Even']
