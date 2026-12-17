"""Command line interface of health-tracker (run `health-tracker -h` for the commands)."""

from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta

from . import auth, daily, notion, sheets, sleepscore, storage, summary
from .auth import AuthError, load_credentials, login
from .client import ApiError, HealthClient
from .config import DATA_TYPES, get_paths


def _google_session(token_file, grant):
    from google.auth.transport.requests import AuthorizedSession

    return AuthorizedSession(load_credentials(token_file, grant))  # refreshes by itself


def _client() -> HealthClient:
    return HealthClient(_google_session(get_paths().token_file, auth.HEALTH))


def _sheets_client() -> sheets.SheetsClient:
    return sheets.SheetsClient(_google_session(get_paths().sheets_token_file, auth.SHEETS))


def cmd_login(args: argparse.Namespace) -> None:
    paths = get_paths()
    if args.sheets:
        token_file, grant = paths.sheets_token_file, auth.SHEETS
    else:
        token_file, grant = paths.token_file, auth.HEALTH
    login(paths.client_secret_file, token_file, grant)
    print(f"Logged in. Token saved to {token_file} (never committed to git).")


def cmd_check(_: argparse.Namespace) -> None:
    client = _client()
    identity = client.get_identity()
    print("Google Health account linked.")
    print(f"  Health user id: {identity.get('healthUserId', '?')}")
    try:
        devices = client.list_paired_devices()
    except ApiError as exc:
        if exc.status != 403:
            raise
        # pairedDevices needs `.settings.readonly`, deliberately not requested.
        print("  (Device list skipped: it needs an extra permission that is not required.)")
        return
    items = devices.get("pairedDevices", [])
    if not items:
        print("No paired devices found.")
    for d in items:
        model = d.get("deviceVersion") or d.get("displayName") or d.get("name", "?")
        print(f"  Device: {model} — last sync: {d.get('lastSyncTime', '?')}")


def cmd_fetch(args: argparse.Namespace) -> None:
    end = args.to_date + timedelta(days=1)  # the API range is [start, end)
    start = args.from_date or end - timedelta(days=args.days)
    client = _client()
    raw_dir = get_paths().raw_dir
    for name in args.types:
        spec = DATA_TYPES[name]
        points = list(client.list_data_points(spec, start, end, page_size=spec.page_size))
        per_day = storage.write_window(raw_dir, spec, points, start, end)
        print(f"{name}: {len(points)} records over {len(per_day)} days ({start} → {args.to_date})")
    if not getattr(args, "quiet", False):
        print(f"Raw data in {raw_dir}")


def cmd_summary(args: argparse.Namespace) -> None:
    raw_dir = get_paths().raw_dir
    since = date.today() - timedelta(days=args.days)
    if "sleep" in args.types:
        nights = [summary.to_night(p) for p in storage.read_all(raw_dir, DATA_TYPES["sleep"])]
        print("SLEEP\n" + summary.format_nights([n for n in nights if n.day >= since]) + "\n")
    if "exercise" in args.types:
        workouts = [
            summary.to_workout(p) for p in storage.read_all(raw_dir, DATA_TYPES["exercise"])
        ]
        print("WORKOUTS\n" + summary.format_workouts([w for w in workouts if w.day >= since]))


def _mark(value: bool | None) -> str:
    return "-" if value is None else ("✓" if value else "·")


