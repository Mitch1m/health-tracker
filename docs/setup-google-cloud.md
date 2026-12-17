# Set up Google Cloud (once, about 10 minutes)

Reading your data requires an "app" registered on Google Cloud. Nothing gets developed:
it is just a record that tells Google *"this script may read my sleep and workouts on my
behalf"*. Everyone who uses this project creates their own.

It is all free: no credit card is needed.

## 0. Prerequisite: the Google Health app on your phone

Your Fitbit must sync with the **Google Health** app (App Store / Play Store), using the
**same Google account** you will use below. If the account is not linked, the API answers
with the error `ACCOUNT_NOT_LINKED`.

## 1. Create a project

1. Go to <https://console.cloud.google.com> and sign in.
2. Click the project picker at the top, then **New project**.
3. Name: for example `health-tracker`. Organization: *No organization*. **Create**.
4. Make sure the new project is selected at the top.

## 2. Enable the APIs

1. Menu ☰ → **APIs & Services** → **Library**.
2. Search for **Google Health API** and click **Enable**.
3. Back in the Library, search for **Google Sheets API** and click **Enable** (needed for the Sheet).

## 3. Configure the consent screen

1. Menu ☰ → **APIs & Services** → **Credentials** → **+ Create credentials** → **OAuth client ID**.
2. Click **Configure consent screen** (or **Get started**, if it says
   "Google Auth Platform not configured yet").
3. Fill in the four sections:
   1. *App information*: name (`health-tracker`) and your support email.
   2. *Audience*: **External**.
   3. *Contact information*: your email.
   4. Accept the Google API Services User Data Policy → **Create**.

## 4. Add the permissions (scopes)

1. In the left menu: **Data access** → **Add or remove scopes**.
2. At the bottom, under **Manually add scopes**, paste these four (one per line),
   click **Add to table**, then **Update** → **Save**:

   ```text
   https://www.googleapis.com/auth/googlehealth.sleep.readonly
   https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly
   https://www.googleapis.com/auth/googlehealth.health_metrics_and_measurements.readonly
   https://www.googleapis.com/auth/drive.file
   ```

The three Google Health scopes are read-only: the script cannot change or delete your
data. `drive.file` lets the app see **only the files it creates** (the Sheet), not the
rest of your Drive.

## 5. Add yourself as a test user

1. In the left menu: **Audience**. The publishing status is *Testing*.
2. Under **Test users** → **+ Add users** → enter your Google email → **Save**.

## 6. Create the OAuth client and download the file

1. In the left menu: **Clients** → **+ Create client**.
2. Application type: **Desktop app**. Name: `health-tracker-cli`. **Create**.
3. Click **Download JSON**. The secret cannot be viewed again later: if you lose it,
   create a new one from the client page.
4. Save the file in the project as:

   ```text
   health-tracker/.secrets/client_secret.json
   ```

   The `.secrets/` folder is ignored by git: the file will never reach GitHub.

> **Token lifetime.** While the app is in *Testing*, Google expires the refresh token
> after **7 days** (`refresh_token_expires_in: 604799` in the response). For terminal use
> just run `login` again when needed; for the automation see [automation.md](automation.md).

## 7. First sign-ins (two)

Google **does not allow** Google Health scopes to be requested together with other scopes
(error *"scopes that cannot be requested together"*), so there are two separate sign-ins,
each with its own token:

```bash
uv run health-tracker login            # Google Health data -> .secrets/token.json
uv run health-tracker login --sheets   # Google Sheet       -> .secrets/token_sheets.json
```

Each time the browser opens:

1. pick your account;
2. if it says "Google hasn't verified this app", click **Continue**: the app is yours;
3. **tick every permission box** and confirm.

Then check that everything works:

```bash
uv run health-tracker check
uv run health-tracker fetch --days 30
uv run health-tracker summary
uv run health-tracker sync-sheet --days 45   # creates the Sheet and fills it
```

## Troubleshooting

| Error | Cause and fix |
|---|---|
| `access_denied` / "app is being tested" | You are not a test user (step 5). |
| `ACCOUNT_NOT_LINKED` | Sign in to the Google Health app on your phone with the same account (step 0). |
| `MISSING_OAUTH_SCOPE` | Not every permission was ticked at sign-in: run `login` again. |
| "refresh token is no longer valid" | 7 days have passed with the app in *Testing*: run `login` (or `login --sheets`) again. |
| `scopes that cannot be requested together` | Health and Sheet scopes requested together: use the two separate sign-ins (step 7). |
| 0 records downloaded | Open the Google Health app and pull down to sync, then try again. |
