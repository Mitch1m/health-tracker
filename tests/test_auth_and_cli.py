import json
from datetime import date, timedelta

import pytest
import requests
import responses
from conftest import make_exercise, make_sleep

from health_tracker import auth, cli
from health_tracker.client import HealthClient
from health_tracker.config import SCOPES

BASE = "https://health.googleapis.com/v4/users/me/dataTypes"


def test_credentials_from_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "id")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "secret")
    monkeypatch.setenv("GOOGLE_REFRESH_TOKEN", "refresh")

    creds = auth._from_env()

    assert creds.refresh_token == "refresh"
    assert creds.client_id == "id"
    assert list(creds.scopes) == SCOPES


def test_no_credentials_gives_clear_message(monkeypatch, tmp_path):
    for name in auth.ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(auth.AuthError, match="health-tracker login"):
        auth.load_credentials(tmp_path / "missing.json")


def test_sheets_grant_uses_its_own_refresh_token(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "id")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "secret")
    monkeypatch.setenv("GOOGLE_REFRESH_TOKEN", "health")
    monkeypatch.delenv("GOOGLE_SHEETS_REFRESH_TOKEN", raising=False)
    assert auth._from_env(auth.SHEETS) is None
    monkeypatch.setenv("GOOGLE_SHEETS_REFRESH_TOKEN", "sheets")
    creds = auth._from_env(auth.SHEETS)
    assert creds.refresh_token == "sheets"
    assert list(creds.scopes) == ["https://www.googleapis.com/auth/drive.file"]


def test_health_and_sheets_scopes_are_never_mixed():
    assert not set(auth.HEALTH.scopes) & set(auth.SHEETS.scopes)
    assert all("googlehealth" in s for s in auth.HEALTH.scopes)


def test_missing_scopes():
    assert auth.missing_scopes(SCOPES) == []
    assert auth.missing_scopes(SCOPES[:1]) == sorted(SCOPES[1:])
    assert auth.missing_scopes(None) == []


def test_login_without_client_secret_explains_what_to_do(tmp_path):
    with pytest.raises(auth.AuthError, match="setup-google-cloud"):
        auth.login(tmp_path / "client_secret.json", tmp_path / "token.json")


@responses.activate
def test_fetch_then_summary_end_to_end(monkeypatch, tmp_path, capsys):
    today = date.today()
    wake = today - timedelta(days=1)
    sleep_point = make_sleep("n1", f"{wake - timedelta(days=1)}T22:00:00Z", f"{wake}T06:00:00Z")
    run_point = make_exercise("e1", f"{wake}T17:00:00Z", f"{wake}T17:45:00Z")
    responses.get(f"{BASE}/sleep/dataPoints", json={"dataPoints": [sleep_point]})
    responses.get(f"{BASE}/exercise/dataPoints", json={"dataPoints": [run_point]})
    responses.get(f"{BASE}/daily-resting-heart-rate/dataPoints", json={"dataPoints": []})
    responses.get(f"{BASE}/daily-heart-rate-variability/dataPoints", json={"dataPoints": []})

    monkeypatch.setenv("HEALTH_TRACKER_HOME", str(tmp_path))
    monkeypatch.setattr(cli, "_client", lambda: HealthClient(requests.Session()))

    assert cli.main(["fetch", "--days", "7"]) == 0
    assert cli.main(["summary", "--days", "7"]) == 0
    assert cli.main(["days", "--days", "7"]) == 0

    out = capsys.readouterr().out
    assert "sleep: 1 record" in out and "exercise: 1 record" in out
    assert "Run" in out and "7h00" in out
    stored = json.loads((tmp_path / "data/raw/sleep" / f"{wake}.json").read_text())
    assert stored["data_points"][0]["name"].endswith("n1")


@responses.activate
def test_check_skips_devices_without_settings_scope(monkeypatch, capsys):
    responses.get("https://health.googleapis.com/v4/users/me/identity", json={"healthUserId": "42"})
    responses.get(
        "https://health.googleapis.com/v4/users/me/pairedDevices",
        status=403,
        json={
            "error": {
                "code": 403,
                "message": "Request had insufficient authentication scopes.",
                "details": [{"reason": "ACCESS_TOKEN_SCOPE_INSUFFICIENT"}],
            }
        },
    )
    monkeypatch.setattr(cli, "_client", lambda: HealthClient(requests.Session()))

    assert cli.main(["check"]) == 0
    out = capsys.readouterr().out
    assert "42" in out and "skipped" in out


def test_run_does_fetch_then_notion_then_sheet(monkeypatch):
    calls = []
    monkeypatch.setattr(cli, "cmd_fetch", lambda a: calls.append(("fetch", a.days, a.quiet)))
    monkeypatch.setattr(cli, "cmd_sync_notion", lambda a: calls.append(("notion", a.days, a.quiet)))
    monkeypatch.setattr(cli, "cmd_sync_sheet", lambda a: calls.append(("sheet", a.days)))

    assert cli.main(["run", "--quiet"]) == 0

    assert calls == [("fetch", 30, True), ("notion", 14, True), ("sheet", 14)]


def test_collect_secrets_reads_local_configuration(tmp_path, monkeypatch):
    monkeypatch.setenv("HEALTH_TRACKER_HOME", str(tmp_path))
    for name in ("GOOGLE_SHEET_ID", "SLEEP_SCORE_WEIGHTS", "NOTION_PROPERTIES"):
        monkeypatch.delenv(name, raising=False)
    secrets = tmp_path / ".secrets"
    secrets.mkdir()
    (secrets / "client_secret.json").write_text(
        json.dumps({"installed": {"client_id": "cid", "client_secret": "csec"}})
    )
    (secrets / "token.json").write_text(json.dumps({"refresh_token": "r-health"}))
    (secrets / "token_sheets.json").write_text(json.dumps({"refresh_token": "r-sheets"}))
    (secrets / "google_sheet.json").write_text(json.dumps({"spreadsheet_id": "sid"}))
    (secrets / "notion.json").write_text(
        json.dumps({"token": "nt", "data_source_id": "ds", "properties": {"habit_gym": "W"}})
    )

    values = cli.collect_secrets(cli.get_paths())

    assert values["GOOGLE_CLIENT_ID"] == "cid"
    assert values["GOOGLE_REFRESH_TOKEN"] == "r-health"
    assert values["GOOGLE_SHEETS_REFRESH_TOKEN"] == "r-sheets"
    assert values["GOOGLE_SHEET_ID"] == "sid"
    assert values["NOTION_TOKEN"] == "nt"
    assert json.loads(values["SLEEP_SCORE_WEIGHTS"])["duration"] == 50.0
    assert json.loads(values["NOTION_PROPERTIES"]) == {"habit_gym": "W"}


def test_secrets_upload_uses_gh_stdin_and_skips_missing(monkeypatch, capsys):
    import shutil
    import subprocess

    runs = []
    monkeypatch.setattr(shutil, "which", lambda _: "gh")
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: runs.append((cmd, kw["input"])))

    cli._upload_secrets({"A": "secret-a", "B": ""}, "me/repo")

    assert runs == [(["gh", "secret", "set", "A", "--repo", "me/repo"], "secret-a")]
    out = capsys.readouterr().out
    assert "secret-a" not in out
    assert "B: not set" in out
