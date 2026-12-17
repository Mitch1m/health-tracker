"""Tick the habit checkboxes of a Notion database (one page per day) from the daily rows.

Only checkboxes whose value differs are updated, and habits without data for a day
(e.g. a night the Fitbit did not record) are left untouched.

Configuration (environment variables win over the file):
- NOTION_TOKEN, NOTION_DATA_SOURCE_ID, NOTION_PROPERTIES (JSON, optional)
- or `.secrets/notion.json`:
  {"token": "...", "data_source_id": "...", "properties": {"habit_gym": "My gym box", ...}}

`properties` maps each habit (and "date") to the property names used in your database;
anything not listed keeps the default name from `DEFAULT_PROPERTIES`.
"""

from __future__ import annotations

import json
import os
import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import requests

from .daily import Day

API_URL = "https://api.notion.com/v1"
NOTION_VERSION = "2026-12-01"

# Day fields ticked in Notion, and the date property that identifies each day's page.
HABITS = (
    "habit_sleep_7h30",
    "habit_bed_before_1",
    "habit_regular_wake",
    "habit_cardio",
    "habit_gym",
)
DEFAULT_PROPERTIES: dict[str, str] = {
    "date": "Date",
    "habit_sleep_7h30": "Slept 7h30+",
    "habit_bed_before_1": "In bed by 01:00",
    "habit_regular_wake": "Regular wake-up",
    "habit_cardio": "Cardio",
    "habit_gym": "Gym",
}


class NotionError(RuntimeError):
    pass


@dataclass(frozen=True)
class NotionConfig:
    token: str
    data_source_id: str
    properties: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_PROPERTIES))


def load_config(secrets_dir: Path) -> NotionConfig:
    file = secrets_dir / "notion.json"
    stored = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
    token = os.environ.get("NOTION_TOKEN") or stored.get("token", "")
    ds = os.environ.get("NOTION_DATA_SOURCE_ID") or stored.get("data_source_id", "")
    if not token or not ds:
        raise NotionError(
            f"Notion is not configured: fill in {file} (token and data_source_id) "
            "or set NOTION_TOKEN and NOTION_DATA_SOURCE_ID."
        )
    env_props = os.environ.get("NOTION_PROPERTIES")
    custom = json.loads(env_props) if env_props else stored.get("properties", {})
    return NotionConfig(token.strip(), ds.strip(), property_names(custom))


def property_names(custom: dict[str, str]) -> dict[str, str]:
    """Default property names overridden by `custom`; unknown keys are an error."""
    unknown = sorted(set(custom) - set(DEFAULT_PROPERTIES))
    if unknown:
        raise NotionError(
            f"Unknown Notion properties {unknown}; valid keys: {sorted(DEFAULT_PROPERTIES)}."
        )
    return {**DEFAULT_PROPERTIES, **custom}


@dataclass(frozen=True)
class Page:
    id: str
    checkboxes: dict[str, bool]


@dataclass(frozen=True)
class Change:
    day: date
    page_id: str
    values: dict[str, bool]  # property name -> new value


class NotionClient:
    def __init__(
        self,
        token: str,
        session: requests.Session | None = None,
        properties: dict[str, str] = DEFAULT_PROPERTIES,
        max_retries: int = 5,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self._session = session or requests.Session()
        self._headers = {
            "Authorization": f"Bearer {token}",
            "Notion-Version": NOTION_VERSION,
            "Content-Type": "application/json",
        }
        self._max_retries = max_retries
        self._sleep = sleep
        self._date = properties["date"]
        self._boxes = [properties[h] for h in HABITS]

    def pages_by_day(self, data_source_id: str, start: date, end: date) -> dict[date, Page]:
        """Pages of the data source whose date is in [start, end]."""
        body: dict[str, Any] = {
            "filter": {
                "and": [
                    {"property": self._date, "date": {"on_or_after": start.isoformat()}},
                    {"property": self._date, "date": {"on_or_before": end.isoformat()}},
                ]
            },
            "page_size": 100,
        }
        params = [("filter_properties", p) for p in (self._date, *self._boxes)]
        pages: dict[date, Page] = {}
        while True:
            data = self._request(
                "POST", f"/data_sources/{data_source_id}/query", json=body, params=params
            )
            for result in data.get("results", []):
                props = result.get("properties", {})
                when = (props.get(self._date, {}).get("date") or {}).get("start")
                if not when:
                    continue
                boxes = {
                    name: bool(props[name].get("checkbox")) for name in self._boxes if name in props
                }
                pages[date.fromisoformat(when[:10])] = Page(result["id"], boxes)
            if not data.get("has_more"):
                return pages
            body["start_cursor"] = data["next_cursor"]

    def update_checkboxes(self, page_id: str, values: dict[str, bool]) -> None:
        props = {name: {"checkbox": value} for name, value in values.items()}
        self._request("PATCH", f"/pages/{page_id}", json={"properties": props})

    def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        for attempt in range(self._max_retries + 1):
            resp = self._session.request(
                method, API_URL + path, headers=self._headers, timeout=30, **kwargs
            )
            if resp.status_code in (429, 500, 502, 503, 504, 529) and attempt < self._max_retries:
                retry_after = resp.headers.get("Retry-After", "")
                delay = float(retry_after) if retry_after.isdigit() else 2**attempt
                self._sleep(delay + random.uniform(0, 0.5))
                continue
            if not resp.ok:
                raise NotionError(_explain(resp))
            return resp.json()
        raise AssertionError("unreachable")  # pragma: no cover


def plan_changes(
    days: list[Day],
    pages: dict[date, Page],
    properties: dict[str, str] = DEFAULT_PROPERTIES,
) -> tuple[list[Change], list[date]]:
    """What to update, plus the days that have no page in Notion."""
    changes, missing = [], []
    for day in days:
        page = pages.get(day.day)
        if page is None:
            missing.append(day.day)
            continue
        values = {}
        for habit in HABITS:
            prop = properties[habit]
            wanted = getattr(day, habit)
            if wanted is None or prop not in page.checkboxes:
                continue  # no data for this habit, or column missing: leave it alone
            if page.checkboxes[prop] != wanted:
                values[prop] = wanted
        if values:
            changes.append(Change(day.day, page.id, values))
    return changes, missing


def _explain(resp: requests.Response) -> str:
    try:
        body = resp.json()
    except ValueError:
        return f"Notion HTTP {resp.status_code}: {resp.text[:200]}"
    msg = f"Notion HTTP {resp.status_code} {body.get('code', '')}: {body.get('message', '')}"
    if resp.status_code == 401:
        msg += "\n→ The Notion token is not valid: check .secrets/notion.json."
    elif resp.status_code == 404:
        msg += (
            "\n→ Notion cannot find the database: share the habit tracker page with the "
            "integration (··· menu → Connections)."
        )
    return msg
