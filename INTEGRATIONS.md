# KASH integrations: Outlook mailbox sync, Outlook button, Teams button, automatic mode

All three channels call the same **ingest API** (`python run_api.py`), which runs next to the Streamlit app.
Nothing changes the plan by itself: every item becomes a proposal in **Review changes**.

```
Outlook mailbox (Graph)─┐
Outlook "Send to KASH" ─┤
Teams   "Send to KASH" ─┼─► KASH ingest API ─► transcribe audio · archive · analyse ─► proposal ─► human review
inbox_drop/ (automatic)─┘   (https://localhost:3000)
```

## Outlook mailbox sync (Microsoft Graph) - fully automatic

KASH reads new emails from a mailbox folder by itself (read-only) and turns each one into a proposal.
Works with work/school Microsoft 365 accounts and personal outlook.com accounts.

**One-time app registration (about 5 minutes, free):**
1. https://entra.microsoft.com → **Applications → App registrations → New registration**.
   Name: `KASH Planner`. Supported account types: *Accounts in any organizational directory and personal
   Microsoft accounts* (or only your organisation). No redirect URI needed. **Register**.
2. **Authentication** → *Advanced settings* → **Allow public client flows = Yes** → Save.
3. **API permissions** → Add a permission → Microsoft Graph → *Delegated* → **Mail.Read** → Add.
   (Company tenants may need an admin to click *Grant admin consent*.)
4. Copy the **Application (client) ID** into `.env`:
   ```
   MS_CLIENT_ID=<application id>
   MS_TENANT_ID=            # empty = "common" (any account); or your tenant id to restrict it
   OUTLOOK_FOLDER=inbox     # or another folder
   OUTLOOK_SUBJECT_TAG=     # e.g. [KASH] to only read emails tagged in the subject
   OUTLOOK_AUTO_SYNC=true   # poll automatically while python run_api.py runs
   OUTLOOK_POLL_SECONDS=120
   ```

**Connect:** restart the app → **Inbox / Import → Microsoft 365 → Connect Outlook** → enter the code shown on
microsoft.com/devicelogin → **I've signed in**. Then **Fetch new emails now**, or leave `python run_api.py` running
for automatic sync. Each email is processed once; attachments (PDF, Word, Excel Gantt, voice messages) are
read too. The sign-in token is stored locally in `data/msal_cache.json` (git-ignored).

From the command line: `python -m core.outlook_graph` (signs in if needed, then syncs once).

## 0. One-time setup (Git Bash, in the KASH folder, venv active)

```bash
pip install -r requirements.txt          # adds fastapi, uvicorn, pyjwt
python -m scripts.make_dev_cert          # HTTPS certificate for https://localhost
certutil -user -addstore Root "$USERPROFILE/.office-addin-dev-certs/ca.crt"   # click Yes in the dialog
```

## 1. Start the integration service (second terminal)

```bash
python run_api.py
```
It prints the address (https://localhost:3000) and the **API token**. Keep this terminal open.
The Streamlit app keeps running in the first terminal. The token is also shown in KASH → Settings.

## 2. Outlook button (manual mode)

Works in Outlook on the web and the new Outlook for Windows, with any account that allows custom add-ins
(a personal outlook.com account works for the demo; company accounts may need IT approval).

1. Open https://localhost:3000/addin/taskpane.html once in the browser - it must load without a certificate warning.
2. Outlook on the web → open any email → **⋯ (More actions) → Get Add-ins** → **My add-ins** →
   **Add a custom add-in → Add from file** → choose `addins/outlook/manifest.xml`.
   (Direct link: https://aka.ms/olksideload)
3. Open an email → **⋯ → KASH → Send to KASH**. In the panel, open *Connection settings* once and paste the API token.
4. Choose the operation (Analyse / SAL notes / Transcribe voice message / Archive) → **Send**.
5. In KASH → **Review changes** the proposal is waiting.

Attachments up to 25 MB are sent; voice messages (mp3, m4a, wav, ogg, webm…) are transcribed with OpenAI.

## 3. Teams button (message action)

Teams message actions are delivered through a bot, so this needs (from an Azure / Teams admin, or a
Microsoft 365 developer tenant):

1. **Bot registration** - Teams Developer Portal (https://dev.teams.microsoft.com) → Tools → Bot management → New bot,
   or an Azure Bot resource. Copy the **bot (app) id** into `.env` as `MS_BOT_APP_ID=`.
2. **Public HTTPS address** for the bot endpoint - e.g. VS Code port forwarding / dev tunnel on port 3000
   (public), then set the bot's messaging endpoint to `https://<tunnel>/api/teams/messages`.
3. Build the app package: `python -m scripts.make_teams_package` → `addins/teams/kash-teams.zip`.
4. Teams → **Apps → Manage your apps → Upload an app → Upload a custom app** → choose the zip
   (needs "custom app upload" allowed by the Teams admin).
5. On any message: **⋯ → More actions → Send to KASH** → choose the operation → Send.

The endpoint verifies the Bot Framework token (signature, audience = your bot id). Files attached to Teams
messages are listed but not downloaded in this version.

## 4. Automatic mode (voice messages, no clicks)

While `run_api.py` runs, the folder **`inbox_drop/`** is checked every 5 seconds:

- every **email (.eml) with a voice/audio attachment** and every **audio file** is acquired, transcribed,
  archived (`data/archive/source_xxxxx/`) and turned into a proposal;
- emails without audio are moved to `inbox_drop/skipped/` (set `WATCH_ALL_EMAILS=true` to process all);
- processed files move to `inbox_drop/processed/`, errors to `inbox_drop/failed/`;
- the same email is never processed twice (Message-ID).

Demo: in Outlook on the web open an email with a voice message → **⋯ → Download** (saves `.eml`) → drop it
into `inbox_drop/`.

**Production version** (needs Microsoft Graph, Entra app registration + admin consent `Mail.Read`): replace
the folder trigger with a Graph change-notification subscription on the mailbox (or a Power Automate flow
"When a new email arrives" → HTTP POST to `/api/ingest`). The processing code stays the same.

## API (for scripts / Power Automate)

`POST /api/ingest` with header `X-KASH-Token: <token>` and JSON:
```json
{"operation": "analyze", "channel": "outlook", "subject": "...", "sender": "...", "body": "...",
 "external_id": "<message-id>", "attachments": [{"name": "vocale.m4a", "content_base64": "...", "content_type": "audio/mp4"}]}
```
Operations: `analyze`, `sal`, `transcribe`, `archive`. Interactive docs: https://localhost:3000/docs

## Docker notes

`docker compose up --build` starts the app (port 8501) and the API (port 3000) from one image. For HTTPS (needed by
the Outlook add-in) run `python -m scripts.make_dev_cert` and copy `localhost.crt` / `localhost.key` from
`~/.office-addin-dev-certs` into `certs/`. The database, the archive and the Outlook sign-in live in Docker
volumes (`docker compose down -v` deletes them). The image never contains `.env`, keys or certificates.
