# health-tracker

Tracker personale di **sonno e allenamenti** che ogni mattina, da solo:

1. scarica i dati del mio Fitbit dalla nuova [Google Health API](https://developers.google.com/health)
   (l'erede della Fitbit Web API, spenta il 2 novembre 2026);
2. calcola numeri e abitudini della giornata;
3. **spunta le abitudini in un habit tracker su Notion** (comodo dal telefono);
4. aggiorna un **foglio Google** con una riga per giorno, l'archivio per analisi e grafici.

```mermaid
flowchart LR
    F[Fitbit Air] -->|sync telefono| G[Cloud Google Health]
    G -->|Google Health API| A[GitHub Action<br/>ogni mattina]
    A --> D[Calcolo giornaliero<br/>abitudini + punteggio sonno]
    D --> N[Notion<br/>habit tracker]
    D --> S[Foglio Google<br/>una riga per giorno]
```

## Cosa calcola

| | Regola | Dove |
|---|---|---|
| **Sonno ≥ 7h30** | minuti dormiti nella notte principale | Notion + foglio |
| **A letto entro 01:00** | ora di addormentamento | Notion + foglio |
| **Sveglia regolare** | entro ±30 min dalla mediana degli ultimi 14 giorni | Notion + foglio |
| **Attività fisica** | rugby, corsa, nuoto, calcio: nella giornata ≥ 30 min **oppure** ≥ 20 min in zona cardio | Notion + foglio |
| **Palestra** | allenamenti di forza, stessa soglia | Notion + foglio |
| Addormentamento regolare | entro ±45 min dalla mediana | foglio |
| Punteggio sonno | modello nostro, tarato su quello dell'app Fitbit (vedi sotto) | foglio |
| Numeri | orari, fasi, risvegli, irrequietezza, FC a riposo, HRV, minuti in zona, camminate | foglio |

Le soglie sono tutte in un unico punto (`Rules` in `daily.py`). Le camminate vengono
salvate ma non contano mai come allenamento. Le sessioni della stessa categoria si
sommano nella giornata, perché il Fitbit spezza spesso un allenamento in più pezzi.

### Il punteggio del sonno

Il punteggio dell'app Fitbit **non è disponibile nella API**. `sleepscore.py` ne
ricostruisce la struttura con quattro componenti calcolati dalle fasi minuto per minuto:
durata, profondo + REM, irrequietezza (micro-risvegli) e continuità (risvegli oltre i 5
minuti). Il comando `calibrate` ne stima i pesi con i minimi quadrati non negativi, a
partire dai punteggi letti a mano dall'app.

Su 13 notti l'errore medio è di **1,1 punti** sui dati di taratura e di **2,1 punti** su
notti mai viste (validazione *leave-one-out*), contro i 9,8 della prima versione.

### Scoperte lungo la strada

- Il Fitbit non misura quando vai a letto, solo quando ti addormenti ("minuti per
  addormentarsi" vale sempre 0), quindi l'efficienza del sonno è sempre tra 93 e 99%: è
  stata tolta dalle abitudini.
- Il riconoscimento automatico degli allenamenti a volte sbaglia (sci registrato come
  rugby, stress in aeroporto come allenamento). Le correzioni si fanno nell'app Google
  Health: ogni esecuzione riscarica gli ultimi giorni, quindi arrivano da sole su Notion
  e sul foglio.
- I permessi Google Health non si possono chiedere insieme ad altri permessi Google:
  servono due accessi separati, uno per i dati sanitari e uno per il foglio.

## Privacy e sicurezza

- **Nessun dato sanitario nel repository.** L'Action scarica gli ultimi 30 giorni,
  aggiorna Notion e foglio e poi la macchina viene distrutta. I log contengono solo
  conteggi, mai date o valori.
- Permessi minimi: Google Health in **sola lettura** (niente GPS); Drive limitato ai
  **soli file creati dall'app**; Notion con accesso solo alla pagina dell'habit tracker,
  in lettura e aggiornamento.
- Chiavi e token stanno in `.secrets/` in locale (esclusa da git) e nei GitHub Secrets
  per l'automazione.
- I test usano solo dati sintetici: la CI non vede mai né chiavi né dati reali.

## Uso

Serve [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run health-tracker login            # dati Google Health (una volta)
uv run health-tracker login --sheets   # foglio Google (una volta)

uv run health-tracker fetch --days 30  # scarica i dati in data/raw/
uv run health-tracker days             # tabella giorno per giorno con le abitudini
uv run health-tracker sync-notion      # spunta le abitudini su Notion
uv run health-tracker sync-sheet       # aggiorna il foglio Google
uv run health-tracker run              # tutto insieme, come fa l'automazione
```

Altri comandi: `check` (account collegato), `summary` (notti e allenamenti),
`calibrate [--save]` (taratura del punteggio sonno), `secrets` (valori per i GitHub Secrets).

Guide:
- [Configurare Google Cloud](docs/setup-google-cloud.md)
- [Collegare Notion](docs/notion.md)
- [Automazione con GitHub Actions](docs/automazione.md)

## Struttura

```text
src/health_tracker/
├── auth.py        # OAuth Google: due accessi separati (salute / foglio)
├── client.py      # Google Health API: filtri, paginazione, retry con backoff
├── storage.py     # dati grezzi in JSON, uno per tipo e giorno, scritture idempotenti
├── daily.py       # una riga per giorno: numeri, abitudini, allenamenti per categoria
├── sleepscore.py  # punteggio sonno e sua taratura (minimi quadrati non negativi)
├── notion.py      # aggiorna solo le caselle che cambiano
├── sheets.py      # foglio Google: unione per data, riscrittura ordinata
├── summary.py     # tabelle leggibili da terminale
├── timeutil.py    # orari locali dagli offset di fuso (anche in viaggio)
└── cli.py         # comandi
```

```bash
uv run pytest        # 70+ test su dati sintetici
uv run ruff check .  # lint
```

## Roadmap

- [x] Download da Google Health API, abitudini giornaliere, punteggio sonno tarato
- [x] Notion e foglio Google
- [x] Automazione giornaliera con GitHub Actions
- [ ] Giornate Notion create in automatico
- [ ] Resoconto settimanale (weekend contro giorni feriali, FC a riposo, HRV, camminate)
- [ ] Report settimanale scritto da un modello AI, a partire dai soli riepiloghi

## Licenza

MIT
