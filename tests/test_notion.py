import json
from datetime import date, timedelta

import pytest
import requests
import responses

from health_tracker import cli, notion
from health_tracker.daily import Day
from health_tracker.notion import NotionClient, Page, plan_changes

DS = "ds-123"
QUERY_URL = f"{notion.API_URL}/data_sources/{DS}/query"


def page_json(page_id, day, **boxes):
    props = {"Data": {"type": "date", "date": {"start": day}}}
    for name in notion.CHECKBOXES.values():
        props[name] = {"type": "checkbox", "checkbox": boxes.get(name, False)}
    return {"object": "page", "id": page_id, "properties": props}


def client():
    return NotionClient("secret", requests.Session(), sleep=lambda _: None)


def test_plan_only_changes_what_differs_and_skips_unknown_habits():
    d = date(2026, 12, 10)
    day = Day(
        day=d,
        habit_sleep_7h30=True,
        habit_bed_before_1=False,
        habit_regular_wake=None,  # unknown: must not be touched
        habit_cardio=True,
        habit_gym=False,
    )
    page = Page(
        "p1",
        {
            "Sonno ≥7h30": False,
            "A letto entro 01:00": False,
            "Sveglia regolare": True,
            "Attività fisica": True,
            "Palestra": False,
        },
    )
    changes, missing = plan_changes([day, Day(day=d + timedelta(days=1))], {d: page})
    assert len(changes) == 1
    assert changes[0].values == {"Sonno ≥7h30": True}
    assert missing == [d + timedelta(days=1)]


def test_plan_ignores_columns_missing_in_notion():
    d = date(2026, 12, 10)
    changes, _ = plan_changes([Day(day=d, habit_regular_wake=True)], {d: Page("p", {})})
    assert changes == []


@responses.activate
def test_pages_by_day_follows_cursor_and_sends_headers():
    responses.post(
        QUERY_URL,
        json={"results": [page_json("a", "2026-12-14")], "has_more": True, "next_cursor": "c1"},
    )
    responses.post(QUERY_URL, json={"results": [page_json("b", "2026-12-15")], "has_more": False})

    pages = client().pages_by_day(DS, date(2026, 12, 14), date(2026, 12, 15))

    assert {d: p.id for d, p in pages.items()} == {date(2026, 12, 14): "a", date(2026, 12, 15): "b"}
    first, second = responses.calls
    assert first.request.headers["Notion-Version"] == notion.NOTION_VERSION
    assert first.request.headers["Authorization"] == "Bearer secret"
    assert "filter_properties=Data" in first.request.url
    assert json.loads(second.request.body)["start_cursor"] == "c1"


@responses.activate
def test_update_sends_checkboxes_and_retries_rate_limits():
    url = f"{notion.API_URL}/pages/p1"
    responses.patch(url, status=429, headers={"Retry-After": "1"}, json={})
    responses.patch(url, json={"object": "page"})

    client().update_checkboxes("p1", {"Palestra": True})

    assert json.loads(responses.calls[-1].request.body) == {
        "properties": {"Palestra": {"checkbox": True}}
    }


@responses.activate
def test_not_shared_database_has_a_helpful_error():
    responses.post(QUERY_URL, status=404, json={"code": "object_not_found", "message": "nope"})
    with pytest.raises(notion.NotionError, match="Connessioni"):
        client().pages_by_day(DS, date(2026, 12, 1), date(2026, 12, 2))


def test_config_from_file_and_env(tmp_path, monkeypatch):
    monkeypatch.delenv("NOTION_TOKEN", raising=False)
    monkeypatch.delenv("NOTION_DATA_SOURCE_ID", raising=False)
    with pytest.raises(notion.NotionError):
        notion.load_config(tmp_path)
    (tmp_path / "notion.json").write_text('{"token": " t ", "data_source_id": "d"}')
    assert notion.load_config(tmp_path) == notion.NotionConfig("t", "d")
    monkeypatch.setenv("NOTION_TOKEN", "env")
    assert notion.load_config(tmp_path).token == "env"


@responses.activate
def test_sync_notion_command(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HEALTH_TRACKER_HOME", str(tmp_path))
    monkeypatch.setenv("NOTION_TOKEN", "t")
    monkeypatch.setenv("NOTION_DATA_SOURCE_ID", DS)
    today = date.today().isoformat()
    responses.post(QUERY_URL, json={"results": [page_json("p", today, Palestra=True)]})
    responses.patch(f"{notion.API_URL}/pages/p", json={})

    assert cli.main(["sync-notion", "--days", "1"]) == 0

    out = capsys.readouterr().out
    assert "Palestra ·" in out  # no workout data -> unticked
    assert "1 giornate aggiornate" in out
    assert json.loads(responses.calls[-1].request.body) == {
        "properties": {"Palestra": {"checkbox": False}}
    }


@responses.activate
def test_quiet_sync_prints_no_dates(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HEALTH_TRACKER_HOME", str(tmp_path))
    monkeypatch.setenv("NOTION_TOKEN", "t")
    monkeypatch.setenv("NOTION_DATA_SOURCE_ID", DS)
    responses.post(QUERY_URL, json={"results": [page_json("p", date.today().isoformat())]})

    cli.cmd_sync_notion(cli.argparse.Namespace(days=3, dry_run=False, quiet=True))

    out = capsys.readouterr().out
    assert str(date.today().year) not in out
    assert "assenti in Notion (saltate): 2" in out
