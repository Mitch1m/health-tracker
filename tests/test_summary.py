from datetime import date

from health_tracker.summary import format_nights, format_workouts, to_night, to_workout


def test_night_uses_local_times_and_stage_minutes(night):
    n = to_night(night)
    assert n.day == date(2026, 12, 10)
    assert (n.bedtime, n.wake_time) == ("23:10", "06:55")
    assert n.minutes_asleep == 420
    assert (n.minutes_deep, n.minutes_rem, n.minutes_light) == (70, 95, 255)
    assert n.is_main_sleep


def test_night_without_summary_falls_back_to_interval(night):
    del night["sleep"]["summary"]
    n = to_night(night)
    assert n.minutes_asleep == 465  # 23:10 -> 06:55
    assert n.minutes_deep is None


def test_workout_metrics(run):
    w = to_workout(run)
    assert w.day == date(2026, 12, 10)
    assert w.start_time == "18:30"
    assert w.name == "Run"
    assert w.active_minutes == 40  # activeDuration, not wall-clock 45
    assert w.avg_heart_rate == 152
    assert w.distance_km == 6.2


def test_workout_without_active_duration_uses_interval(run):
    del run["exercise"]["activeDuration"]
    assert to_workout(run).active_minutes == 45


def test_tables_render(night, run):
    assert "7h00" in format_nights([to_night(night)])
    table = format_workouts([to_workout(run)])
    assert "Run" in table and "1 allenamenti" in table
