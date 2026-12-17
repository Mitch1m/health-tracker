"""Our sleep score, modelled on the structure of Fitbit's (which is not in the API).

The score is a weighted sum of four components, each between 0 and 1:

- duration    minutes asleep vs an 8h need (saturates above it)
- stages      deep + REM share of sleep, full at 40%
- calm        restlessness: short awakenings and awake bits of <= 5 min, 0 at 10% of sleep
- continuity  awake minutes in blocks longer than 5 min (real awakenings), 0 at 45 min

Default weights follow the published structure (duration ~50%). `fit` calibrates the
weights against scores read from the Fitbit app, with non-negative least squares.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .timeutil import parse_timestamp

COMPONENTS = ("duration", "stages", "calm", "continuity")
DEFAULT_WEIGHTS: dict[str, float] = {
    "base": 0.0,
    "duration": 50.0,
    "stages": 20.0,
    "calm": 15.0,
    "continuity": 15.0,
}
SLEEP_NEED_MIN = 480


@dataclass(frozen=True)
class SleepFeatures:
    minutes_asleep: int
    minutes_deep: int | None
    minutes_rem: int | None
    restless_minutes: int  # short awakenings + interior awake segments <= 5 min
    awakenings: int  # interior awake segments > 5 min
    awake_minutes: int  # total minutes of those awakenings


def _minutes(segment: dict[str, Any]) -> int:
    start, end = parse_timestamp(segment["startTime"]), parse_timestamp(segment["endTime"])
    return round((end - start).total_seconds() / 60)


def features(sleep: dict[str, Any]) -> SleepFeatures:
    """Features of one sleep session (the `sleep` payload of a data point)."""
    summary = sleep.get("summary", {})
    stages = {s.get("type"): s.get("minutes") for s in summary.get("stagesSummary", [])}
    interval = sleep["interval"]
    restless = sum(_minutes(s) for s in sleep.get("shortAwakenings", []))
    awakenings = awake_minutes = 0
    for seg in sleep.get("stages", []):
        if seg.get("type") != "AWAKE":
            continue
        # Awake time right at the start or end of the session is falling asleep / getting up.
        if seg["startTime"] == interval["startTime"] or seg["endTime"] == interval["endTime"]:
            continue
        m = _minutes(seg)
        if m > 5:
            awakenings += 1
            awake_minutes += m
        else:
            restless += m

    def as_int(v: Any) -> int | None:
        return None if v in (None, "") else int(v)

    asleep = as_int(summary.get("minutesAsleep"))
    if asleep is None:
        asleep = _minutes(interval)
    return SleepFeatures(
        minutes_asleep=asleep,
        minutes_deep=as_int(stages.get("DEEP")),
        minutes_rem=as_int(stages.get("REM")),
        restless_minutes=restless,
        awakenings=awakenings,
        awake_minutes=awake_minutes,
    )


def components(f: SleepFeatures) -> dict[str, float]:
    t = max(f.minutes_asleep, 1)
    if f.minutes_deep is None or f.minutes_rem is None:
        phases = 0.75  # no stage data: assume an average night
    else:
        phases = min((f.minutes_deep + f.minutes_rem) / t / 0.40, 1.0)
    return {
        "duration": min(f.minutes_asleep / SLEEP_NEED_MIN, 1.0),
        "stages": phases,
        "calm": 1.0 - min(f.restless_minutes / t / 0.10, 1.0),
        "continuity": 1.0 - min(f.awake_minutes / 45, 1.0),
    }


def score(f: SleepFeatures, weights: dict[str, float] = DEFAULT_WEIGHTS) -> int:
    c = components(f)
    raw = weights.get("base", 0.0) + sum(weights[k] * c[k] for k in COMPONENTS)
    return round(min(max(raw, 0.0), 100.0))


# --- calibration --------------------------------------------------------------------


def fit(samples: list[tuple[SleepFeatures, float]]) -> dict[str, float]:
    """Least-squares weights (non-negative for the components) for base + components."""
    active = list(COMPONENTS)
    while True:
        names = ["base", *active]
        rows = [[1.0, *(components(f)[k] for k in active)] for f, _ in samples]
        w = _least_squares(rows, [y for _, y in samples])
        negative = [(v, n) for n, v in zip(names[1:], w[1:], strict=True) if v < 0]
        if not negative:
            weights = dict.fromkeys(COMPONENTS, 0.0)
            weights.update(zip(names, w, strict=True))
            return {k: round(v, 2) for k, v in weights.items()}
        active.remove(min(negative)[1])  # drop the most negative component, refit


def leave_one_out_mae(samples: list[tuple[SleepFeatures, float]]) -> float:
    """Error on nights the model did not see: an honest measure with few samples."""
    errors = []
    for i, (f, y) in enumerate(samples):
        w = fit(samples[:i] + samples[i + 1 :])
        errors.append(abs(score(f, w) - y))
    return sum(errors) / len(errors)


def mae(samples: list[tuple[SleepFeatures, float]], weights: dict[str, float]) -> float:
    return sum(abs(score(f, weights) - y) for f, y in samples) / len(samples)


def load_weights(path: Path) -> dict[str, float]:
    """Calibrated weights: env SLEEP_SCORE_WEIGHTS (JSON, used in CI), else the file."""
    if os.environ.get("SLEEP_SCORE_WEIGHTS"):
        return {**DEFAULT_WEIGHTS, **json.loads(os.environ["SLEEP_SCORE_WEIGHTS"])}
    if path.exists():
        return {**DEFAULT_WEIGHTS, **json.loads(path.read_text(encoding="utf-8"))}
    return dict(DEFAULT_WEIGHTS)


def save_weights(path: Path, weights: dict[str, float]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(weights, indent=2) + "\n", encoding="utf-8")


def _least_squares(rows: list[list[float]], y: list[float]) -> list[float]:
    """Solve (XᵀX + λI) w = Xᵀy by Gaussian elimination (tiny ridge for stability)."""
    n = len(rows[0])
    a = [
        [sum(r[i] * r[j] for r in rows) + (1e-6 if i == j else 0.0) for j in range(n)]
        for i in range(n)
    ]
    b = [sum(r[i] * yi for r, yi in zip(rows, y, strict=True)) for i in range(n)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(a[r][col]))
        a[col], a[pivot] = a[pivot], a[col]
        b[col], b[pivot] = b[pivot], b[col]
        for r in range(col + 1, n):
            factor = a[r][col] / a[col][col]
            for c in range(col, n):
                a[r][c] -= factor * a[col][c]
            b[r] -= factor * b[col]
    w = [0.0] * n
    for r in range(n - 1, -1, -1):
        w[r] = (b[r] - sum(a[r][c] * w[c] for c in range(r + 1, n))) / a[r][r]
    return w
