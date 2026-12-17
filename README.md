# health-tracker

A personal **sleep and workout** tracker that runs on its own every day:

1. downloads my Fitbit data from the new [Google Health API](https://developers.google.com/health)
   (the successor of the Fitbit Web API, shut down on 2 November 2026);
2. works out the day's numbers and habits;
3. **ticks the habits in a Notion habit tracker** (handy on the phone);
4. updates a **Google Sheet** with one row per day, the archive for analysis and charts.

```mermaid
flowchart LR
    F[Fitbit Air] -->|phone sync| G[Google Health cloud]
    G -->|Google Health API| A[GitHub Action<br/>every day]
    A --> D[Daily computation<br/>habits + sleep score]
    D --> N[Notion<br/>habit tracker]
    D --> S[Google Sheet<br/>one row per day]
```

## What it computes

| | Rule | Where |
|---|---|---|
| **Slept 7h30+** | minutes asleep in the main sleep of the night | Notion + Sheet |
| **In bed by 01:00** | time of falling asleep | Notion + Sheet |
| **Regular wake-up** | within ±30 min of the median of the previous 14 days | Notion + Sheet |
| **Cardio** | rugby, running, swimming, football: ≥ 30 min in the day **or** ≥ 20 active zone minutes | Notion + Sheet |
| **Gym** | strength training, same threshold | Notion + Sheet |
| Regular bedtime | within ±45 min of the median | Sheet |
| Sleep score | our own model, calibrated on the Fitbit app's score (see below) | Sheet |
| Numbers | times, sleep stages, awakenings, restlessness, resting HR, HRV, zone minutes, walks | Sheet |

All thresholds live in one place (`Rules` in `daily.py`). Walks are recorded but never
count as a workout. Sessions of the same category are added up over the day, because the
Fitbit often splits one workout into several pieces.

### The sleep score

The Fitbit app's sleep score is **not available in the API**. `sleepscore.py` rebuilds
its structure from four components computed from the minute-by-minute sleep stages:
duration, deep + REM share, restlessness (micro-awakenings) and continuity (awakenings
longer than 5 minutes). The `calibrate` command estimates the weights with non-negative
least squares, from scores copied by hand from the app.

Over 13 nights the mean error is **1.1 points** on the calibration data and **2.1 points**
on unseen nights (leave-one-out validation), down from 9.8 for the first version.

### Lessons learned

- The Fitbit does not measure when you go to bed, only when you fall asleep ("minutes to
  fall asleep" is always 0), so sleep efficiency is always between 93 and 99%: it was
  dropped from the habits.
- Automatic workout detection is sometimes wrong (skiing logged as rugby, airport stress
  as a workout). Corrections are made in the Google Health app: every run downloads the
  last days again, so they reach Notion and the Sheet by themselves.
- Google Health scopes cannot be requested together with other Google scopes: there are
  two separate sign-ins, one for the health data and one for the Sheet.

## Privacy and security

- **No health data in the repository.** The Action downloads the last 30 days, updates
  Notion and the Sheet, and then the machine is thrown away. Logs contain counts only,
  never dates or values.
- Least privilege: Google Health **read-only** (no GPS); Drive limited to **the files the
  app creates**; Notion limited to the habit tracker page, read and update only.
- Keys and tokens live in `.secrets/` locally (ignored by git) and in GitHub Secrets for
  the automation.
- Tests use synthetic data only: CI never sees keys or real data.

## Usage

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run health-tracker login            # Google Health data (once)
uv run health-tracker login --sheets   # Google Sheet (once)

uv run health-tracker fetch --days 30  # download the data to data/raw/
uv run health-tracker days             # day-by-day table with the habits
uv run health-tracker sync-notion      # tick the habits in Notion
uv run health-tracker sync-sheet       # update the Google Sheet
uv run health-tracker run              # everything, as the automation does
```

Other commands: `check` (linked account), `summary` (nights and workouts),
`calibrate [--save]` (sleep score calibration), `secrets` (values for the GitHub Secrets).

Guides:
- [Set up Google Cloud](docs/setup-google-cloud.md)
- [Connect Notion](docs/notion.md)
- [Automation with GitHub Actions](docs/automation.md)

## Structure

```text
src/health_tracker/
├── auth.py        # Google OAuth: two separate grants (health / sheet)
├── client.py      # Google Health API: filters, pagination, retries with backoff
├── storage.py     # raw JSON data, one file per type and day, idempotent writes
├── daily.py       # one row per day: numbers, habits, workouts per category
├── sleepscore.py  # sleep score and its calibration (non-negative least squares)
├── notion.py      # updates only the checkboxes that change
├── sheets.py      # Google Sheet: merge by date, sorted rewrite
├── summary.py     # readable terminal tables
├── timeutil.py    # local times from time zone offsets (also while travelling)
└── cli.py         # commands
```

```bash
uv run pytest        # 75+ tests on synthetic data
uv run ruff check .  # lint
```

## Roadmap

- [x] Google Health API download, daily habits, calibrated sleep score
- [x] Notion and Google Sheet
- [x] Daily automation with GitHub Actions
- [ ] Notion day pages created automatically
- [ ] Weekly summary (weekend vs weekdays, resting HR, HRV, walks)
- [ ] Weekly report written by an AI model, from the summaries only

## License

MIT
