# KASH: Agentic AI Project Planner

**Emails in, Gantt chart out.** KASH reads project communications (Outlook emails, Teams messages, meeting notes, voice messages, updated Excel plans), uses an AI agent to work out what changed (confirmed dates, delays, new meetings, blockers, people swapped), and proposes the update to the project plan. A project manager reviews the proposal, approves it with one click, and the Gantt chart, dashboard and audit log update automatically.

Built at the **Var Group Z!ng Hackathon (Rimini, October 2026)** for the GVM Care & Research challenge: *turn unstructured operational information into actionable project-management activities.*

![Dashboard](docs/screenshots/dashboard.png)

## The problem

In a hospital IT department, project status lives in inboxes. Vendors confirm dates by email, meetings are agreed in Teams, delays come up in progress meetings. Someone then has to open every message, work out which activity it affects and redraw the Excel Gantt chart by hand. That's slow, error-prone, and the plan is always out of date.

## What KASH does

```
Outlook mailbox (Graph) ─┐
Outlook "Send to KASH"  ─┤
Teams "Send to KASH"    ─┼─► ingest ─► AI agent ─► proposed changes ─► human review ─► validate ─► apply ─► Gantt + audit log
Watched folder / voice  ─┤   (text, PDF, Word,     (structured JSON,     (approve, edit     (dates, conflicts,
Upload / paste          ─┘    Excel, audio→text)    evidence quotes)      or reject)         stale data)
```

- **Automatic Outlook sync:** connects to a mailbox through Microsoft Graph (read-only) and processes new emails on a schedule. Each email is processed exactly once.
- **AI agent with guardrails:** OpenAI structured outputs return a strict JSON proposal. For each change it gives the task, field, new value, confidence, an evidence quote from the email, and whether it was inferred. Ambiguous messages produce questions instead of guesses. Prompt-injection attempts are ignored.
- **Human in the loop:** the AI never writes to the plan. Every change waits in *Review changes*, where the manager can tick, edit or reject it. Validation blocks end-before-start dates, invented values and stale edits.
- **Resource Gantt** in the same layout planners already use in Excel (people as rows, dashed = planned, solid = confirmed), plus an activity timeline.
- **Excel round-trip:** import the baseline Gantt workbook, compare an updated workbook against the plan (no AI needed), and export the approved plan back to Excel.
- **Voice messages** are transcribed (Whisper), archived, and analysed like any email.
- **Map & charts:** an Italy map of where the work is (on track / due soon / at risk), workload per person, and intake per channel.
- **Full audit trail:** old value, new value, who approved it, and the source message.

| Gantt (client view) | Review an AI proposal |
|---|---|
| ![Gantt](docs/screenshots/gantt.png) | ![Review](docs/screenshots/review.png) |
| **Excel update → proposals** | **Map & charts** |
| ![Excel diff](docs/screenshots/excel-update.png) | ![Map](docs/screenshots/map.png) |

## Quick start

Python 3.10+.

```bash
git clone https://github.com/<your-username>/kash-planner.git
cd kash-planner
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # optional: add OPENAI_API_KEY for real AI analysis
streamlit run app.py               # http://localhost:8501
```

**No API key? It still works.** Without a key KASH runs in *mock* mode: a rule-based analyser, so the full flow can be tried offline. The demo plan (two fictional hospital IT projects) loads on first start.

**Try it in 1 minute:** *Inbox / Import → Sample inputs* → pick `01_email_confirm_architecture.txt` → **Analyse** → *Review changes* → **Apply** → see the bar move in *Tasks & Gantt* and the entry in *History*. Then try `demo_update_10.11.xlsx` to see an updated Excel plan turned into 12 proposed changes.

### Docker

```bash
cp .env.example .env
docker compose up --build          # app: http://localhost:8501 · API: http://localhost:3000
```

### Outlook, Teams and automatic mode

```bash
python run_api.py                  # ingest API + automatic mailbox / folder watcher
```

See **[INTEGRATIONS.md](INTEGRATIONS.md)** for connecting an Outlook mailbox (Microsoft Graph, 5-minute app registration), the Outlook add-in button, the Teams message action, and the voice-message watched folder.

## Tests

```bash
python run_tests.py
```

52 offline checks across 4 suites (mock AI, temporary databases, fake Microsoft APIs): approval flow, rejection, validation, stale-edit protection, prompt injection, Excel diff, map analytics, Teams action and token checks, and Outlook Graph sync with de-duplication.

## Architecture

| Layer | Tech |
|---|---|
| UI | Streamlit, Plotly, custom HTML resource Gantt |
| AI | OpenAI (structured JSON output, Whisper transcription), offline mock fallback |
| Data | SQLAlchemy: SQLite locally, PostgreSQL/Supabase by setting `DATABASE_URL` |
| Integrations | FastAPI ingest API, Microsoft Graph (MSAL device-code login), Outlook add-in (Office.js), Teams message extension (Bot Framework JWT validation) |
| Files | openpyxl (Gantt parse / diff / export), pypdf, python-docx |
| Deploy | Docker / docker compose |

```
app.py                 Streamlit navigation
views/                 pages: dashboard, Gantt, map, inbox, received, review, history, export, settings
core/ai.py             AI agent: prompt, strict JSON schema, offline mock
core/pipeline.py       one pipeline for every channel: extract → transcribe → archive → analyse → proposal
core/outlook_graph.py  Outlook mailbox sync via Microsoft Graph
core/proposals.py      stores proposals (never touches the plan)
core/apply.py          validation + atomic apply of approved changes + audit log
core/excel_gantt.py    parser for resource-Gantt Excel workbooks
core/excel_diff.py     updated workbook vs current plan → proposed changes
core/export.py         approved plan → Excel (Gantt, activities, SAL, history)
api/                   FastAPI server (Outlook add-in, Teams, scripts / Power Automate)
addins/                Outlook add-in and Teams app manifests
data/demo_workbooks.py generates the fictional demo workbooks
samples/               demo emails, meeting notes and an updated Gantt
tests/                 offline test suites
```

**Safety rule:** the AI only writes *proposals*. Project tables change only through human approval plus validation.

## Team

Built during the hackathon by team **KASH** (4 people) at Var Group Z!ng 2026. Team lead: **Kaleab Gebremariam** ([LinkedIn](https://www.linkedin.com/in/kaleab-gebremariam-686481324/)).

All people, companies and projects in the demo data are fictional.
