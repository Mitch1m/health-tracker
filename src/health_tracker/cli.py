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
    print(f"Login riuscito. Token salvato in {token_file} (non finisce mai su git).")


def cmd_check(_: argparse.Namespace) -> None:
    client = _client()
    identity = client.get_identity()
    print("Account Google Health collegato.")
    print(f"  Health user id: {identity.get('healthUserId', '?')}")
    try:
        devices = client.list_paired_devices()
    except ApiError as exc:
        if exc.status != 403:
            raise
        # pairedDevices needs `.settings.readonly`, deliberately not requested.
        print("  (Elenco dispositivi saltato: richiede un permesso in più, non necessario.)")
        return
    items = devices.get("pairedDevices", [])
    if not items:
        print("Nessun dispositivo associato trovato.")
    for d in items:
        model = d.get("deviceVersion") or d.get("displayName") or d.get("name", "?")
        print(f"  Dispositivo: {model} — ultima sincronizzazione: {d.get('lastSyncTime', '?')}")


def cmd_fetch(args: argparse.Namespace) -> None:
    end = args.to_date + timedelta(days=1)  # the API range is [start, end)
    start = args.from_date or end - timedelta(days=args.days)
    client = _client()
    raw_dir = get_paths().raw_dir
    for name in args.types:
        spec = DATA_TYPES[name]
        points = list(client.list_data_points(spec, start, end, page_size=spec.page_size))
        per_day = storage.write_window(raw_dir, spec, points, start, end)
        print(f"{name}: {len(points)} record in {len(per_day)} giorni ({start} → {args.to_date})")
    if not getattr(args, "quiet", False):
        print(f"Dati grezzi in {raw_dir}")


def cmd_summary(args: argparse.Namespace) -> None:
    raw_dir = get_paths().raw_dir
    since = date.today() - timedelta(days=args.days)
    if "sleep" in args.types:
        nights = [summary.to_night(p) for p in storage.read_all(raw_dir, DATA_TYPES["sleep"])]
        print("SONNO\n" + summary.format_nights([n for n in nights if n.day >= since]) + "\n")
    if "exercise" in args.types:
        workouts = [
            summary.to_workout(p) for p in storage.read_all(raw_dir, DATA_TYPES["exercise"])
        ]
        print("ALLENAMENTI\n" + summary.format_workouts([w for w in workouts if w.day >= since]))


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
        "Giorno      Letto  Sveglia Dormito Eff  Punt  FCr HRV  | 7h30 <1:00 Sveg Lett"
        " | Cardio Palestra | Attività"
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
        "\n✓ = abitudine rispettata, · = no, - = dati insufficienti."
        "  Eff = efficienza, Punt = punteggio sonno (nostro), FCr = FC a riposo."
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
            f"Servono almeno 6 notti con punteggio Fitbit in {paths.fitbit_scores_file} "
            f"(formato: 2026-12-15,89). Trovate: {len(samples)}."
        )
        return
    pairs = [(f, y) for _, f, y in samples]
    fitted = sleepscore.fit(pairs)
    current = sleepscore.load_weights(paths.score_weights_file)

    print("Giorno      Fitbit Default Tarato | durata fasi calma contin. | risv. min irreq.")
    for d, f, y in samples:
        c = sleepscore.components(f)
        print(
            f"{d}   {y:>4.0f}   {sleepscore.score(f):>5} {sleepscore.score(f, fitted):>6} |"
            f"  {c['durata']:.2f}  {c['fasi']:.2f}  {c['calma']:.2f}  {c['continuita']:.2f}  |"
            f"   {f.awakenings:>2}  {f.awake_minutes:>3}   {f.restless_minutes:>3}"
        )
    print(f"\nNotti usate: {len(samples)}")
    default_mae = sleepscore.mae(pairs, sleepscore.DEFAULT_WEIGHTS)
    print(f"Errore medio pesi di default:       {default_mae:.1f}")
    print(f"Errore medio pesi in uso ora:       {sleepscore.mae(pairs, current):.1f}")
    print(f"Errore medio pesi tarati:           {sleepscore.mae(pairs, fitted):.1f}")
    print(f"Errore su notti non viste (LOO):    {sleepscore.leave_one_out_mae(pairs):.1f}")
    print("Pesi tarati: " + ", ".join(f"{k} {v}" for k, v in fitted.items()))
    if args.save:
        sleepscore.save_weights(paths.score_weights_file, fitted)
        print(f"Salvati in {paths.score_weights_file}: `days` ora usa questi pesi.")
    else:
        print("Per usarli: uv run health-tracker calibrate --save")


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
    client = notion.NotionClient(config.token)
    pages = client.pages_by_day(config.data_source_id, start, today)
    changes, missing = notion.plan_changes(rows, pages)

    quiet = getattr(args, "quiet", False)  # in CI logs: counts only, no personal details
    for change in changes:
        if not quiet:
            marks = ", ".join(f"{k} {'✓' if v else '·'}" for k, v in change.values.items())
            print(f"{change.day}: {marks}")
        if not args.dry_run:
            client.update_checkboxes(change.page_id, change.values)
    verb = "da aggiornare (prova, nessuna modifica fatta)" if args.dry_run else "aggiornate"
    print(f"Notion: {len(changes)} giornate {verb}, {len(pages) - len(changes)} già a posto.")
    if missing and not quiet:
        print("Giornate assenti in Notion (saltate): " + ", ".join(map(str, missing)))
    elif missing:
        print(f"Giornate assenti in Notion (saltate): {len(missing)}")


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
        print(f"Creato il foglio Google: {url}")
    table = sheets.merge(client.read_rows(spreadsheet_id), [sheets.to_row(r) for r in rows])
    client.write_table(spreadsheet_id, table)
    print(f"Foglio Google: {len(rows)} giorni aggiornati, {len(table)} righe in totale.")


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
    }
    return values


