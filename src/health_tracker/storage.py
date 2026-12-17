"""Raw data store: the API responses, untouched, one JSON file per data type and day.

Layout: data/raw/<data_type>/<YYYY-MM-DD>.json

Writing is idempotent: re-downloading a date window replaces exactly the files of
that window, so the store always mirrors what the API returned for it (records
edited or deleted in the Google Health app are updated or removed too).
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from .config import DataTypeSpec
from .timeutil import civil_day


def record_day(spec: DataTypeSpec, point: dict[str, Any]) -> date:
    payload = point[spec.payload_key]
    if spec.day_from == "date":
        d = payload["date"]
        return date(d["year"], d["month"], d["day"])
    return civil_day(payload["interval"], spec.day_from)


def write_window(
    raw_dir: Path,
    spec: DataTypeSpec,
    points: Iterable[dict[str, Any]],
    start: date,
    end: date,
) -> dict[date, int]:
    """Store `points` fetched for [start, end). Returns the number of records per day."""
    by_day: dict[date, list[dict[str, Any]]] = defaultdict(list)
    for point in points:
        by_day[record_day(spec, point)].append(point)

    folder = raw_dir / spec.api_name
    folder.mkdir(parents=True, exist_ok=True)
    fetched_at = datetime.now(UTC).isoformat(timespec="seconds")

    day = start
    while day < end:
        path = folder / f"{day.isoformat()}.json"
        records = sorted(by_day.get(day, []), key=lambda p: p.get("name", ""))
        if records:
            _atomic_write(
                path,
                {
                    "data_type": spec.api_name,
                    "day": day.isoformat(),
                    "fetched_at": fetched_at,
                    "data_points": records,
                },
            )
        elif path.exists():
            path.unlink()  # the record no longer exists upstream
        day += timedelta(days=1)

    return {d: len(v) for d, v in sorted(by_day.items()) if start <= d < end}


def read_all(raw_dir: Path, spec: DataTypeSpec) -> list[dict[str, Any]]:
    """Every stored data point of a type, oldest day first."""
    folder = raw_dir / spec.api_name
    points: list[dict[str, Any]] = []
    for path in sorted(folder.glob("*.json")):
        points.extend(json.loads(path.read_text(encoding="utf-8"))["data_points"])
    return points


def _atomic_write(path: Path, payload: dict[str, Any]) -> None:
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)  # never leaves a half-written file behind
