"""Minimal Google Health API client: pagination, filters and polite retries."""

from __future__ import annotations

import random
import time
from collections.abc import Callable, Iterator
from datetime import date
from typing import Any

import requests

from .config import API_BASE_URL, DataTypeSpec

# Status codes the docs tell us to retry with exponential backoff + jitter.
RETRYABLE_STATUS = {429, 503, 504}

# Friendly explanations for the most likely errors (reason -> message).
_MISSING_PERMISSION = (
    "A permission is missing: run `health-tracker login` again and tick every box."
)
_HINTS = {
    "MISSING_OAUTH_SCOPE": _MISSING_PERMISSION,
    "SCOPE_INSUFFICIENT": _MISSING_PERMISSION,
    "ACCOUNT_NOT_LINKED": (
        "Your Google account is not linked to Google Health yet: "
        "open the Google Health app on your phone and sign in with the same account."
    ),
}


class ApiError(RuntimeError):
    def __init__(self, status: int, reason: str | None, message: str):
        self.status = status
        self.reason = reason
        hint = next((msg for key, msg in _HINTS.items() if key in (reason or "")), None)
        super().__init__(
            f"HTTP {status} {reason or ''}: {message}" + (f"\n→ {hint}" if hint else "")
        )


def build_civil_filter(spec: DataTypeSpec, start: date, end: date) -> str:
    """Filter for records whose civil (local-clock) time falls in [start, end)."""
    if end <= start:
        raise ValueError("end must be after start")
    field = f"{spec.filter_name}.{spec.filter_field}"
    return f'{field} >= "{start.isoformat()}" AND {field} < "{end.isoformat()}"'


class HealthClient:
    def __init__(
        self,
        session: requests.Session,
        base_url: str = API_BASE_URL,
        max_retries: int = 5,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self._session = session
        self._base_url = base_url.rstrip("/")
        self._max_retries = max_retries
        self._sleep = sleep

    # --- public API -----------------------------------------------------------------

    def get_identity(self) -> dict[str, Any]:
        """Health / legacy Fitbit user ids; fails with ACCOUNT_NOT_LINKED if not set up."""
        return self._get("users/me/identity")

    def list_paired_devices(self) -> dict[str, Any]:
        """Paired trackers, including model and last sync time."""
        return self._get("users/me/pairedDevices")

    def list_data_points(
        self, spec: DataTypeSpec, start: date, end: date, page_size: int | None = None
    ) -> Iterator[dict[str, Any]]:
        """Yield every data point of `spec` between two civil dates, following pages."""
        params: dict[str, Any] = {"filter": build_civil_filter(spec, start, end)}
        if page_size:
            params["pageSize"] = page_size
        path = f"users/me/dataTypes/{spec.api_name}/dataPoints"
        while True:
            body = self._get(path, params)
            yield from body.get("dataPoints", [])
            token = body.get("nextPageToken")
            if not token:
                return
            params["pageToken"] = token

    # --- internals ------------------------------------------------------------------

    def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        url = f"{self._base_url}/{path}"
        for attempt in range(self._max_retries + 1):
            resp = self._session.get(
                url, params=params, headers={"Accept": "application/json"}, timeout=30
            )
            if resp.status_code in RETRYABLE_STATUS and attempt < self._max_retries:
                self._sleep(_backoff_delay(attempt, resp.headers.get("Retry-After")))
                continue
            if not resp.ok:
                raise _to_api_error(resp)
            return resp.json()
        raise AssertionError("unreachable")  # pragma: no cover


def _backoff_delay(attempt: int, retry_after: str | None) -> float:
    if retry_after and retry_after.isdigit():
        return float(retry_after)
    return min(60.0, 2**attempt) + random.uniform(0, 1)


def _to_api_error(resp: requests.Response) -> ApiError:
    try:
        err = resp.json().get("error", {})
    except ValueError:
        return ApiError(resp.status_code, None, resp.text[:300])
    reason = None
    for detail in err.get("details", []):
        reason = detail.get("reason") or reason
        detailed = (detail.get("metadata") or {}).get("detailedReasons")
        if detailed:
            reason = f"{reason} ({detailed})" if reason else detailed
    return ApiError(resp.status_code, reason or err.get("status"), err.get("message", ""))