def cmd_days(args: argparse.Namespace) -> None:
    paths = get_paths()
    end = date.today() + timedelta(days=1)
    weights = sleepscore.load_weights(paths.score_weights_file)
    rows = daily.build_days(
        paths.raw_dir, end - timedelta(days=args.days), end, score_weights=weights
    )
    print(
        "Day         Bed    Wake    Asleep  Eff  Score RHR HRV  | 7h30 <1:00 Wake Bed "
        " | Cardio Gym      | Activities"
    )
    for r in rows:
        slept = f"{r.minutes_asleep // 60}h{r.minutes_asleep % 60:02d}" if r.minutes_asleep else "-"
        eff = f"{r.efficiency:.0%}" if r.efficiency is not None else "-"
        habits = "    ".join(
            _mark(v)
            for v in (
                r.habit_sleep_7h30,
                r.habit_bed_before_1,
                r.habit_regular_wake,
                r.habit_regular_bedtime,
            )
        )
        print(
            f"{r.day}  {r.bedtime or '  -  '}  {r.wake_time or '  -  '}   {slept:>5}"
            f"  {eff:>4} {r.sleep_score if r.sleep_score is not None else '-':>4}"
            f"  {r.resting_heart_rate or '-':>3} {r.hrv_ms or '-':>4} |  {habits} |"
            f"   {_mark(r.habit_cardio)}      {_mark(r.habit_gym)}     | {r.activities}"
        )
    print(
        "\n✓ = habit met, · = not met, - = not enough data."
        "  Eff = efficiency, Score = sleep score (ours), RHR = resting heart rate."
    )


def _read_fitbit_scores(path) -> dict[date, float]:
    scores: dict[date, float] = {}
    if not path.exists():
        return scores
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 2 or not parts[1].replace(".", "", 1).isdigit():
            continue  # header, empty line or N/A
        scores[date.fromisoformat(parts[0])] = float(parts[1])
    return scores


def cmd_calibrate(args: argparse.Namespace) -> None:
    paths = get_paths()
    scores = _read_fitbit_scores(paths.fitbit_scores_file)
    sessions = daily.main_sleep_by_day(
        paths.raw_dir,
        min(scores, default=date.today()),
        max(scores, default=date.today()) + timedelta(days=1),
    )
    samples = [
        (d, sleepscore.features(sessions[d]), y) for d, y in sorted(scores.items()) if d in sessions
    ]
    if len(samples) < 6:
        print(
            f"At least 6 nights with a Fitbit score are needed in {paths.fitbit_scores_file} "
            f"(format: 2026-12-15,89). Found: {len(samples)}."
        )
        return
    pairs = [(f, y) for _, f, y in samples]
    fitted = sleepscore.fit(pairs)
    current = sleepscore.load_weights(paths.score_weights_file)

    print("Day         Fitbit Default Fitted |  dur.  stag  calm  cont  | wake  min  restl")
    for d, f, y in samples:
        c = sleepscore.components(f)
        print(
            f"{d}   {y:>4.0f}   {sleepscore.score(f):>5} {sleepscore.score(f, fitted):>6} |"
            f"  {c['duration']:.2f}  {c['stages']:.2f}  {c['calm']:.2f}  {c['continuity']:.2f}  |"
            f"   {f.awakenings:>2}  {f.awake_minutes:>3}   {f.restless_minutes:>3}"
        )
    print(f"\nNights used: {len(samples)}")
    default_mae = sleepscore.mae(pairs, sleepscore.DEFAULT_WEIGHTS)
    print(f"Mean error, default weights:        {default_mae:.1f}")
    print(f"Mean error, weights in use:         {sleepscore.mae(pairs, current):.1f}")
    print(f"Mean error, fitted weights:         {sleepscore.mae(pairs, fitted):.1f}")
    print(f"Error on unseen nights (LOO):       {sleepscore.leave_one_out_mae(pairs):.1f}")
    print("Fitted weights: " + ", ".join(f"{k} {v}" for k, v in fitted.items()))
    if args.save:
        sleepscore.save_weights(paths.score_weights_file, fitted)
        print(f"Saved to {paths.score_weights_file}: `days` now uses these weights.")
    else:
        print("To use them: uv run health-tracker calibrate --save")


