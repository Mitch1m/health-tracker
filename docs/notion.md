# Collegare Notion

L'automazione spunta cinque caselle nel database **Giornate** dell'habit tracker:
`Sonno ≥7h30`, `A letto entro 01:00`, `Sveglia regolare`, `Attività fisica`, `Palestra`.
Cerca la giornata per data (proprietà `Data`), aggiorna **solo le caselle che cambiano** e
lascia stare le abitudini senza dati (per esempio una notte non registrata).

Le altre colonne (lavoro, pasti, note…) non vengono mai toccate. Le caselle automatiche
invece sì: se ne spunti una a mano, la sincronizzazione successiva la rimette come dicono
i dati. Per correggere un allenamento classificato male, correggilo nell'app Google Health.

## 1. Crea la connessione

1. Apri il Developer portal: <https://app.notion.com/developers/connections> e crea una
   nuova connessione nel tuo workspace.
2. **Authentication method: API token**. **Token expiration: No expiration**: con una
   scadenza l'automazione si fermerebbe finché non rinnovi il token.
3. Nella scheda **Configuration**:
   - capacità sui contenuti: solo **Read content** e **Update content**;
   - **User capabilities: No user information**; nessuna capacità sugli agenti;
   - copia l'**API token**.

## 2. Configura il progetto

Crea `.secrets/notion.json` (la cartella è esclusa da git):

```json
{
  "token": "ntn_…",
  "data_source_id": "id-del-database-Giornate"
}
```

L'ID del data source è quello del database Giornate (con il connettore Notion di Claude
compare come `collection://…`). In automazione si usano invece le variabili
`NOTION_TOKEN` e `NOTION_DATA_SOURCE_ID`.

## 3. Condividi la pagina con la connessione

Su Notion apri la pagina dell'habit tracker → menu **•••** in alto a destra →
**Connessioni** → cerca la tua connessione e confermala. Senza questo passaggio Notion
risponde "database non trovato" (HTTP 404).

## 4. Prova

```bash
uv run health-tracker sync-notion --dry-run   # mostra cosa cambierebbe, non tocca niente
uv run health-tracker sync-notion
```

Rilanciandolo subito dopo deve dire "0 giornate aggiornate": se non cambia niente, non
scrive niente.
