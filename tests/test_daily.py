from datetime import date, datetime, timedelta

import pytest
from conftest import make_exercise, make_sleep

from health_tracker import storage
from health_tracker.config import DATA_TYPES
from health_tracker.daily import Rules, build_days

DAY = date(2026, 12, 10)


def utc(local: str) -> str:
    """Local (UTC+1) 'YYYY-MM-DD HH:MM' -> API UTC timestamp."""
    t = datetime.fromisoformat(local) - timedelta(hours=1)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def save(tmp_path, name, points, start=date(2026, 11, 1), end=date(2026, 12, 31)):
    storage.write_window(tmp_path, DATA_TYPES[name], points, start, end)


def exercise(point_id, kind, start_local, minutes, zone=0, km=0.0, name=None):
    start = datetime.fromisoformat(start_local)
    p = make_exercise(point_id, utc(start_local), utc(str(start + timedelta(minutes=minutes))))
    ex = p["exercise"]
    ex["exerciseType"] = kind
    ex["displayName"] = name or kind.title()
    ex["activeDuration"] = f"{minutes * 60}s"
    ex["metricsSummary"] = {"activeZoneMinutes": str(zone), "distanceMillimeters": km * 1e6}
    return p


def one_day(tmp_path, d=DAY):
    return build_days(tmp_path, d, d + timedelta(days=1))[0]


# --- sleep --------------------------------------------------------------------------


def test_sleep_metrics_and_habits(tmp_path, night):
    save(tmp_path, "sleep", [night])  # 23:10 -> 06:55, 7h00 asleep

    r = one_day(tmp_path)

    assert (r.bedtime, r.wake_time) == ("23:10", "06:55")
    assert (r.minutes_asleep, r.minutes_in_bed) == (420, 465)
    assert r.efficiency == pytest.approx(0.903, abs=0.001)
    assert r.habit_sleep_7h30 is False
    assert r.habit_bed_before_1 is True
    assert r.sleep_score == 93  # default weights, no interruptions in this fixture
    assert r.habit_regular_wake is None  # not enough history


@pytest.mark.parametrize(("bed", "expected"), [("00:59", True), ("01:00", True), ("01:30", False)])
def test_bed_before_one(tmp_path, bed, expected):
    save(tmp_path, "sleep", [make_sleep("n", utc(f"2026-12-10 {bed}"), utc("2026-12-10 09:00"))])
    assert one_day(tmp_path).habit_bed_before_1 is expected


def test_regular_wake_compares_with_median_of_previous_nights(tmp_path):
    history = [
        make_sleep(f"h{i}", utc(f"2026-12-0{i} 00:00"), utc(f"2026-12-0{i} 08:00"))
        for i in range(3, 10)
    ]
    on_time = make_sleep("ok", utc("2026-12-10 00:10"), utc("2026-12-10 08:25"))
    late = make_sleep("late", utc("2026-12-11 01:30"), utc("2026-12-11 09:10"))
    save(tmp_path, "sleep", [*history, on_time, late])

    today, tomorrow = build_days(tmp_path, DAY, DAY + timedelta(days=2))

    assert today.habit_regular_wake is True
    assert today.habit_regular_bedtime is True
    assert tomorrow.habit_regular_wake is False
    assert tomorrow.habit_regular_bedtime is False


def test_main_sleep_is_used_and_naps_are_counted_apart(tmp_path, night):
    nap = make_sleep("nap", utc("2026-12-10 15:00"), utc("2026-12-10 15:40"), asleep=35)
    nap["sleep"]["metadata"]["mainSleep"] = False
    save(tmp_path, "sleep", [night, nap])

    r = one_day(tmp_path)

    assert r.wake_time == "06:55"
    assert r.nap_minutes == 35


def test_day_without_sleep_has_unknown_habits(tmp_path):
    r = one_day(tmp_path)
    assert r.minutes_asleep is None
    assert r.habit_sleep_7h30 is None and r.habit_bed_before_1 is None


# --- heart --------------------------------------------------------------------------


def test_resting_heart_rate_and_hrv_by_date(tmp_path):
    d = {"year": 2026, "month": 12, "day": 10}
    save(
        tmp_path,
        "resting-heart-rate",
        [{"dailyRestingHeartRate": {"date": d, "beatsPerMinute": "54"}}],
    )
    save(
        tmp_path,
        "hrv",
        [
            {
                "dailyHeartRateVariability": {
                    "date": d,
                    "averageHeartRateVariabilityMilliseconds": 41.27,
                }
            }
        ],
    )

    r = one_day(tmp_path)

    assert r.resting_heart_rate == 54
    assert r.hrv_ms == 41.3


# --- workouts -----------------------------------------------------------------------


def test_split_rugby_sessions_add_up(tmp_path):
    save(
        tmp_path,
        "exercise",
        [
            exercise("r1", "RUGBY", "2026-12-10 10:00", 24, zone=8, name="Rugby"),
            exercise("r2", "RUGBY", "2026-12-10 13:00", 26, zone=9, name="Rugby"),
        ],
    )
    r = one_day(tmp_path)
    assert (r.cardio_minutes, r.cardio_zone_minutes) == (50, 17)
    assert r.habit_cardio is True
    assert r.activities == "Rugby 50′"


@pytest.mark.parametrize(
    ("minutes", "zone", "expected"),
    [(16, 7, False), (29, 25, True), (58, 3, True)],
)
def test_gym_counts_with_minutes_or_zone_minutes(tmp_path, minutes, zone, expected):
    save(
        tmp_path,
        "exercise",
        [exercise("g", "STRENGTH_TRAINING", "2026-12-10 18:00", minutes, zone)],
    )
    r = one_day(tmp_path)
    assert r.habit_gym is expected
    assert r.habit_cardio is False


def test_walks_are_tracked_but_never_count_as_workouts(tmp_path):
    save(
        tmp_path,
        "exercise",
        [
            exercise("w1", "WALKING", "2026-12-10 09:00", 76, zone=40, km=3.45),
            exercise("w2", "WALKING", "2026-12-10 18:00", 16, km=1.09),
            exercise("t", "RACKET_SPORTS", "2026-12-10 17:00", 105, zone=35, name="Racchetta"),
        ],
    )
    r = one_day(tmp_path)
    assert (r.walk_minutes, r.walk_km) == (92, 4.54)
    assert r.habit_cardio is False and r.habit_gym is False
    assert r.activities == "Racchetta 105′"


def test_rules_are_configurable(tmp_path):
    save(tmp_path, "exercise", [exercise("t", "RACKET_SPORTS", "2026-12-10 17:00", 105)])
    rules = Rules(cardio_types=frozenset({"RACKET_SPORTS"}))
    r = build_days(tmp_path, DAY, DAY + timedelta(days=1), rules)[0]
    assert r.habit_cardio is True
