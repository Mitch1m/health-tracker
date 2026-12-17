"""Synthetic sample data shaped like the Google Health API responses (no real data)."""

from __future__ import annotations

import pytest


def make_sleep(point_id: str, start: str, end: str, asleep: int = 420) -> dict:
    return {
        "name": f"users/123/dataTypes/sleep/dataPoints/{point_id}",
        "dataSource": {"recordingMethod": "AUTOMATIC", "platform": "FITBIT"},
        "sleep": {
            "interval": {
                "startTime": start,
                "startUtcOffset": "3600s",
                "endTime": end,
                "endUtcOffset": "3600s",
            },
            "type": "STAGES",
            "metadata": {"mainSleep": True},
            "summary": {
                "minutesAsleep": str(asleep),
                "minutesAwake": "35",
                "stagesSummary": [
                    {"type": "DEEP", "minutes": "70", "count": "4"},
                    {"type": "REM", "minutes": "95", "count": "5"},
                    {"type": "LIGHT", "minutes": str(asleep - 165), "count": "20"},
                    {"type": "AWAKE", "minutes": "35", "count": "18"},
                ],
            },
        },
    }


def make_exercise(point_id: str, start: str, end: str) -> dict:
    return {
        "name": f"users/123/dataTypes/exercise/dataPoints/{point_id}",
        "dataSource": {"recordingMethod": "AUTOMATIC", "platform": "FITBIT"},
        "exercise": {
            "interval": {
                "startTime": start,
                "startUtcOffset": "3600s",
                "endTime": end,
                "endUtcOffset": "3600s",
            },
            "exerciseType": "RUNNING",
            "displayName": "Run",
            "activeDuration": "2400s",
            "metricsSummary": {
                "caloriesKcal": 410.5,
                "distanceMillimeters": 6200000,
                "averageHeartRateBeatsPerMinute": "152",
            },
        },
    }


@pytest.fixture
def night():
    # In bed 23:10 local (UTC+1), awake 06:55 local the next day.
    return make_sleep("n1", "2026-12-09T22:10:00Z", "2026-12-10T05:55:00.123456789Z")


@pytest.fixture
def run():
    # 18:30–19:15 local time.
    return make_exercise("e1", "2026-12-10T17:30:00Z", "2026-12-10T18:15:00Z")
