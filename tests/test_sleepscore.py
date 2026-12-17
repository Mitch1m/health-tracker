import random
from datetime import date

from conftest import make_sleep

from health_tracker import cli, sleepscore, storage
from health_tracker.config import DATA_TYPES
from health_tracker.sleepscore import SleepFeatures, components, features, fit, score


def seg(start, end, kind):
    return {"startTime": start, "endTime": end, "type": kind}


def session_with_interruptions():
    s = make_sleep("n", "2026-12-10T22:00:00Z", "2026-12-11T06:00:00Z")["sleep"]
    s["stages"] = [
        seg("2026-12-10T22:00:00Z", "2026-12-10T22:08:00Z", "AWAKE"),  # falling asleep
        seg("2026-12-10T22:08:00Z", "2026-12-11T01:00:00Z", "LIGHT"),
        seg("2026-12-11T01:00:00Z", "2026-12-11T01:12:00Z", "AWAKE"),  # real awakening
        seg("2026-12-11T01:12:00Z", "2026-12-11T03:00:00Z", "DEEP"),
        seg("2026-12-11T03:00:00Z", "2026-12-11T03:03:00Z", "AWAKE"),  # brief: restless
        seg("2026-12-11T03:03:00Z", "2026-12-11T05:58:00Z", "REM"),
        seg("2026-12-11T05:58:00Z", "2026-12-11T06:00:00Z", "AWAKE"),  # getting up
    ]
    s["shortAwakenings"] = [
        seg("2026-12-10T23:00:00Z", "2026-12-10T23:01:00Z", "LIGHT"),
        seg("2026-12-11T04:00:00Z", "2026-12-11T04:02:00Z", "LIGHT"),
    ]
    return s


def test_features_split_real_awakenings_from_restlessness():
    f = features(session_with_interruptions())
    assert (f.awakenings, f.awake_minutes) == (1, 12)
    assert f.restless_minutes == 3 + 1 + 2  # brief awake segment + short awakenings
    assert (f.minutes_asleep, f.minutes_deep, f.minutes_rem) == (420, 70, 95)


def test_components_are_between_zero_and_one():
    perfect = SleepFeatures(480, 100, 100, 0, 0, 0)
    awful = SleepFeatures(60, 0, 0, 30, 4, 90)
    assert set(components(perfect).values()) == {1.0}
    assert all(0.0 <= v <= 1.0 for v in components(awful).values())
    assert score(perfect) == 100
    assert score(awful) < 20


def test_missing_stages_assume_an_average_night():
    assert components(SleepFeatures(480, None, None, 0, 0, 0))["fasi"] == 0.75


def test_fit_recovers_known_weights():
    rng = random.Random(1)
    truth = {"base": 10.0, "durata": 40.0, "fasi": 10.0, "calma": 20.0, "continuita": 20.0}
    samples = []
    for _ in range(30):
        f = SleepFeatures(
            rng.randint(60, 600),
            rng.randint(0, 150),
            rng.randint(0, 150),
            rng.randint(0, 60),
            rng.randint(0, 4),
            rng.randint(0, 60),
        )
        c = components(f)
        y = truth["base"] + sum(truth[k] * c[k] for k in sleepscore.COMPONENTS)
        samples.append((f, y))
    fitted = fit(samples)
    for k, v in truth.items():
        assert abs(fitted[k] - v) < 0.5, k
    assert sleepscore.mae(samples, fitted) < 1


def test_fit_never_returns_negative_component_weights():
    rng = random.Random(2)
    samples = [
        (SleepFeatures(rng.randint(60, 600), 50, 50, rng.randint(0, 60), 0, 0), rng.uniform(0, 100))
        for _ in range(12)
    ]
    fitted = fit(samples)
    assert all(fitted[k] >= 0 for k in sleepscore.COMPONENTS)
    assert sleepscore.leave_one_out_mae(samples) >= 0


def test_weights_round_trip(tmp_path):
    path = tmp_path / "w.json"
    assert sleepscore.load_weights(path) == sleepscore.DEFAULT_WEIGHTS
    sleepscore.save_weights(path, {**sleepscore.DEFAULT_WEIGHTS, "base": 5.0})
    assert sleepscore.load_weights(path)["base"] == 5.0


def test_calibrate_command(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HEALTH_TRACKER_HOME", str(tmp_path))
    raw = tmp_path / "data" / "raw"
    nights, lines = [], ["giorno,punteggio"]
    for i, (hours, fitbit) in enumerate(
        [(6, 70), (7, 80), (8, 90), (5, 60), (9, 92), (4, 50), (7, 78)]
    ):
        day = date(2026, 12, 2 + i)
        start = f"2026-12-{1 + i:02d}T23:00:00Z"
        end = f"{day}T{hours - 1:02d}:00:00Z"
        nights.append(make_sleep(f"n{i}", start, end, asleep=hours * 60 - 20))
        lines.append(f"{day},{fitbit}")
    lines.append("2026-12-20,N/A")
    storage.write_window(raw, DATA_TYPES["sleep"], nights, date(2026, 12, 1), date(2026, 12, 31))
    (tmp_path / "data" / "fitbit_scores.csv").write_text("\n".join(lines), encoding="utf-8")

    assert cli.main(["calibrate", "--save"]) == 0

    out = capsys.readouterr().out
    assert "Notti usate: 7" in out
    assert (tmp_path / "data" / "sleep_score_weights.json").exists()


def test_weights_from_environment_win(tmp_path, monkeypatch):
    monkeypatch.setenv("SLEEP_SCORE_WEIGHTS", '{"base": -3.5}')
    assert sleepscore.load_weights(tmp_path / "missing.json")["base"] == -3.5
