"""One row per day: sleep metrics, workout totals and the habits derived from them.

This is the "clean" layer that Notion and Google Sheets are fed from. Every rule
lives in `Rules`, so thresholds can be changed in one place.
"""

from __future__ import annotations

import statistics
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from . import sleepscore, storage
from .config import DATA_TYPES
from .timeutil import local_time, parse_duration

# --- rules --------------------------------------------------------------------------

CARDIO_TYPES = frozenset(
    {
        "RUGBY",
        "RUNNING",
        "TRAIL_RUN",
        "TRACK_RUN",
        "TREADMILL",
        "INCLINE_RUN",
        "SWIMMING",
        "SWIMMING_POOL",
        "SWIMMING_OPEN_WATER",
        "SOCCER",
        "FUTSAL",
    }
)
GYM_TYPES = frozenset(
    {
        "STRENGTH_TRAINING",
        "WEIGHTS",
        "WEIGHTLIFTING",
        "FREE_WEIGHTS",
        "WEIGHT_MACHINES",
        "FUNCTIONAL_STRENGTH_TRAINING",
        "POWERLIFTING",
        "OLYMPIC_WEIGHTLIFTING",
        "CROSSFIT",
        "CIRCUIT_TRAINING",
        "CALISTHENICS",
        "BODY_WEIGHT",
    }
)
WALK_TYPES = frozenset({"WALKING", "POWER_WALKING", "NORDIC_WALKING", "HIKING", "DOG_WALKING"})


@dataclass(frozen=True)
class Rules:
    sleep_goal_min: int = 450  # 7h30 asleep
    latest_bedtime: str = "01:00"
    regular_wake_tolerance_min: int = 30
    regular_bedtime_tolerance_min: int = 45
    regularity_window_days: int = 14  # "usual" time = median of the previous N days
    regularity_min_nights: int = 5  # fewer nights than this -> regularity unknown
    # A workout category counts for the day if its sessions add up to either threshold.
    workout_min_minutes: int = 30
    workout_min_zone_minutes: int = 20
    cardio_types: frozenset[str] = field(default=CARDIO_TYPES)
    gym_types: frozenset[str] = field(default=GYM_TYPES)
    walk_types: frozenset[str] = field(default=WALK_TYPES)


# --- output row ---------------------------------------------------------------------


@dataclass
class Day:
    day: date
    # Sleep (main sleep of the night ending this morning)
    bedtime: str | None = None
    wake_time: str | None = None
    minutes_asleep: int | None = None
    minutes_in_bed: int | None = None
    efficiency: float | None = None
    minutes_deep: int | None = None
    minutes_rem: int | None = None
    minutes_light: int | None = None
    minutes_awake: int | None = None
    nap_minutes: int = 0
    awakenings: int | None = None  # awake > 5 min, in the middle of the night
    awake_5min_minutes: int | None = None
    restless_minutes: int | None = None
    sleep_score: int | None = None
    resting_heart_rate: int | None = None
    hrv_ms: float | None = None
    # Workouts (sessions starting this day, summed per category)
    cardio_minutes: int = 0
    cardio_zone_minutes: int = 0
    gym_minutes: int = 0
    gym_zone_minutes: int = 0
    walk_minutes: int = 0
    walk_km: float = 0.0
    activities: str = ""
    # Habits (None = no data to decide)
    habit_sleep_7h30: bool | None = None
    habit_bed_before_1: bool | None = None
    habit_regular_wake: bool | None = None
    habit_regular_bedtime: bool | None = None  # kept as data, not a Notion checkbox
    habit_cardio: bool = False
    habit_gym: bool = False

    def as_dict(self) -> dict[str, Any]:
        row = asdict(self)
        row["day"] = self.day.isoformat()
        return row


# --- building -----------------------------------------------------------------------


def build_days(
    raw_dir: Path,
    start: date,
    end: date,
    rules: Rules = Rules(),
    score_weights: dict[str, float] | None = None,
) -> list[Day]:
    """Rows for every day in [start, end). Reads a wider window for regularity baselines."""
    weights = score_weights or sleepscore.DEFAULT_WEIGHTS
    lookback = start - timedelta(days=rules.regularity_window_days)
    sleep_by_day = _group(raw_dir, "sleep", lookback, end)
    exercise_by_day = _group(raw_dir, "exercise", start, end)
    rhr_by_day = _group(raw_dir, "resting-heart-rate", start, end)
    hrv_by_day = _group(raw_dir, "hrv", start, end)

    nights = {d: _night(points) for d, points in sleep_by_day.items()}
    days = []
    d = start
    while d < end:
        row = Day(day=d)
        night = nights.get(d)
        if night:
            _apply_sleep(row, night, rules, weights)
            _apply_regularity(row, night, nights, rules)
        for p in rhr_by_day.get(d, [])[:1]:
            row.resting_heart_rate = _int(p["dailyRestingHeartRate"].get("beatsPerMinute"))
        for p in hrv_by_day.get(d, [])[:1]:
            hrv = p["dailyHeartRateVariability"].get("averageHeartRateVariabilityMilliseconds")
            row.hrv_ms = round(hrv, 1) if hrv is not None else None
        _apply_workouts(row, exercise_by_day.get(d, []), rules)
        days.append(row)
        d += timedelta(days=1)
    return days


@dataclass(frozen=True)
class _Night:
    start: datetime  # local wall-clock time
    end: datetime
    summary: dict[str, Any]
    nap_minutes: int
    session: dict[str, Any]