def cmd_secrets(args: argparse.Namespace) -> None:
    values = collect_secrets(get_paths())
    if args.repo:
        _upload_secrets(values, args.repo)
        return
    print("Valori da copiare in GitHub → Settings → Secrets and variables → Actions.")
    print("ATTENZIONE: sono chiavi private, non incollarle in chat né in file del repository.\n")
    for name, value in values.items():
        print(f"{name}\n{value or '(MANCANTE)'}\n")


def _upload_secrets(values: dict[str, str], repo: str) -> None:
    """Send each value to `gh secret set` through stdin: nothing is printed or saved."""
    import shutil
    import subprocess

    gh = shutil.which("gh")
    if gh is None:
        raise AuthError("GitHub CLI (gh) non trovato: installalo o copia i valori a mano.")
    for name, value in values.items():
        if not value:
            print(f"{name}: MANCANTE, saltato")
            continue
        subprocess.run(
            [gh, "secret", "set", name, "--repo", repo],
            input=value,
            text=True,
            check=True,
            capture_output=True,
        )
        print(f"{name}: caricato")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="health-tracker", description="Sonno e allenamenti dalla Google Health API."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    log = sub.add_parser("login", help="accesso a Google (una volta sola)")
    log.add_argument("--sheets", action="store_true", help="accesso separato per il foglio Google")
    log.set_defaults(func=cmd_login)
    sub.add_parser("check", help="verifica collegamento e dispositivi").set_defaults(func=cmd_check)

    types = dict(nargs="+", choices=sorted(DATA_TYPES), default=sorted(DATA_TYPES))
    fetch = sub.add_parser("fetch", help="scarica i dati in data/raw/")
    fetch.add_argument("--days", type=int, default=30, help="quanti giorni indietro (default 30)")
    fetch.add_argument("--from", dest="from_date", type=date.fromisoformat, help="YYYY-MM-DD")
    fetch.add_argument(
        "--to", dest="to_date", type=date.fromisoformat, default=date.today(), help="YYYY-MM-DD"
    )
    fetch.add_argument("--types", **types)
    fetch.set_defaults(func=cmd_fetch)

    summ = sub.add_parser("summary", help="riepilogo leggibile dei dati scaricati")
    summ.add_argument("--days", type=int, default=30)
    summ.add_argument("--types", **types)
    summ.set_defaults(func=cmd_summary)

    days = sub.add_parser("days", help="una riga per giorno: numeri e abitudini")
    days.add_argument("--days", type=int, default=14)
    days.set_defaults(func=cmd_days)

    cal = sub.add_parser("calibrate", help="tara il punteggio sonno sui punteggi Fitbit")
    cal.add_argument("--save", action="store_true", help="salva i pesi tarati")
    cal.set_defaults(func=cmd_calibrate)

    sync = sub.add_parser("sync-notion", help="spunta le abitudini nell'habit tracker Notion")
    sync.add_argument("--days", type=int, default=14, help="giorni da aggiornare (default 14)")
    sync.add_argument("--dry-run", action="store_true", help="mostra cosa cambierebbe")
    sync.set_defaults(func=cmd_sync_notion)

    sheet = sub.add_parser("sync-sheet", help="scrive una riga per giorno sul foglio Google")
    sheet.add_argument("--days", type=int, default=14, help="giorni da aggiornare (default 14)")
    sheet.set_defaults(func=cmd_sync_sheet)

    run = sub.add_parser("run", help="scarica i dati e aggiorna Notion e foglio Google")
    run.add_argument("--days", type=int, default=14, help="giorni da aggiornare (default 14)")
    run.add_argument(
        "--fetch-days",
        type=int,
        default=30,
        help="giorni da scaricare (default 30: servono 14 giorni in più per la regolarità)",
    )
    run.add_argument("--quiet", action="store_true", help="log senza dettagli personali")
    run.set_defaults(func=cmd_run)

    sec = sub.add_parser("secrets", help="valori per i GitHub Secrets (o caricali con --repo)")
    sec.add_argument("--repo", help="es. Mitch1m/health-tracker: li carica con gh senza mostrarli")
    sec.set_defaults(func=cmd_secrets)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        args.func(args)
    except (AuthError, ApiError, notion.NotionError) as exc:
        print(f"Errore: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
