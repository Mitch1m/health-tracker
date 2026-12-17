from datetime import date
from urllib.parse import parse_qs, urlparse

import pytest
import requests
import responses

from health_tracker.client import ApiError, HealthClient, build_civil_filter
from health_tracker.config import DATA_TYPES

BASE = "https://health.googleapis.com/v4"
SLEEP_URL = f"{BASE}/users/me/dataTypes/sleep/dataPoints"


def make_client(**kwargs) -> HealthClient:
    return HealthClient(requests.Session(), sleep=lambda _: None, **kwargs)


def test_filter_for_sleep_uses_civil_end_time():
    f = build_civil_filter(DATA_TYPES["sleep"], date(2026, 12, 1), date(2026, 12, 8))
    assert f == (
        'sleep.interval.civil_end_time >= "2026-12-01" '
        'AND sleep.interval.civil_end_time < "2026-12-08"'
    )


def test_filter_for_exercise_uses_civil_start_time():
    f = build_civil_filter(DATA_TYPES["exercise"], date(2026, 12, 1), date(2026, 12, 2))
    assert f.startswith('exercise.interval.civil_start_time >= "2026-12-01"')


def test_filter_rejects_empty_range():
    with pytest.raises(ValueError):
        build_civil_filter(DATA_TYPES["sleep"], date(2026, 12, 2), date(2026, 12, 2))


@responses.activate
def test_list_follows_pagination(night):
    responses.get(SLEEP_URL, json={"dataPoints": [night], "nextPageToken": "abc"})
    responses.get(SLEEP_URL, json={"dataPoints": [night], "nextPageToken": ""})

    points = list(
        make_client().list_data_points(
            DATA_TYPES["sleep"], date(2026, 12, 1), date(2026, 12, 15), page_size=25
        )
    )

    assert len(points) == 2
    first, second = (parse_qs(urlparse(c.request.url).query) for c in responses.calls)
    assert first["pageSize"] == ["25"]
    assert "pageToken" not in first
    assert second["pageToken"] == ["abc"]
    # The filter survives URL encoding intact.
    assert first["filter"][0].startswith('sleep.interval.civil_end_time >= "2026-12-01"')


@responses.activate
def test_retries_on_rate_limit_then_succeeds():
    responses.get(SLEEP_URL, status=429, json={"error": {"code": 429}})
    responses.get(SLEEP_URL, status=503, json={"error": {"code": 503}})
    responses.get(SLEEP_URL, json={"dataPoints": []})

    points = list(
        make_client().list_data_points(DATA_TYPES["sleep"], date(2026, 12, 1), date(2026, 12, 2))
    )

    assert points == []
    assert len(responses.calls) == 3


@responses.activate
def test_gives_up_after_max_retries():
    responses.get(SLEEP_URL, status=429, json={"error": {"code": 429, "message": "slow down"}})

    with pytest.raises(ApiError) as exc:
        list(
            make_client(max_retries=2).list_data_points(
                DATA_TYPES["sleep"], date(2026, 12, 1), date(2026, 12, 2)
            )
        )

    assert exc.value.status == 429
    assert len(responses.calls) == 3


@responses.activate
def test_missing_scope_error_has_a_helpful_hint():
    responses.get(
        SLEEP_URL,
        status=403,
        json={
            "error": {
                "code": 403,
                "message": "Request had insufficient authentication scopes.",
                "status": "PERMISSION_DENIED",
                "details": [{"reason": "MISSING_OAUTH_SCOPE"}],
            }
        },
    )

    with pytest.raises(ApiError) as exc:
        list(
            make_client().list_data_points(
                DATA_TYPES["sleep"], date(2026, 12, 1), date(2026, 12, 2)
            )
        )

    assert exc.value.reason == "MISSING_OAUTH_SCOPE"
    assert "health-tracker login" in str(exc.value)


@responses.activate
def test_client_errors_are_not_retried():
    responses.get(SLEEP_URL, status=400, json={"error": {"code": 400, "message": "bad filter"}})

    with pytest.raises(ApiError):
        list(
            make_client().list_data_points(
                DATA_TYPES["sleep"], date(2026, 12, 1), date(2026, 12, 2)
            )
        )

    assert len(responses.calls) == 1
