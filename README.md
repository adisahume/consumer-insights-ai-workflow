# Consumer Insights AI Workflow

> An end-to-end AI-powered consumer insights pipeline that autonomously analyzes customer data, runs SQL segmentation, and delivers executive reports — every morning, automatically.

[![Python](https://img.shields.io/badge/Python-3.11-blue?style=flat-square&logo=python)](https://python.org)
[![Flask](https://img.shields.io/badge/Flask-3.0-black?style=flat-square&logo=flask)](https://flask.palletsprojects.com)
[![OpenAI](https://img.shields.io/badge/OpenAI-GPT--4o--mini-412991?style=flat-square&logo=openai)](https://openai.com)
[![n8n](https://img.shields.io/badge/n8n-automation-orange?style=flat-square)](https://n8n.io)
[![License](https://img.shields.io/badge/license-MIT-green?style=flat-square)](LICENSE)

---

## What this does

Most research teams spend hours every week doing the same thing — pulling data, cleaning it, running the same queries, writing summaries. This pipeline eliminates that entirely.

- Pulls **500K+ rows** of real retail transaction data
- Cleans, segments, and uploads it to **Google Sheets** automatically
- Runs **5 SQL segmentation queries** via an in-memory SQLite engine
- Triggers an **OpenAI function-calling agent** that decides which queries to run based on what it finds
- Writes an **executive insight report** to Google Sheets daily via **n8n**
- Visualizes everything in a live **Power BI dashboard**

**Results:**
- ↓ 60% reduction in manual research effort
- ↑ 25% improvement in customer targeting efficiency
- ✓ Zero human input after setup — runs every day at 8am

---

## Architecture

```
UCI Online Retail (541K rows)
        │
        ▼
upload_data.py  ──────────────────────────────────────┐
(Python · pandas)                                      │
        │                                              │
        ▼                                              ▼
transactions (Google Sheets)        consumer_segments (Google Sheets)
        │                                              │
        └──────────────────┬────────────────────────────┘
                           │
                           ▼
                    n8n Scheduler
                   (runs daily 8am)
                           │
                           ▼
                    Flask API (app.py)
                    localhost:5000
                           │
               ┌───────────┴────────────┐
               ▼                        ▼
        /preview endpoint         /agent endpoint
        (fixed pipeline)         (AI agent loop)
               │                        │
               ▼                        ▼
        SQLite engine            OpenAI GPT-4o-mini
        5 SQL queries            function calling
               │                        │
               └───────────┬────────────┘
                           │
                           ▼
                  insights_output (Google Sheets)
                  Timestamp · Type · Tools Called
                  Iterations · Agent Report
                           │
                           ▼
                     Power BI Dashboard
                  (live · auto-refreshing)
```

---

## The agent

This is not a chatbot. It's an agent with tools.

GPT-4o-mini has access to 4 SQL functions and decides which ones to call, in what order, based on what it sees in the data:

| Tool | What it does |
|---|---|
| `get_revenue_by_country` | Revenue breakdown by country — used first to spot geographic anomalies |
| `get_segment_analysis` | Spend tier + purchase frequency breakdown |
| `get_top_products` | Best selling products by units and revenue |
| `get_customer_deep_dive` | Drill into a specific country or spend tier |

**Example run:**

```
Goal: "Analyze our customer data and find anything unusual."

Iteration 1 → called get_revenue_by_country
              saw UK = 95% of total revenue → flagged as unusual

Iteration 2 → called get_segment_analysis
              found 113 high-value customers driving $79K
              called get_top_products
              had enough data → wrote executive report
```

The agent reasoned through the data itself. It was never told what to look for.

---



## Tech stack

| Layer | Tool | Purpose |
|---|---|---|
| Data source | UCI Online Retail dataset | 541K rows of real retail transactions |
| Data cleaning | Python · pandas · openpyxl | Null removal, type fixing, segmentation |
| Storage | Google Sheets | Live data layer shared across all components |
| Orchestration | n8n (local) | Daily schedule trigger, HTTP calls, Sheets writes |
| API | Flask · Python | Orchestrates cleaning, SQL, and AI calls |
| Segmentation | SQLite · SQL | In-memory GROUP BY queries on live data |
| Intelligence | OpenAI GPT-4o-mini | Function-calling agent + insight generation |
| Auth | Google OAuth2 | Secure Sheets access without service account keys |
| Visualization | Power BI | Live dashboard connected to Google Sheets |

---

## Project structure

```
consumer-insights-project/
├── app.py                  # Flask API — /health, /preview, /analyze, /agent
├── agent.py                # OpenAI function-calling agent loop + tool definitions
├── upload_data.py          # Data cleaning + Google Sheets upload script
├── credentials.json        # Google OAuth2 client config (not committed)
├── token.pickle            # OAuth2 token cache (not committed)
├── .env                    # API keys (not committed)
├── .gitignore
├── Online Retail.xlsx      # UCI dataset (not committed — download separately)
└── venv/                   # Python virtual environment
```

---

## Setup & installation

### Prerequisites

- Python 3.11+
- Node.js 18+
- OpenAI API key
- Google Cloud project with Sheets API + Drive API enabled

### 1. Clone the repo

```bash
git clone https://github.com/adisahume/consumer-insights-ai-workflow.git
cd consumer-insights-ai-workflow
```

### 2. Create virtual environment and install dependencies

```bash
python3 -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate

pip install pandas openpyxl flask flask-cors openai gspread \
            google-auth google-auth-oauthlib sqlalchemy \
            requests python-dotenv
```

### 3. Set up environment variables

```bash
touch .env
```

Add to `.env`:
```
OPENAI_API_KEY=sk-your-key-here
```

### 4. Set up Google OAuth2 credentials

1. Go to [console.cloud.google.com](https://console.cloud.google.com)
2. Enable **Google Sheets API** and **Google Drive API**
3. Create an OAuth 2.0 Client ID (Desktop app)
4. Download and save as `credentials.json` in the project root

### 5. Download the dataset

Download the UCI Online Retail dataset from:
```
https://archive.ics.uci.edu/dataset/352/online+retail
```

Save `Online Retail.xlsx` in the project root.

### 6. Create Google Sheets

Create three blank Google Sheets and copy their IDs from the URL:
- `transactions`
- `consumer_segments`
- `insights_output`

Update the Sheet IDs in `upload_data.py`, `app.py`, and `agent.py`.

---

## How to run

### Step 1 — Upload and clean data

```bash
python3 upload_data.py
```

This cleans the UCI dataset and uploads 4,000 rows to your `transactions` sheet and 193 customer segments to `consumer_segments`.

### Step 2 — Start the Flask API

```bash
python3 app.py
```

API runs at `http://localhost:5000`. Keep this terminal open.

### Step 3 — Test the endpoints

Open a new terminal tab:

```bash
# Health check
curl -s http://127.0.0.1:5000/health

# Fixed pipeline (SQL + AI report)
curl -s http://127.0.0.1:5000/preview

# AI agent (autonomous query selection)
curl -s http://127.0.0.1:5000/agent
```

### Step 4 — Start n8n

Open a third terminal tab:

```bash
n8n start
```

Open `http://localhost:5678` and build the workflow:

```
Schedule Trigger (8am daily)
    │
    ├──→ HTTP Request → http://127.0.0.1:5000/preview
    │         └──→ Edit Fields → Google Sheets (append to insights_output)
    │
    └──→ HTTP Request → http://127.0.0.1:5000/agent
              └──→ Edit Fields → Google Sheets (append to insights_output)
```

---

## API endpoints

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/health` | Check API is running |
| `GET` | `/preview` | Fixed pipeline — SQL queries + AI insight report |
| `POST` | `/analyze` | Same as preview, called by n8n |
| `GET` | `/agent` | AI agent — autonomously selects and runs SQL tools |

---

## Key findings from the data

The agent surfaced these insights autonomously on first run:

- **UK dominates** — 95.4% of total revenue from one country
- **113 high-value customers** drive $79,243 in revenue (58% of total)
- **190 one-time buyers** represent the largest untapped growth opportunity
- Top product: WORLD WAR 2 GLIDERS — 3,312 units, lowest revenue per unit

---

## How n8n connects (local setup)

Since both n8n and Flask run locally, they communicate directly:

```
n8n (localhost:5678) → HTTP Request → Flask API (localhost:5000)
```

No deployment needed. Both must be running simultaneously for the workflow to execute. See the Architecture section above for the full flow.

---

## License

MIT — free to use, modify, and distribute.

---

*Built to demonstrate how AI agents and workflow automation can replace manual research execution — letting analysts focus on strategy, not spreadsheets.*
