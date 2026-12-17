import json
from datetime import date

import requests
import responses

from health_tracker import cli, sheets
from health_tracker.daily import Day
from health_tracker.sheets import HEADERS, SheetsClient, merge, to_row

SID = "sheet-1"
VALUES = f"{sheets.API_URL}/{SID}/values/{sheets.TAB}"


def test_row_matches_headers_and_formats_values():
    day = Day(day=date(2026, 12, 14), minutes_asleep=598, habit_sleep_7h30=True, efficiency=0.97)
    row = to_row(day)
    assert len(row) == len(HEADERS)
    assert row[0] == "2026-12-14"
    assert row[HEADERS.index("Hours asleep")] == 9.97
    assert row[HEADERS.index("Slept 7h30+")] == "TRUE"
    assert row[HEADERS.index("Regular wake-up")] == ""  # unknown stays empty
    assert row[HEADERS.index("Gym day")] == "FALSE"


def test_merge_replaces_synced_days_keeps_the_rest_and_sorts():
    existing = [["2026-12-10", "old"], ["2026-12-12", "old"], []]
    new = [["2026-12-12", "new"], ["2026-12-11", "new"]]
    assert merge(existing, new) == [
        ["2026-12-10", "old"],
        ["2026-12-11", "new"],
        ["2026-12-12", "new"],
    ]


def test_sheet_id_from_env_or_file(tmp_path, monkeypatch):
    monkeypatch.delenv("GOOGLE_SHEET_ID", raising=False)
    assert sheets.load_sheet_id(tmp_path) is None
    sheets.save_sheet_id(tmp_path, "abc", "https://x")
    assert sheets.load_sheet_id(tmp_path) == "abc"
    monkeypatch.setenv("GOOGLE_SHEET_ID", "env")
    assert sheets.load_sheet_id(tmp_path) == "env"


@responses.activate
def test_create_formats_the_new_sheet():
    responses.post(
        sheets.API_URL,
        json={
            "spreadsheetId": SID,
            "spreadsheetUrl": "https://docs.google.com/x",
            "sheets": [{"properties": {"sheetId": 7}}],
        },
    )
    responses.post(f"{sheets.API_URL}/{SID}:batchUpdate", json={})

    assert SheetsClient(requests.Session()).create() == (SID, "https://docs.google.com/x")
    body = json.loads(responses.calls[1].request.body)
    assert all(r["repeatCell"]["range"]["sheetId"] == 7 for r in body["requests"])


@responses.activate
def test_sync_sheet_creates_then_updates(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HEALTH_TRACKER_HOME", str(tmp_path))
    monkeypatch.delenv("GOOGLE_SHEET_ID", raising=False)
    monkeypatch.setattr(cli, "_sheets_client", lambda: SheetsClient(requests.Session()))
    responses.post(
        sheets.API_URL,
        json={
            "spreadsheetId": SID,
            "spreadsheetUrl": "https://docs.google.com/x",
            "sheets": [{"properties": {"sheetId": 0}}],
        },
    )
    responses.post(f"{sheets.API_URL}/{SID}:batchUpdate", json={})
    responses.get(f"{VALUES}!A2:ZZ", json={"values": [["2020-01-01", "keep me"]]})
    responses.put(f"{VALUES}!A1", json={})

    assert cli.main(["sync-sheet", "--days", "3"]) == 0

    out = capsys.readouterr().out
    assert "Created the Google Sheet: https://docs.google.com/x" in out
    put = json.loads(responses.calls[-1].request.body)
    assert put["values"][0] == HEADERS
    assert put["values"][1] == ["2020-01-01", "keep me"]  # older rows are preserved
    assert len(put["values"]) == 1 + 1 + 3
    assert "valueInputOption=USER_ENTERED" in responses.calls[-1].request.url
    assert sheets.load_sheet_id(tmp_path / ".secrets") == SID


@responses.activate
def test_ensure_tab_renames_an_old_tab_once():
    meta = f"{sheets.API_URL}/{SID}"
    responses.get(meta, json={"sheets": [{"properties": {"sheetId": 5, "title": "Old name"}}]})
    responses.post(f"{sheets.API_URL}/{SID}:batchUpdate", json={})
    responses.get(meta, json={"sheets": [{"properties": {"sheetId": 5, "title": sheets.TAB}}]})
    client = SheetsClient(requests.Session())

    assert client.ensure_tab(SID) is True
    rename = json.loads(responses.calls[1].request.body)["requests"][0]["updateSheetProperties"]
    assert rename == {"properties": {"sheetId": 5, "title": sheets.TAB}, "fields": "title"}
    assert client.ensure_tab(SID) is False  # already right: no second rename
    assert len(responses.calls) == 3
