"""Turn raw data points into small readable rows (a first, minimal "clean" layer)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from .timeutil import local_time, parse_duration


@dataclass(frozen=True)
class Night:
    day: date  # the morning you woke up
    bedtime: str
    wake_time: str
    minutes_asleep: int
    minutes_deep: int | None
    minutes_rem: int | None
    minutes_light: int | None
    minutes_awake: int | None
    is_main_sleep: bool


@dataclass(frozen=True)
class Workout:
    day: date
    start_time: str
    name: str
    active_minutes: int
    avg_heart_rate: int | None
    calories_kcal: float | None
    distance_km: float | None


def _int(value: Any) -> int | None:
    return None if value in (None, "") else int(value)


def to_night(point: dict[str, Any]) -> Night:
    sleep = point["sleep"]
    interval = sleep["interval"]
    start = local_time(interval["startTime"], interval.get("startUtcOffset"))
    end = local_time(interval["endTime"], interval.get("endUtcOffset"))
    summary = sleep.get("summary", {})
    stages = {s.get("type"): _int(s.get("minutes")) for s in summary.get("stagesSummary", [])}
    asleep = _int(summary.get("minutesAsleep"))
    if asleep is None:  # summary missing: fall back to the whole interval
        asleep = int((end - start).total_seconds() // 60)
    return Night(
        day=end.date(),
        bedtime=start.strftime("%H:%M"),
        wake_time=end.strftime("%H:%M"),
        minutes_asleep=asleep,
        minutes_deep=stages.get("DEEP"),
        minutes_rem=stages.get("REM"),
        minutes_light=stages.get("LIGHT"),
        minutes_awake=_int(summary.get("minutesAwake")),
        is_main_sleep=bool(sleep.get("metadata", {}).get("mainSleep", True)),
    )


def to_workout(point: dict[str, Any]) -> Workout:
    ex = point["exercise"]
    interval = ex["interval"]
    start = local_time(interval["startTime"], interval.get("startUtcOffset"))
    end = local_time(interval["endTime"], interval.get("endUtcOffset"))
    active = parse_duration(ex.get("activeDuration")) or (end - start)
    metrics = ex.get("metricsSummary", {})
    distance_mm = metrics.get("distanceMillimeters")
    return Workout(
        day=start.date(),
        start_time=start.strftime("%H:%M"),
        name=ex.get("displayName") or ex.get("exerciseType", "?").title(),
        active_minutes=round(active.total_seconds() / 60),
        avg_heart_rate=_int(metrics.get("averageHeartRateBeatsPerMinute")),
        calories_kcal=metrics.get("caloriesKcal"),
        distance_km=round(float(distance_mm) / 1_000_000, 2) if distance_mm else None,
    )


def _fmt_minutes(m: int | None) -> str:
    return "-" if m is None else f"{m // 60}h{m % 60:02d}"


def format_nights(nights: list[Night]) -> str:
    lines = ["Giorno      Letto  Sveglia  Dormito  Profondo  REM    Leggero  Sveglio"]
    for n in sorted(nights, key=lambda n: (n.day, n.bedtime)):
        nap = "" if n.is_main_sleep else "  (pisolino)"
        lines.append(
            f"{n.day}  {n.bedtime}  {n.wake_time}    {_fmt_minutes(n.minutes_asleep):>6}"
            f"   {_fmt_minutes(n.minutes_deep):>6}  {_fmt_minutes(n.minutes_rem):>5}"
            f"  {_fmt_minutes(n.minutes_light):>6}  {_fmt_minutes(n.minutes_awake):>6}{nap}"
        )
    main = [n.minutes_asleep for n in nights if n.is_main_sleep]
    if main:
        lines.append(
            f"\nMedia sonno principale: {_fmt_minutes(round(sum(main) / len(main)))}"
            f" su {len(main)} notti"
        )
    return "\n".join(lines)


def format_workouts(workouts: list[Workout]) -> str:
    lines = ["Giorno      Ora    Attività              Minuti  FC media  kcal   km"]
    for w in sorted(workouts, key=lambda w: (w.day, w.start_time)):
        hr = "-" if w.avg_heart_rate is None else str(w.avg_heart_rate)
        kcal = "-" if w.calories_kcal is None else f"{w.calories_kcal:.0f}"
        km = "-" if w.distance_km is None else f"{w.distance_km:.2f}"
        lines.append(
            f"{w.day}  {w.start_time}  {w.name[:20]:<20}  {w.active_minutes:>6}  {hr:>8}"
            f"  {kcal:>4}  {km:>5}"
        )
    if workouts:
        total = sum(w.active_minutes for w in workouts)
        lines.append(f"\n{len(workouts)} allenamenti, {_fmt_minutes(total)} totali")
    return "\n".join(lines)
