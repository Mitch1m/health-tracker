"""Central configuration: API endpoints, OAuth scopes, data types and local paths."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

API_BASE_URL = "https://health.googleapis.com/v4"

_SCOPE_PREFIX = "https://www.googleapis.com/auth/googlehealth."

# Read-only scopes only. GPS (`.location.readonly`) is deliberately NOT requested.
SCOPES: list[str] = [
    _SCOPE_PREFIX + "sleep.readonly",
    _SCOPE_PREFIX + "activity_and_fitness.readonly",
    # Resting heart rate and HRV.
    _SCOPE_PREFIX + "health_metrics_and_measurements.readonly",
]

# Google Sheets: only the files this app creates, never the rest of the Drive.
# Google refuses to grant it together with Google Health scopes: separate login.
SHEETS_SCOPES: list[str] = ["https://www.googleapis.com/auth/drive.file"]


@dataclass(frozen=True)
class DataTypeSpec:
    """How to query one Google Health data type.

    `api_name` is the kebab-case id used in URLs, `filter_name` the snake_case id
    used inside filter expressions, `filter_field` the time field the API lets us
    filter on for that type, and `payload_key` the camelCase key holding the data
    inside each DataPoint.
    """

    api_name: str
    filter_name: str
    filter_field: str
    payload_key: str
    # What decides the "day" a record belongs to: the interval "start" or "end",
    # or the record's own "date" (daily summaries).
    day_from: str
    # Sessions (sleep, exercise) are capped at 25 per page by the API.
    page_size: int | None = None


DATA_TYPES: dict[str, DataTypeSpec] = {
    # A night belongs to the day you wake up; the API filters sleep by end time.
    "sleep": DataTypeSpec("sleep", "sleep", "interval.civil_end_time", "sleep", "end", 25),
    "exercise": DataTypeSpec(
        "exercise", "exercise", "interval.civil_start_time", "exercise", "start", 25
    ),
    "resting-heart-rate": DataTypeSpec(
        "daily-resting-heart-rate",
        "daily_resting_heart_rate",
        "date",
        "dailyRestingHeartRate",
        "date",
    ),
    "hrv": DataTypeSpec(
        "daily-heart-rate-variability",
        "daily_heart_rate_variability",
        "date",
        "dailyHeartRateVariability",
        "date",
    ),
}


@dataclass(frozen=True)
class Paths:
    root: Path

    @property
    def secrets_dir(self) -> Path:
        return self.root / ".secrets"

    @property
    def client_secret_file(self) -> Path:
        return self.secrets_dir / "client_secret.json"

    @property
    def token_file(self) -> Path:
        return self.secrets_dir / "token.json"

    @property
    def sheets_token_file(self) -> Path:
        return self.secrets_dir / "token_sheets.json"

    @property
    def raw_dir(self) -> Path:
        return self.root / "data" / "raw"

    @property
    def fitbit_scores_file(self) -> Path:
        """Sleep scores copied by hand from the Fitbit app (date,score), for calibration."""
        return self.root / "data" / "fitbit_scores.csv"

    @property
    def score_weights_file(self) -> Path:
        return self.root / "data" / "sleep_score_weights.json"


def get_paths() -> Paths:
    """Project paths. `HEALTH_TRACKER_HOME` overrides the base folder (default: cwd)."""
    return Paths(Path(os.environ.get("HEALTH_TRACKER_HOME", Path.cwd())))
