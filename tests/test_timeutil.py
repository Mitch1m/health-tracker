from datetime import UTC, date, datetime, timedelta

import pytest

from health_tracker.timeutil import civil_day, local_time, parse_duration, parse_timestamp


def test_parse_timestamp_handles_nanoseconds_and_z():
    assert parse_timestamp("2026-02-23T13:10:00.123456789Z") == datetime(
        2026, 2, 23, 13, 10, tzinfo=UTC
    )


def test_parse_timestamp_with_offset_is_normalised_to_utc():
    assert parse_timestamp("2026-02-23T14:10:00+01:00") == datetime(2026, 2, 23, 13, 10, tzinfo=UTC)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("-18000s", timedelta(hours=-5)),
        ("3600s", timedelta(hours=1)),
        ("900.5s", timedelta(seconds=900.5)),
        (None, timedelta(0)),
    ],
)
def test_parse_duration(raw, expected):
    assert parse_duration(raw) == expected


def test_parse_duration_rejects_unknown_format():
    with pytest.raises(ValueError):
        parse_duration("15m")


def test_local_time_applies_offset():
    assert local_time("2026-12-09T23:30:00Z", "3600s") == datetime(2026, 12, 10, 0, 30)


def test_civil_day_uses_local_clock_across_midnight():
    interval = {"startTime": "2026-12-09T23:30:00Z", "startUtcOffset": "3600s"}
    assert civil_day(interval, "start") == date(2026, 12, 10)