def cmd_sync_notion(args: argparse.Namespace) -> None:
    paths = get_paths()
    config = notion.load_config(paths.secrets_dir)
    today = date.today()
    start = today - timedelta(days=args.days - 1)
    rows = daily.build_days(
        paths.raw_dir,
        start,
        today + timedelta(days=1),
        score_weights=sleepscore.load_weights(paths.score_weights_file),
    )
    client = notion.NotionClient(config.token, properties=config.properties)
    pages = client.pages_by_day(config.data_source_id, start, today)
    changes, missing = notion.plan_changes(rows, pages, config.properties)

    quiet = getattr(args, "quiet", False)  # in CI logs: counts only, no personal details
    for change in changes:
        if not quiet:
            marks = ", ".join(f"{k} {'✓' if v else '·'}" for k, v in change.values.items())
            print(f"{change.day}: {marks}")
        if not args.dry_run:
            client.update_checkboxes(change.page_id, change.values)
    verb = "to update (dry run, nothing changed)" if args.dry_run else "updated"
    print(f"Notion: {len(changes)} days {verb}, {len(pages) - len(changes)} already up to date.")
    if missing and not quiet:
        print("Days with no Notion page (skipped): " + ", ".join(map(str, missing)))
    elif missing:
        print(f"Days with no Notion page (skipped): {len(missing)}")


def cmd_sync_sheet(args: argparse.Namespace) -> None:
    paths = get_paths()
    today = date.today()
    start = today - timedelta(days=args.days - 1)
    rows = daily.build_days(
        paths.raw_dir,
        start,
        today + timedelta(days=1),
        score_weights=sleepscore.load_weights(paths.score_weights_file),
    )
    client = _sheets_client()
    spreadsheet_id = sheets.load_sheet_id(paths.secrets_dir)
    if spreadsheet_id is None:
        spreadsheet_id, url = client.create()
        sheets.save_sheet_id(paths.secrets_dir, spreadsheet_id, url)
        print(f"Created the Google Sheet: {url}")
    elif client.ensure_tab(spreadsheet_id):
        print(f'Renamed the first tab of the Google Sheet to "{sheets.TAB}".')
    table = sheets.merge(client.read_rows(spreadsheet_id), [sheets.to_row(r) for r in rows])
    client.write_table(spreadsheet_id, table)
    print(f"Google Sheet: {len(rows)} days updated, {len(table)} rows in total.")


def cmd_run(args: argparse.Namespace) -> None:
    """Everything the daily automation does, in order."""
    cmd_fetch(
        argparse.Namespace(
            days=args.fetch_days,
            from_date=None,
            to_date=date.today(),
            types=sorted(DATA_TYPES),
            quiet=args.quiet,
        )
    )
    cmd_sync_notion(argparse.Namespace(days=args.days, dry_run=False, quiet=args.quiet))
    cmd_sync_sheet(argparse.Namespace(days=args.days))


def collect_secrets(paths) -> dict[str, str]:
    """Values the GitHub Action needs, read from the local configuration files."""
    import json

    def read(path) -> dict:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    client = read(paths.client_secret_file)
    client = client.get("installed") or client.get("web") or {}
    notion_cfg = read(paths.secrets_dir / "notion.json")
    values = {
        "GOOGLE_CLIENT_ID": client.get("client_id", ""),
        "GOOGLE_CLIENT_SECRET": client.get("client_secret", ""),
        "GOOGLE_REFRESH_TOKEN": read(paths.token_file).get("refresh_token", ""),
        "GOOGLE_SHEETS_REFRESH_TOKEN": read(paths.sheets_token_file).get("refresh_token", ""),
        "GOOGLE_SHEET_ID": sheets.load_sheet_id(paths.secrets_dir) or "",
        "NOTION_TOKEN": notion_cfg.get("token", ""),
        "NOTION_DATA_SOURCE_ID": notion_cfg.get("data_source_id", ""),
        "SLEEP_SCORE_WEIGHTS": json.dumps(sleepscore.load_weights(paths.score_weights_file)),
        # Optional: only needed if your Notion properties are not named like the defaults.
        "NOTION_PROPERTIES": (
            json.dumps(notion_cfg["properties"])  # ASCII-only: safe on any console
            if notion_cfg.get("properties")
            else ""
        ),
    }
    return values


