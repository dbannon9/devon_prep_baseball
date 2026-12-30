"""Run with: python -m pytest tests/"""
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import dk_match as dk

T0 = 1_800_000_000


def turn(seconds, player=1):
    return {"at": datetime.fromtimestamp(T0 + seconds, timezone.utc).isoformat(), "player_id": player, "bat_length": 33}


def swings(*groups):
    return [T0 + s for g in groups for s in g]


A, B, C = range(10, 60, 6), range(100, 150, 6), range(190, 240, 6)


def starts(times, *turns):
    return [(m["first"], m["count"]) for m in dk.match_turns(times, list(turns))]


def test_taps_in_the_pauses():
    assert starts(swings(A, B, C), turn(0), turn(80), turn(170)) == [(0, 9), (9, 9), (18, 9)]


def test_missed_swings_do_not_shift_later_hitters():
    times = swings(list(A)[:-2], B, C)
    assert starts(times, turn(0), turn(80), turn(170)) == [(0, 7), (7, 9), (16, 9)]


@pytest.mark.parametrize("tap", [50, 111])
def test_early_or_late_tap_moves_to_the_pause(tap):
    m = dk.match_turns(swings(A, B), [turn(0), turn(tap)])
    assert m[1]["first"] == 9 and "Moved" in m[1]["note"]


def test_no_pause_is_flagged():
    m = dk.match_turns(swings(range(0, 100, 5)), [turn(-5), turn(52)])
    assert m[1]["first"] == 11 and "Check" in m[1]["note"]


def test_hitter_without_swings():
    m = dk.match_turns(swings(A, C), [turn(0), turn(80), turn(170)])
    assert [x["count"] for x in m] == [9, 0, 9] and "No swings" in m[1]["note"]


def test_swings_before_the_first_tap_are_flagged():
    m = dk.match_turns(swings(A), [turn(20)])
    assert m[0]["count"] == 9 and "2 before" in m[0]["note"]


def dk_file(times, extra=0):
    head = [f"user.{i}" for i in range(14)] + ["user.battingOrientation"]
    cols = ["swing.uuid", "swing.date", "swing.sensorDateTime"] + [f"swing.{i}" for i in range(18)]
    rows = [[None] * (len(head) + len(cols) + extra)] * 2   # DK repeats its headers in two rows
    for i, t in enumerate(times):
        rows.append(["x"] * 15 + [f"id{i}", "2027-01-15", "ignored", "2027-01-15 20:00:00"] + ["50"] * 10 + [str(t)] + ["1.5"] * 6 + ["9"] * extra)
    return pd.DataFrame(rows, columns=head + cols + ["player_id", "bat_length"][:extra])


@pytest.mark.parametrize("extra", [0, 2])
def test_reads_a_dk_file(extra):
    df = dk.read_dk_file(dk_file([T0 + 9, T0], extra))
    assert list(df.columns) == dk.DK_COLUMNS
    assert df["sensor_time_sec"].tolist() == [T0, T0 + 9] and df["potential_distance"].tolist() == [1.5, 1.5]


def test_refuses_other_files():
    with pytest.raises(ValueError):
        dk.read_dk_file(pd.DataFrame({"HitID": [1]}))
    with pytest.raises(ValueError):
        dk.read_dk_file(dk_file(["-", "n/a"]))


def test_other_sessions_in_the_file_are_left_out():
    df = pd.DataFrame({"sensor_time_sec": swings([-7200], A, [9000])})
    assert len(dk.in_session(df, [turn(0)], turn(70)["at"])) == 9
