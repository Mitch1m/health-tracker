# Automazione con GitHub Actions

Il workflow [`daily.yml`](../.github/workflows/daily.yml) gira ogni giorno alle 11:43 UTC
(cambia l'orario nella riga `cron` per adattarlo al tuo fuso) e si può lanciare a mano da
**Actions → Daily sync → Run workflow**. Esegue:

```bash
uv run health-tracker run --quiet
```

cioè: scarica gli ultimi 30 giorni (14 da aggiornare più 14 per calcolare la regolarità),
aggiorna Notion e il foglio Google sugli ultimi 14 giorni. Con `--quiet` i log mostrano solo
conteggi, mai date o valori.

**Nessun dato sanitario viene salvato nel repository**: la macchina dell'Action viene
distrutta a fine esecuzione e l'archivio storico è il foglio Google.

## 1. Pubblica l'app Google "in produzione"

Con l'app *In test* il refresh token scade dopo 7 giorni e l'automazione si fermerebbe.

1. Google Cloud → **Google Auth Platform** → **Pubblico** → **Pubblica app** → conferma.
   Non serve chiedere la verifica: per uso personale (fino a 100 utenti) l'app funziona
   anche non verificata, con l'avviso "app non verificata" al login.
2. Rifai **entrambi** i login, così i nuovi token non hanno la scadenza dei 7 giorni:

   ```bash
   uv run health-tracker login
   uv run health-tracker login --sheets
   ```

## 2. Salva le chiavi nei GitHub Secrets

Il modo più semplice, con [GitHub CLI](https://cli.github.com/) già autenticato (`gh auth login`):

```bash
uv run health-tracker secrets --repo TUO-UTENTE/health-tracker
```

legge le chiavi da `.secrets/` e le carica una per una con `gh secret set`, senza mostrarle a
schermo. In alternativa, `uv run health-tracker secrets` (senza `--repo`) le mostra **solo sul
tuo computer** per copiarle a mano in GitHub → **Settings → Secrets and variables → Actions →
New repository secret**. Sono otto:

| Secret | Da dove viene |
|---|---|
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | `.secrets/client_secret.json` |
| `GOOGLE_REFRESH_TOKEN` | `.secrets/token.json` (accesso ai dati salute) |
| `GOOGLE_SHEETS_REFRESH_TOKEN` | `.secrets/token_sheets.json` (accesso al foglio) |
| `GOOGLE_SHEET_ID` | `.secrets/google_sheet.json` |
| `NOTION_TOKEN`, `NOTION_DATA_SOURCE_ID` | `.secrets/notion.json` |
| `SLEEP_SCORE_WEIGHTS` | pesi tarati del punteggio sonno (`calibrate --save`) |

Non incollare questi valori in chat, in issue o in file del repository.

## 3. Prova

**Actions → Daily sync → Run workflow**. In un paio di minuti il job deve finire in verde;
nel log trovi righe come `Notion: 2 giornate aggiornate, 12 già a posto.`

## Problemi frequenti

| Nel log | Soluzione |
|---|---|
| `refresh token non è più valido` | App ancora *In test*, oppure token revocato: passo 1, poi aggiorna i secret. |
| `Notion HTTP 401` | `NOTION_TOKEN` sbagliato o revocato. |
| `Notion HTTP 404` | La pagina dell'habit tracker non è condivisa con la connessione. |
| `HTTP 403 … SCOPE_INSUFFICIENT` | Hai scambiato i due refresh token: salute e foglio vanno nei loro secret. |