def cmd_secrets(args: argparse.Namespace) -> None:
    values = collect_secrets(get_paths())
    if args.repo:
        _upload_secrets(values, args.repo)
        return
    print("Values to copy into GitHub → Settings → Secrets and variables → Actions.")
    print("WARNING: these are private keys: never paste them in a chat or a repository file.\n")
    for name, value in values.items():
        print(f"{name}\n{value or '(MISSING)'}\n")


def _upload_secrets(values: dict[str, str], repo: str) -> None:
    """Send each value to `gh secret set` through stdin: nothing is printed or saved."""
    import shutil
    import subprocess

    gh = shutil.which("gh")
    if gh is None:
        raise AuthError("GitHub CLI (gh) not found: install it or copy the values by hand.")
    for name, value in values.items():
        if not value:
            print(f"{name}: not set, skipped")
            continue
        subprocess.run(
            [gh, "secret", "set", name, "--repo", repo],
            input=value,
            text=True,
            encoding="utf-8",  # not the Windows console code page
            check=True,
            capture_output=True,
        )
        print(f"{name}: uploaded")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="health-tracker", description="Sleep and workouts from the Google Health API."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    log = sub.add_parser("login", help="sign in to Google (once)")
    log.add_argument("--sheets", action="store_true", help="separate sign-in for the Google Sheet")
    log.set_defaults(func=cmd_login)
    sub.add_parser("check", help="check the connection and devices").set_defaults(func=cmd_check)

    types = dict(nargs="+", choices=sorted(DATA_TYPES), default=sorted(DATA_TYPES))
    fetch = sub.add_parser("fetch", help="download the data to data/raw/")
    fetch.add_argument("--days", type=int, default=30, help="how many days back (default 30)")
    fetch.add_argument("--from", dest="from_date", type=date.fromisoformat, help="YYYY-MM-DD")
    fetch.add_argument(
        "--to", dest="to_date", type=date.fromisoformat, default=date.today(), help="YYYY-MM-DD"
    )
    fetch.add_argument("--types", **types)
    fetch.set_defaults(func=cmd_fetch)

    summ = sub.add_parser("summary", help="readable summary of the downloaded data")
    summ.add_argument("--days", type=int, default=30)
    summ.add_argument("--types", **types)
    summ.set_defaults(func=cmd_summary)

    days = sub.add_parser("days", help="one row per day: numbers and habits")
    days.add_argument("--days", type=int, default=14)
    days.set_defaults(func=cmd_days)

    cal = sub.add_parser("calibrate", help="calibrate the sleep score on Fitbit scores")
    cal.add_argument("--save", action="store_true", help="save the fitted weights")
    cal.set_defaults(func=cmd_calibrate)

    sync = sub.add_parser("sync-notion", help="tick the habits in the Notion habit tracker")
    sync.add_argument("--days", type=int, default=14, help="days to update (default 14)")
    sync.add_argument("--dry-run", action="store_true", help="show what would change")
    sync.set_defaults(func=cmd_sync_notion)

    sheet = sub.add_parser("sync-sheet", help="write one row per day to the Google Sheet")
    sheet.add_argument("--days", type=int, default=14, help="days to update (default 14)")
    sheet.set_defaults(func=cmd_sync_sheet)

    run = sub.add_parser("run", help="download the data and update Notion and the Google Sheet")
    run.add_argument("--days", type=int, default=14, help="days to update (default 14)")
    run.add_argument(
        "--fetch-days",
        type=int,
        default=30,
        help="days to download (default 30: regularity needs 14 extra days)",
    )
    run.add_argument("--quiet", action="store_true", help="logs without personal details")
    run.set_defaults(func=cmd_run)

    sec = sub.add_parser(
        "secrets", help="values for the GitHub Secrets (or upload them with --repo)"
    )
    sec.add_argument(
        "--repo", help="e.g. owner/health-tracker: upload them with gh without printing them"
    )
    sec.set_defaults(func=cmd_secrets)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        args.func(args)
    except (AuthError, ApiError, notion.NotionError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
