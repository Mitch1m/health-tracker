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
    props = {"Date": {"type": "date", "date": {"start": day}}}
    for habit in notion.HABITS:
        name = notion.DEFAULT_PROPERTIES[habit]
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
            "Slept 7h30+": False,
            "In bed by 01:00": False,
            "Regular wake-up": True,
            "Cardio": True,
            "Gym": False,
        },
    )
    changes, missing = plan_changes([day, Day(day=d + timedelta(days=1))], {d: page})
    assert len(changes) == 1
    assert changes[0].values == {"Slept 7h30+": True}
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
    assert "filter_properties=Date" in first.request.url
    assert json.loads(second.request.body)["start_cursor"] == "c1"


@responses.activate
def test_update_sends_checkboxes_and_retries_rate_limits():
    url = f"{notion.API_URL}/pages/p1"
    responses.patch(url, status=429, headers={"Retry-After": "1"}, json={})
    responses.patch(url, json={"object": "page"})

    client().update_checkboxes("p1", {"Gym": True})

    assert json.loads(responses.calls[-1].request.body) == {
        "properties": {"Gym": {"checkbox": True}}
    }


@responses.activate
def test_not_shared_database_has_a_helpful_error():
    responses.post(QUERY_URL, status=404, json={"code": "object_not_found", "message": "nope"})
    with pytest.raises(notion.NotionError, match="Connections"):
        client().pages_by_day(DS, date(2026, 12, 1), date(2026, 12, 2))


def test_config_from_file_and_env(tmp_path, monkeypatch):
    monkeypatch.delenv("NOTION_TOKEN", raising=False)
    monkeypatch.delenv("NOTION_DATA_SOURCE_ID", raising=False)
    monkeypatch.delenv("NOTION_PROPERTIES", raising=False)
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
    responses.post(QUERY_URL, json={"results": [page_json("p", today, Gym=True)]})
    responses.patch(f"{notion.API_URL}/pages/p", json={})

    assert cli.main(["sync-notion", "--days", "1"]) == 0

    out = capsys.readouterr().out
    assert "Gym ·" in out  # no workout data -> unticked
    assert "1 days updated" in out
    assert json.loads(responses.calls[-1].request.body) == {
        "properties": {"Gym": {"checkbox": False}}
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
    assert "no Notion page (skipped): 2" in out


def test_custom_property_names_from_file_and_env(tmp_path, monkeypatch):
    monkeypatch.setenv("NOTION_TOKEN", "t")
    monkeypatch.setenv("NOTION_DATA_SOURCE_ID", "d")
    monkeypatch.delenv("NOTION_PROPERTIES", raising=False)
    (tmp_path / "notion.json").write_text(json.dumps({"properties": {"habit_gym": "Weights"}}))
    props = notion.load_config(tmp_path).properties
    assert props["habit_gym"] == "Weights"
    assert props["date"] == "Date"  # not listed: default kept
    monkeypatch.setenv("NOTION_PROPERTIES", json.dumps({"date": "Day"}))
    assert notion.load_config(tmp_path).properties["date"] == "Day"


def test_unknown_property_key_is_rejected():
    with pytest.raises(notion.NotionError, match="habit_typo"):
        notion.property_names({"habit_typo": "X"})


@responses.activate
def test_client_and_plan_use_custom_names():
    props = notion.property_names({"date": "Day", "habit_gym": "Weights"})
    page = {
        "id": "p",
        "properties": {
            "Day": {"date": {"start": "2026-12-14"}},
            "Weights": {"checkbox": False},
        },
    }
    responses.post(QUERY_URL, json={"results": [page], "has_more": False})
    c = NotionClient("secret", requests.Session(), properties=props, sleep=lambda _: None)

    pages = c.pages_by_day(DS, date(2026, 12, 14), date(2026, 12, 14))
    changes, _ = plan_changes([Day(day=date(2026, 12, 14), habit_gym=True)], pages, props)

    assert "filter_properties=Day" in responses.calls[0].request.url
    assert changes[0].values == {"Weights": True}
