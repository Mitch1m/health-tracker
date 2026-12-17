"""Write the daily rows to a Google Sheet ("Days" tab), one row per day.

The spreadsheet is created by the app itself on the first run, so the OAuth scope
`drive.file` is enough: the app can only see files it created, not the rest of Drive.

Updating is idempotent: rows already in the sheet are kept, rows for the synced days
are replaced, and the table is rewritten sorted by date.

Configuration: GOOGLE_SHEET_ID, or `.secrets/google_sheet.json` (written on creation).
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import requests

from .client import RETRYABLE_STATUS, _backoff_delay, _to_api_error
from .daily import Day

API_URL = "https://sheets.googleapis.com/v4/spreadsheets"
TAB = "Days"
TITLE = "Health tracker – sleep and workouts"


def _hours(minutes: int | None) -> float | None:
    return None if minutes is None else round(minutes / 60, 2)


# (header, value) — the order is the column order in the sheet.
COLUMNS: list[tuple[str, Callable[[Day], Any]]] = [
    ("Day", lambda d: d.day.isoformat()),
    ("Bedtime", lambda d: d.bedtime),
    ("Wake-up", lambda d: d.wake_time),
    ("Hours asleep", lambda d: _hours(d.minutes_asleep)),
    ("Hours in sleep period", lambda d: _hours(d.minutes_in_bed)),
    ("Efficiency", lambda d: d.efficiency),
    ("Sleep score", lambda d: d.sleep_score),
    ("Deep (min)", lambda d: d.minutes_deep),
    ("REM (min)", lambda d: d.minutes_rem),
    ("Light (min)", lambda d: d.minutes_light),
    ("Awake (min)", lambda d: d.minutes_awake),
    ("Awakenings >5 min", lambda d: d.awakenings),
    ("Minutes in awakenings >5 min", lambda d: d.awake_5min_minutes),
    ("Restless (min)", lambda d: d.restless_minutes),
    ("Naps (min)", lambda d: d.nap_minutes),
    ("Resting HR", lambda d: d.resting_heart_rate),
    ("HRV (ms)", lambda d: d.hrv_ms),
    ("Cardio (min)", lambda d: d.cardio_minutes),
    ("Cardio zone (min)", lambda d: d.cardio_zone_minutes),
    ("Gym (min)", lambda d: d.gym_minutes),
    ("Gym zone (min)", lambda d: d.gym_zone_minutes),
    ("Walking (min)", lambda d: d.walk_minutes),
    ("Walking (km)", lambda d: d.walk_km),
    ("Activities", lambda d: d.activities),
    ("Slept 7h30+", lambda d: d.habit_sleep_7h30),
    ("In bed by 01:00", lambda d: d.habit_bed_before_1),
    ("Regular wake-up", lambda d: d.habit_regular_wake),
    ("Regular bedtime", lambda d: d.habit_regular_bedtime),
    ("Cardio day", lambda d: d.habit_cardio),
    ("Gym day", lambda d: d.habit_gym),
]
HEADERS = [h for h, _ in COLUMNS]


def to_row(day: Day) -> list[Any]:
    row = []
    for _, get in COLUMNS:
        value = get(day)
        if value is None:
            row.append("")
        elif isinstance(value, bool):
            row.append("TRUE" if value else "FALSE")
        else:
            row.append(value)
    return row


def merge(existing: list[list[Any]], new_rows: list[list[Any]]) -> list[list[Any]]:
    """Existing data rows (no header) + new rows; new rows win, result sorted by date."""
    by_day = {str(r[0]): r for r in existing if r and r[0]}
    by_day.update({str(r[0]): r for r in new_rows})
    return [by_day[k] for k in sorted(by_day)]


def load_sheet_id(secrets_dir: Path) -> str | None:
    if os.environ.get("GOOGLE_SHEET_ID"):
        return os.environ["GOOGLE_SHEET_ID"].strip()
    file = secrets_dir / "google_sheet.json"
    if file.exists():
        return json.loads(file.read_text(encoding="utf-8")).get("spreadsheet_id") or None
    return None


def save_sheet_id(secrets_dir: Path, spreadsheet_id: str, url: str) -> None:
    secrets_dir.mkdir(parents=True, exist_ok=True)
    payload = {"spreadsheet_id": spreadsheet_id, "url": url}
    (secrets_dir / "google_sheet.json").write_text(json.dumps(payload, indent=2) + "\n")


class SheetsClient:
    def __init__(
        self,
        session: requests.Session,
        max_retries: int = 5,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self._session = session
        self._max_retries = max_retries
        self._sleep = sleep

    def create(self) -> tuple[str, str]:
        """Create the spreadsheet; returns (id, url)."""
        body = {
            "properties": {"title": TITLE},
            "sheets": [{"properties": {"title": TAB, "gridProperties": {"frozenRowCount": 1}}}],
        }
        data = self._request("POST", API_URL, json=body)
        sheet_id = data["sheets"][0]["properties"]["sheetId"]
        self._request(
            "POST",
            f"{API_URL}/{data['spreadsheetId']}:batchUpdate",
            json={"requests": _formatting(sheet_id)},
        )
        return data["spreadsheetId"], data["spreadsheetUrl"]

    def ensure_tab(self, spreadsheet_id: str) -> bool:
        """Make sure the data tab is called `TAB`; if it is missing, rename the first tab.

        Keeps sheets created by older versions (with another tab name) working.
        Returns True if a tab was renamed.
        """
        data = self._request(
            "GET",
            f"{API_URL}/{spreadsheet_id}",
            params={"fields": "sheets.properties(sheetId,title)"},
        )
        tabs = [s["properties"] for s in data.get("sheets", [])]
        if not tabs or any(t.get("title") == TAB for t in tabs):
            return False
        self._request(
            "POST",
            f"{API_URL}/{spreadsheet_id}:batchUpdate",
            json={
                "requests": [
                    {
                        "updateSheetProperties": {
                            "properties": {"sheetId": tabs[0].get("sheetId", 0), "title": TAB},
                            "fields": "title",
                        }
                    }
                ]
            },
        )
        return True

    def read_rows(self, spreadsheet_id: str) -> list[list[Any]]:
        data = self._request(
            "GET",
            f"{API_URL}/{spreadsheet_id}/values/{TAB}!A2:ZZ",
            # Raw numbers (no locale formatting), dates as their displayed yyyy-mm-dd text.
            params={
                "valueRenderOption": "UNFORMATTED_VALUE",
                "dateTimeRenderOption": "FORMATTED_STRING",
            },
        )
        return data.get("values", [])

    def write_table(self, spreadsheet_id: str, rows: list[list[Any]]) -> None:
        self._request(
            "PUT",
            f"{API_URL}/{spreadsheet_id}/values/{TAB}!A1",
            params={"valueInputOption": "USER_ENTERED"},
            json={"majorDimension": "ROWS", "values": [HEADERS, *rows]},
        )

    def _request(self, method: str, url: str, **kwargs: Any) -> dict[str, Any]:
        for attempt in range(self._max_retries + 1):
            resp = self._session.request(method, url, timeout=30, **kwargs)
            if resp.status_code in RETRYABLE_STATUS and attempt < self._max_retries:
                self._sleep(_backoff_delay(attempt, resp.headers.get("Retry-After")))
                continue
            if not resp.ok:
                raise _to_api_error(resp)
            return resp.json()
        raise AssertionError("unreachable")  # pragma: no cover


def _formatting(sheet_id: int) -> list[dict[str, Any]]:
    """Bold header, percent for efficiency, 2 decimals for hours."""

    def column_format(index: int, pattern: dict[str, str]) -> dict[str, Any]:
        return {
            "repeatCell": {
                "range": {
                    "sheetId": sheet_id,
                    "startRowIndex": 1,
                    "startColumnIndex": index,
                    "endColumnIndex": index + 1,
                },
                "cell": {"userEnteredFormat": {"numberFormat": pattern}},
                "fields": "userEnteredFormat.numberFormat",
            }
        }

    return [
        {
            "repeatCell": {
                "range": {"sheetId": sheet_id, "startRowIndex": 0, "endRowIndex": 1},
                "cell": {"userEnteredFormat": {"textFormat": {"bold": True}}},
                "fields": "userEnteredFormat.textFormat.bold",
            }
        },
        column_format(HEADERS.index("Day"), {"type": "DATE", "pattern": "yyyy-mm-dd"}),
        column_format(HEADERS.index("Efficiency"), {"type": "PERCENT", "pattern": "0%"}),
        column_format(HEADERS.index("Hours asleep"), {"type": "NUMBER", "pattern": "0.00"}),
    ]
