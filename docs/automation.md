# Automation with GitHub Actions

The [`daily.yml`](../.github/workflows/daily.yml) workflow runs every day at 15:00 UTC
(change the `cron` line to suit your time zone) and can be started by hand from
**Actions → Daily sync → Run workflow**. It runs:

```bash
uv run health-tracker run --quiet
```

that is: it downloads the last 30 days (14 to update plus 14 to compute regularity) and
updates Notion and the Google Sheet for the last 14 days. With `--quiet` the logs show
counts only, never dates or values.

**No health data is stored in the repository**: the Action's machine is thrown away at
the end of each run, and the Google Sheet is the historical archive.

## 1. Publish the Google app "in production"

While the app is in *Testing* the refresh token expires after 7 days and the automation
would stop.

1. Google Cloud → **Google Auth Platform** → **Audience** → **Publish app** → confirm.
   Google asks for a complete **Branding** page first (home page, privacy policy link,
   authorized domain). Verification is not needed: for personal use (up to 100 users)
   the app works unverified, with an "unverified app" warning at sign-in.
2. Sign in again **both** times, so the new tokens do not have the 7-day expiry:

   ```bash
   uv run health-tracker login
   uv run health-tracker login --sheets
   ```

## 2. Store the keys in GitHub Secrets

The easiest way, with [GitHub CLI](https://cli.github.com/) signed in (`gh auth login`):

```bash
uv run health-tracker secrets --repo YOUR-USER/health-tracker
```

reads the keys from `.secrets/` and uploads them one by one with `gh secret set`, without
printing them. Alternatively, `uv run health-tracker secrets` (without `--repo`) shows
them **on your computer only**, to copy by hand into GitHub → **Settings → Secrets and
variables → Actions → New repository secret**:

| Secret | Source |
|---|---|
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | `.secrets/client_secret.json` |
| `GOOGLE_REFRESH_TOKEN` | `.secrets/token.json` (health data grant) |
| `GOOGLE_SHEETS_REFRESH_TOKEN` | `.secrets/token_sheets.json` (Sheet grant) |
| `GOOGLE_SHEET_ID` | `.secrets/google_sheet.json` |
| `NOTION_TOKEN`, `NOTION_DATA_SOURCE_ID` | `.secrets/notion.json` |
| `NOTION_PROPERTIES` (optional) | `properties` in `.secrets/notion.json`, if your Notion names differ from the defaults |
| `SLEEP_SCORE_WEIGHTS` | calibrated sleep score weights (`calibrate --save`) |

Never paste these values in a chat, an issue or a repository file.

## 3. Try it

**Actions → Daily sync → Run workflow**. Within a couple of minutes the job should turn
green; the log shows lines like `Notion: 2 days updated, 12 already up to date.`

## Troubleshooting

| In the log | Fix |
|---|---|
| `refresh token is no longer valid` | App still in *Testing*, or token revoked: step 1, then update the secrets. |
| `Notion HTTP 401` | `NOTION_TOKEN` wrong or revoked. |
| `Notion HTTP 404` | The habit tracker page is not shared with the connection. |
| `HTTP 403 … SCOPE_INSUFFICIENT` | The two refresh tokens are swapped: health and Sheet go in their own secrets. |
| `Unknown Notion properties` | A key in `NOTION_PROPERTIES` is misspelled: see [notion.md](notion.md). |
