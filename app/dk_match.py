"""Match swings from a Diamond Kinetics file to a log of who was hitting when."""
from datetime import datetime

import pandas as pd

# DK's columns in file order, from "swing.uuid" on, once sensorDateTime is dropped.
DK_COLUMNS = [
    "uuid", "created_date", "created_datetime", "swing_power", "max_acceleration",
    "impact_momentum", "max_hand_speed", "max_barrel_speed", "speed_efficiency",
    "trigger_to_impact", "attack_angle", "hand_cast", "distance_in_zone",
    "sensor_time_sec", "vertical_angle", "barrel_x", "barrel_y", "barrel_z",
    "exit_velocity", "potential_distance",
]
WHOLE_NUMBERS = DK_COLUMNS[3:14]
DECIMALS = DK_COLUMNS[14:]
FIRST_COLUMN = 15       # everything before this describes the DK account, not the swing

CLEAR_PAUSE = 15        # seconds without a swing that are clearly a change of hitter
LIKELY_PAUSE = 10       # long enough to be one if a tap is close by
NEARBY = 20             # how far a tap can be from the pause it belongs to
SESSION_MARGIN = 600    # swings this long before the first tap or after the end aren't this session's


def read_dk_file(raw):
    """Turn a DK export, read with pd.read_csv, into one row per swing in time order."""
    if "user.battingOrientation" not in raw.columns:
        raise ValueError("This doesn't look like a Diamond Kinetics file.")
    df = raw.iloc[:, FIRST_COLUMN:].drop(columns=["swing.sensorDateTime"], errors="ignore")
    if df.shape[1] < len(DK_COLUMNS):
        raise ValueError("This Diamond Kinetics file is missing columns.")
    # Anything past DK's own columns was added by hand, and is worked out here instead.
    df = df.iloc[:, :len(DK_COLUMNS)].copy()
    df.columns = DK_COLUMNS
    for col in WHOLE_NUMBERS + DECIMALS:
        numbers = pd.to_numeric(df[col], errors="coerce")
        df[col] = numbers.round() if col in WHOLE_NUMBERS else numbers
    # The rows under the header that aren't swings have no usable id or time.
    df = df[df["uuid"].notna() & df["sensor_time_sec"].between(1.4e9, 4e9)]
    if df.empty:
        raise ValueError("No swings found in this file. DK may have changed its layout.")
    df["uuid"] = df["uuid"].astype(str)
    return (df.drop_duplicates("uuid")
            .sort_values(["sensor_time_sec", "created_datetime"], kind="stable").reset_index(drop=True))


def epoch(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def in_session(swings, turns, ended_at=None):
    """Only the swings from this session, since a file can hold more than one."""
    if not turns:
        return swings.iloc[:0]
    start = epoch(turns[0]["at"]) - SESSION_MARGIN
    end = epoch(ended_at or turns[-1]["at"]) + (SESSION_MARGIN if ended_at else 3 * SESSION_MARGIN)
    return swings[swings["sensor_time_sec"].between(start, end)].reset_index(drop=True)


def match_turns(times, turns):
    """Work out which swing each turn starts with.

    `times` are swing times in seconds, in order. Each tap normally falls in the
    pause while the sensor changes bats. If it doesn't, the longest pause close
    by is used instead, and the turn is marked for checking.

    Returns one dict per turn: `first` (0-based), `count` and `note`.
    """
    taps = [epoch(t["at"]) for t in turns]
    firsts, notes = [], []
    for i, tap in enumerate(taps):
        if i == 0:
            firsts.append(0)
            early = sum(t < tap for t in times)
            notes.append(f"{early} before the first tap" if early else "")
            continue
        start = sum(t < tap for t in times)
        note = ""

        def pause(k):
            return times[k] - times[k - 1] if 0 < k < len(times) else 0

        if 0 < start < len(times) and pause(start) < CLEAR_PAUSE:
            near = [k for k in range(1, len(times)) if times[k - 1] - NEARBY <= tap <= times[k] + NEARBY]
            best = max(near, key=lambda k: (pause(k), -abs(k - start)))
            if pause(best) >= LIKELY_PAUSE:
                start, note = best, "Moved to the nearest pause"
            else:
                note = "Check: no clear pause here"
        firsts.append(max(start, firsts[-1]))
        notes.append(note)
    ends = firsts[1:] + [len(times)]
    return [{"first": f, "count": e - f, "note": n if e > f else "No swings in the DK file"}
            for f, e, n in zip(firsts, ends, notes)]
