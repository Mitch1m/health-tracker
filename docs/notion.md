# Connect Notion

The automation ticks five checkboxes in a Notion database that has **one page per day**.
It finds each day's page by its date property, updates **only the checkboxes that
change** and leaves habits without data alone (for example a night that was not recorded).

Other properties (work, meals, notes…) are never touched. The automatic checkboxes are:
if you tick one by hand, the next sync sets it back to what the data says. To fix a
misclassified workout, correct it in the Google Health app.

## 1. Prepare the database

The database needs a **date** property and five **checkbox** properties. Default names:

| Key | Default property name | Type |
|---|---|---|
| `date` | `Date` | Date |
| `habit_sleep_7h30` | `Slept 7h30+` | Checkbox |
| `habit_bed_before_1` | `In bed by 01:00` | Checkbox |
| `habit_regular_wake` | `Regular wake-up` | Checkbox |
| `habit_cardio` | `Cardio` | Checkbox |
| `habit_gym` | `Gym` | Checkbox |

If your properties have other names (or another language), map them in the configuration
below: there is no need to rename anything in Notion.

## 2. Create the connection

1. Open the developer portal: <https://app.notion.com/developers/connections> and create a
   new connection in your workspace.
2. **Authentication method: API token**. **Token expiration: No expiration**: with an
   expiry date the automation would stop until you renew the token.
3. In the **Configuration** tab:
   - content capabilities: only **Read content** and **Update content**;
   - **User capabilities: No user information**; no agent capabilities;
   - copy the **API token**.

## 3. Configure the project

Create `.secrets/notion.json` (the folder is ignored by git):

```json
{
  "token": "ntn_…",
  "data_source_id": "id-of-the-days-database",
  "properties": {
    "date": "My date column",
    "habit_gym": "My gym checkbox"
  }
}
```

`properties` is optional: list only the names that differ from the defaults. The data
source ID is the one of the database (Claude's Notion connector shows it as
`collection://…`). In the automation the same values come from the `NOTION_TOKEN`,
`NOTION_DATA_SOURCE_ID` and `NOTION_PROPERTIES` (JSON) environment variables.

## 4. Share the page with the connection

In Notion open the habit tracker page → **•••** menu at the top right → **Connections** →
search for your connection and confirm. Without this step Notion answers "database not
found" (HTTP 404).

## 5. Try it

```bash
uv run health-tracker sync-notion --dry-run   # shows what would change, touches nothing
uv run health-tracker sync-notion
```

Running it again right after should say "0 days updated": when nothing changes, nothing
is written.