def _night(points: list[dict[str, Any]]) -> _Night:
    """Pick the main sleep; other sessions ending the same day count as naps."""
    sessions = [p["sleep"] for p in points]

    def length(s: dict[str, Any]) -> float:
        return (
            local_time(s["interval"]["endTime"], None)
            - local_time(s["interval"]["startTime"], None)
        ).total_seconds()

    flagged = [s for s in sessions if s.get("metadata", {}).get("mainSleep")]
    main = max(flagged or sessions, key=length)
    naps = sum(
        _int(s.get("summary", {}).get("minutesAsleep")) or 0 for s in sessions if s is not main
    )
    iv = main["interval"]
    return _Night(
        start=local_time(iv["startTime"], iv.get("startUtcOffset")),
        end=local_time(iv["endTime"], iv.get("endUtcOffset")),
        summary=main.get("summary", {}),
        nap_minutes=naps,
        session=main,
    )


def _apply_sleep(row: Day, night: _Night, rules: Rules, weights: dict[str, float]) -> None:
    in_bed = round((night.end - night.start).total_seconds() / 60)
    asleep = _int(night.summary.get("minutesAsleep"))
    if asleep is None:
        asleep = in_bed
    stages = {s.get("type"): _int(s.get("minutes")) for s in night.summary.get("stagesSummary", [])}

    row.bedtime = night.start.strftime("%H:%M")
    row.wake_time = night.end.strftime("%H:%M")
    row.minutes_asleep = asleep
    row.minutes_in_bed = in_bed
    row.efficiency = round(asleep / in_bed, 3) if in_bed else None
    row.minutes_deep = stages.get("DEEP")
    row.minutes_rem = stages.get("REM")
    row.minutes_light = stages.get("LIGHT")
    row.minutes_awake = _int(night.summary.get("minutesAwake"))
    row.nap_minutes = night.nap_minutes
    feats = sleepscore.features(night.session)
    row.awakenings = feats.awakenings
    row.awake_5min_minutes = feats.awake_minutes
    row.restless_minutes = feats.restless_minutes
    row.sleep_score = sleepscore.score(feats, weights)

    row.habit_sleep_7h30 = asleep >= rules.sleep_goal_min
    row.habit_bed_before_1 = _evening_minutes(night.start) <= _evening_minutes_str(
        rules.latest_bedtime
    )


def _apply_regularity(row: Day, night: _Night, nights: dict[date, _Night], rules: Rules) -> None:
    previous = [
        nights[row.day - timedelta(days=i)]
        for i in range(1, rules.regularity_window_days + 1)
        if row.day - timedelta(days=i) in nights
    ]
    if len(previous) < rules.regularity_min_nights:
        return
    usual_wake = statistics.median(_evening_minutes(n.end) for n in previous)
    usual_bed = statistics.median(_evening_minutes(n.start) for n in previous)
    row.habit_regular_wake = (
        abs(_evening_minutes(night.end) - usual_wake) <= rules.regular_wake_tolerance_min
    )
    row.habit_regular_bedtime = (
        abs(_evening_minutes(night.start) - usual_bed) <= rules.regular_bedtime_tolerance_min
    )


def _apply_workouts(row: Day, points: list[dict[str, Any]], rules: Rules) -> None:
    names: dict[str, int] = defaultdict(int)
    for p in points:
        ex = p["exercise"]
        kind = ex.get("exerciseType", "")
        iv = ex["interval"]
        wall = local_time(iv["endTime"], None) - local_time(iv["startTime"], None)
        minutes = round((parse_duration(ex.get("activeDuration")) or wall).total_seconds() / 60)
        metrics = ex.get("metricsSummary", {})
        zone = _int(metrics.get("activeZoneMinutes")) or 0
        if kind in rules.cardio_types:
            row.cardio_minutes += minutes
            row.cardio_zone_minutes += zone
        elif kind in rules.gym_types:
            row.gym_minutes += minutes
            row.gym_zone_minutes += zone
        elif kind in rules.walk_types:
            row.walk_minutes += minutes
            row.walk_km += (metrics.get("distanceMillimeters") or 0) / 1_000_000
            continue  # walks are tracked, not listed
        names[ex.get("displayName") or kind.title()] += minutes

    row.walk_km = round(row.walk_km, 2)
    row.activities = ", ".join(f"{n} {m}′" for n, m in sorted(names.items(), key=lambda x: -x[1]))
    row.habit_cardio = (
        row.cardio_minutes >= rules.workout_min_minutes
        or row.cardio_zone_minutes >= rules.workout_min_zone_minutes
    )
    row.habit_gym = (
        row.gym_minutes >= rules.workout_min_minutes
        or row.gym_zone_minutes >= rules.workout_min_zone_minutes
    )


def main_sleep_by_day(raw_dir: Path, start: date, end: date) -> dict[date, dict[str, Any]]:
    """The main sleep session of each night, keyed by wake-up day."""
    return {d: _night(p).session for d, p in _group(raw_dir, "sleep", start, end).items()}


# --- helpers ------------------------------------------------------------------------


def _group(raw_dir: Path, name: str, start: date, end: date) -> dict[date, list[dict[str, Any]]]:
    spec = DATA_TYPES[name]
    out: dict[date, list[dict[str, Any]]] = defaultdict(list)
    for point in storage.read_all(raw_dir, spec):
        d = storage.record_day(spec, point)
        if start <= d < end:
            out[d].append(point)
    return out


def _evening_minutes(t: datetime) -> int:
    """Minutes since 18:00, so that 23:30 < 01:00 < 07:00 compare correctly."""
    return (t.hour * 60 + t.minute - 18 * 60) % (24 * 60)


def _evening_minutes_str(hhmm: str) -> int:
    h, m = (int(x) for x in hhmm.split(":"))
    return (h * 60 + m - 18 * 60) % (24 * 60)


def _int(value: Any) -> int | None:
    return None if value in (None, "") else int(value)
