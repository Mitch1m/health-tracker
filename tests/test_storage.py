import json
from datetime import date

from conftest import make_sleep

from health_tracker import storage
from health_tracker.config import DATA_TYPES

SLEEP = DATA_TYPES["sleep"]


def test_groups_records_by_local_wake_up_day(tmp_path, night):
    counts = storage.write_window(tmp_path, SLEEP, [night], date(2026, 12, 1), date(2026, 12, 15))

    assert counts == {date(2026, 12, 10): 1}
    stored = json.loads((tmp_path / "sleep" / "2026-12-10.json").read_text())
    assert stored["day"] == "2026-12-10"
    assert stored["data_points"] == [night]  # raw payload kept untouched


def test_rewriting_a_window_is_idempotent_and_removes_deleted_records(tmp_path, night):
    other = make_sleep("n2", "2026-12-10T22:00:00Z", "2026-12-11T06:00:00Z")
    window = (date(2026, 12, 1), date(2026, 12, 15))

    storage.write_window(tmp_path, SLEEP, [night, other], *window)
    storage.write_window(tmp_path, SLEEP, [night, other], *window)
    assert len(storage.read_all(tmp_path, SLEEP)) == 2

    # The night of the 11th was deleted in the app: the next download drops it.
    storage.write_window(tmp_path, SLEEP, [night], *window)
    assert storage.read_all(tmp_path, SLEEP) == [night]
    assert not (tmp_path / "sleep" / "2026-12-11.json").exists()


def test_files_outside_the_window_are_left_alone(tmp_path, night):
    older = make_sleep("old", "2026-11-01T22:00:00Z", "2026-11-02T06:00:00Z")
    storage.write_window(tmp_path, SLEEP, [older], date(2026, 11, 1), date(2026, 11, 3))

    storage.write_window(tmp_path, SLEEP, [night], date(2026, 12, 1), date(2026, 12, 15))

    assert len(storage.read_all(tmp_path, SLEEP)) == 2


def test_no_temporary_files_left_behind(tmp_path, night):
    storage.write_window(tmp_path, SLEEP, [night], date(2026, 12, 1), date(2026, 12, 15))
    assert not list(tmp_path.rglob("*.tmp"))
