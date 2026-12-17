"""Parsing helpers for the timestamp and duration formats used by the API."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta

_FRACTION = re.compile(r"\.\d+")


def parse_timestamp(value: str) -> datetime:
    """Parse an RFC 3339 timestamp ("2026-02-23T13:10:00.123456789Z") as aware UTC."""
    cleaned = _FRACTION.sub("", value).replace("Z", "+00:00")  # seconds precision is plenty
    return datetime.fromisoformat(cleaned).astimezone(UTC)


def parse_duration(value: str | None) -> timedelta:
    """Parse a protobuf Duration ("-18000s", "900.5s"). Missing -> zero."""
    if not value:
        return timedelta(0)
    if not value.endswith("s"):
        raise ValueError(f"unexpected duration format: {value!r}")
    return timedelta(seconds=float(value[:-1]))


def local_time(timestamp: str, utc_offset: str | None) -> datetime:
    """The wall-clock time the user saw, as a naive datetime."""
    return (parse_timestamp(timestamp) + parse_duration(utc_offset)).replace(tzinfo=None)


def civil_day(interval: dict, which: str) -> date:
    """Local calendar day of an interval's start or end (`which` = "start" | "end")."""
    return local_time(interval[f"{which}Time"], interval.get(f"{which}UtcOffset")).date()
