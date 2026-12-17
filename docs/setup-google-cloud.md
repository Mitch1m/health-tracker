# Configurare Google Cloud (una volta sola, circa 10 minuti)

Per leggere i tuoi dati serve una "app" registrata su Google Cloud. Non si sviluppa niente:
è solo una scheda che dice a Google *"questo script, a nome mio, può leggere sonno e
allenamenti"*. Ogni persona che usa questo progetto crea la propria.

È tutto gratuito: non serve inserire una carta di credito.

## 0. Prerequisito: l'app Google Health sul telefono

Il tuo Fitbit deve sincronizzarsi con l'app **Google Health** (App Store / Play Store),
con lo **stesso account Google** che userai qui sotto. Se l'account non è collegato, l'API
risponde con l'errore `ACCOUNT_NOT_LINKED`.

## 1. Crea un progetto

1. Vai su <https://console.cloud.google.com> e accedi.
2. In alto clicca sul selettore dei progetti, poi **Nuovo progetto**.
3. Nome: per esempio `health-tracker`. Organizzazione: *Nessuna organizzazione*. **Crea**.
4. Assicurati che il nuovo progetto sia selezionato in alto.

## 2. Abilita le API

1. Menu ☰ → **API e servizi** → **Libreria**.
2. Cerca **Google Health API** e clicca **Abilita**.
3. Torna alla Libreria, cerca **Google Sheets API** e clicca **Abilita** (serve per il foglio).

## 3. Configura la schermata di consenso

1. Menu ☰ → **API e servizi** → **Credenziali** → **+ Crea credenziali** → **ID client OAuth**.
2. Clicca **Configura schermata di consenso** (o **Inizia**, se compare
   "Google Auth Platform non ancora configurato").
3. Compila le quattro sezioni:
   1. *Informazioni sull'app*: nome (`health-tracker`) e la tua email di assistenza.
   2. *Pubblico*: **Esterno**.
   3. *Informazioni di contatto*: la tua email.
   4. Accetta le norme sui dati utente dei servizi API di Google → **Crea**.

## 4. Aggiungi i permessi (scope)

1. Nel menu a sinistra: **Accesso ai dati** → **Aggiungi o rimuovi ambiti**.
2. In fondo, in **Aggiungi ambiti manualmente**, incolla questi quattro (uno per riga),
   clicca **Aggiungi alla tabella**, poi **Aggiorna** → **Salva**:

   ```text
   https://www.googleapis.com/auth/googlehealth.sleep.readonly
   https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly
   https://www.googleapis.com/auth/googlehealth.health_metrics_and_measurements.readonly
   https://www.googleapis.com/auth/drive.file
   ```

I tre permessi Google Health sono in sola lettura: lo script non può modificare né
cancellare i tuoi dati. `drive.file` permette all'app di vedere **solo i file che crea
lei** (il foglio), non il resto del tuo Drive.

## 5. Aggiungiti come utente di test

1. Nel menu a sinistra: **Pubblico**. Lo stato di pubblicazione è *In test*.
2. In **Utenti di test** → **+ Add users** → inserisci la tua email Google → **Salva**.

## 6. Crea il client OAuth e scarica il file

1. Nel menu a sinistra: **Client** → **+ Crea client**.
2. Tipo di applicazione: **App desktop**. Nome: `health-tracker-cli`. **Crea**.
3. Clicca **Scarica JSON**. Il secret non si può più rivedere dopo: se lo perdi, ne generi
   un altro dalla pagina del client.
4. Salva il file nel progetto come:

   ```text
   health-tracker/.secrets/client_secret.json
   ```

   La cartella `.secrets/` è esclusa da git: il file non finirà mai su GitHub.

> **Nota sulla durata dei token.** Finché l'app è *In test*, Google fa scadere il refresh
> token dopo **7 giorni** (`refresh_token_expires_in: 604799` nella risposta). Per l'uso da
> terminale basta rifare `login` quando serve; per l'automazione vedi
> [automazione.md](automazione.md).

## 7. Primi accessi (due)

Google **non permette** di chiedere i permessi Google Health insieme ad altri permessi
(errore *"scopes that cannot be requested together"*), quindi ci sono due accessi separati,
ognuno con il suo token:

```bash
uv run health-tracker login            # dati Google Health -> .secrets/token.json
uv run health-tracker login --sheets   # foglio Google      -> .secrets/token_sheets.json
```

Ogni volta si apre il browser:

1. scegli il tuo account;
2. se compare "Google non ha verificato questa app", clicca **Continua**: l'app è la tua;
3. **spunta tutte le caselle** dei permessi e conferma.

Poi verifica che tutto funzioni:

```bash
uv run health-tracker check
uv run health-tracker fetch --days 30
uv run health-tracker summary
uv run health-tracker sync-sheet --days 45   # crea il foglio e lo riempie
```

## Problemi frequenti

| Errore | Causa e soluzione |
|---|---|
| `access_denied` / "app in fase di test" | Non sei tra gli utenti di test (passo 5). |
| `ACCOUNT_NOT_LINKED` | Accedi all'app Google Health sul telefono con lo stesso account (passo 0). |
| `MISSING_OAUTH_SCOPE` | Al login non hai spuntato tutti i permessi: rifai `login`. |
| "refresh token non più valido" | Sono passati 7 giorni con l'app *In test*: rifai `login` (o `login --sheets`). |
| `scopes that cannot be requested together` | Stai chiedendo insieme permessi salute e foglio: usa i due login separati (passo 7). |
| 0 record scaricati | Apri l'app Google Health e trascina in basso per sincronizzare, poi riprova. |
