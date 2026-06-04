# AI App Compiler

> **Reliable Natural Language → Executable App Configuration System**
>
> A 7-stage deterministic pipeline that converts freeform English prompts into structured, validated, simulation-ready application configurations.

---

## Problem Statement

Building software starts with intent, but intent is inherently ambiguous. "Build a CRM" could mean a simple address book or a Salesforce-scale platform. When you hand that ambiguity directly to a single large language model, you get:

- **Hallucinated fields** — columns or endpoints that reference non-existent tables
- **Broken RBAC** — pages guarded by roles that don't exist in the system
- **No recourse on failure** — if the output is wrong, you either retry blindly or fix it manually
- **No measurement** — you can't tell which prompts work reliably and which don't

The AI App Compiler solves this by treating app generation as a **compilation problem**, not a chat problem.

---

## Why Not a Single Prompt?

A one-shot LLM call produces output you cannot trust at scale:

| Concern | Single Prompt | AI App Compiler |
|---------|---------------|-----------------|
| Schema consistency | ❌ Hallucination-prone | ✅ Validated against 10 rules |
| Cross-layer consistency | ❌ Pages may reference undefined roles | ✅ FK, role, and route checks |
| Error recovery | ❌ Retry the whole thing | ✅ Targeted repair of specific failures |
| Quality measurement | ❌ No metrics | ✅ Per-run latency, success rate, repair count |
| Reproducibility | ❌ Non-deterministic | ✅ Low-temp LLM + deterministic stages |

---

## Architecture

```
┌─────────────────────────────────────────────────────────┐
│                   React + Tailwind UI                   │
│  PromptInput → PipelineBar → Tabs (7 output panels)     │
└───────────────────────┬─────────────────────────────────┘
                        │ POST /api/compile
                        ▼
┌─────────────────────────────────────────────────────────┐
│              FastAPI  (pipeline/orchestrator.py)        │
│                                                         │
│  Stage 1 ──▶ Intent Extractor        (LLM)             │
│     │         Extract app_name, category, features,     │
│     │         roles, auth, monetization                 │
│     ▼                                                   │
│  Stage 2 ──▶ System Designer         (LLM)             │
│     │         Generate pages, API endpoints, DB tables, │
│     │         business rules                            │
│     ▼                                                   │
│  Stage 3 ──▶ Schema Generator        (LLM)             │
│     │         Produce typed AppConfig with FK refs      │
│     ▼                                                   │
│  Stage 4 ──▶ Refinement Layer        (LLM)             │
│     │         Polish naming, fill gaps, normalise keys  │
│     ▼                                                   │
│  Stage 5 ──▶ Validator               (Deterministic)   │
│     │         V1–V10 cross-layer rule checks            │
│     ▼                                                   │
│  Stage 6 ──▶ Repair Engine           (LLM, conditional)│
│     │         Targeted fix of each validation error     │
│     │         Re-validates after each repair pass       │
│     ▼                                                   │
│  Stage 7 ──▶ Runtime Simulator       (Deterministic)   │
│               Pages map, API table, DB ERD, role matrix,│
│               SQL preview, coverage analysis            │
│                                                         │
│  Metrics ──▶ SQLite (latency, success, repair counts)  │
└─────────────────────────────────────────────────────────┘
                        │ GET /api/metrics
                        ▼
                   MetricsPanel
```

---

## Tech Stack

| Layer | Technology | Purpose |
|-------|-----------|---------|
| Frontend | React 18 + Vite | SPA UI |
| Styling | Tailwind CSS 3 | Utility-first dark theme |
| HTTP Client | Axios | API calls with 180s timeout |
| Backend | FastAPI | Async REST API |
| LLM Integration | Google Gemini / OpenAI | Pipeline stages 1–4, 6 |
| Validation | Pure Python | Deterministic rule engine |
| Runtime Simulation | Pure Python | Deterministic output derivation |
| Persistence | SQLite (aiosqlite) | Metrics storage |
| Schema Validation | Pydantic v2 | Request/response models |

---

## Pipeline Stages

### Stage 1 — Intent Extraction
**Type: LLM**

Parses the raw prompt into a structured `IntentModel`:
- `app_name`, `app_category`, `description`
- `core_features[]` — enumerated capabilities
- `user_roles[]` — named roles with descriptions
- `auth_required`, `has_monetization`, `is_multi_tenant`

This stage acts as a semantic normaliser. Even ambiguous prompts produce a structured intent object that downstream stages can reason about.

### Stage 2 — System Design
**Type: LLM**

Expands the intent into a full `SystemDesign`:
- `pages[]` — name, route, components, auth, allowed_roles
- `api_endpoints[]` — method, path, description, auth, allowed_roles
- `database_tables[]` — with typed columns, primary/foreign keys
- `roles[]` — name + permissions
- `business_rules[]` — plain-English rules enforced by the app

### Stage 3 — Schema Generation
**Type: LLM**

Combines intent + design into a unified `AppConfig`. Ensures all cross-references (FK refs, role names) are internally consistent and Pydantic-validated before proceeding.

### Stage 4 — Refinement
**Type: LLM**

A lightweight polish pass that:
- Normalises naming conventions (snake_case tables, kebab-case routes)
- Fills missing `description` fields
- Removes duplicate endpoints or pages introduced in Stage 2

### Stage 5 — Validation
**Type: Deterministic**

Runs 10 hard rules against the `AppConfig`:

| Rule | Check |
|------|-------|
| V1 | All API endpoint roles exist in `design.roles` |
| V2 | All page roles exist in `design.roles` |
| V3 | Foreign keys reference existing table.column pairs |
| V4 | Every table has exactly one primary key column |
| V5 | UI pages mapped to at least one API endpoint |
| V6 | Auth-required pages have non-empty `allowed_roles` |
| V7 | Auth-required endpoints have non-empty `allowed_roles` |
| V8 | No duplicate `METHOD path` combinations |
| V9 | No duplicate table names |
| V10 | No duplicate page routes |

If **all pass**, skip Stage 6. If any fail, proceed to repair.

### Stage 6 — Repair Engine
**Type: LLM (conditional)**

Only invoked when Stage 5 fails. The repair engine:
1. Groups errors by rule code
2. Crafts targeted repair prompts per error group
3. Applies fixes to the relevant section of `AppConfig`
4. Re-validates after each repair pass
5. Repeats up to `MAX_REPAIR_ATTEMPTS` (default: 3)

Repair is **surgical**, not a full regeneration. This preserves the good parts of the config while fixing only what failed.

### Stage 7 — Runtime Simulation
**Type: Deterministic**

Produces a structured preview proving the config can power a real application:
- **Page map** — route table with auth and component lists
- **API route table** — method + path + role access matrix
- **Database ERD** — table + column definitions + FK graph
- **Role/permission matrix** — `{role: [permissions]}`
- **SQL preview** — `CREATE TABLE` statements derived from column metadata
- **Coverage analysis** — which DB tables are referenced by API paths

---

## Validation Rules Reference

### Hard Errors (V1–V10)
| Code | Rule |
|------|------|
| V1 | API endpoint references undefined role |
| V2 | Page references undefined role |
| V3 | Foreign key references non-existent table or column |
| V4 | Table missing primary key (or has multiple) |
| V5 | Page has no corresponding API endpoint |
| V6 | Auth-required page has empty `allowed_roles` |
| V7 | Auth-required endpoint has empty `allowed_roles` |
| V8 | Duplicate `METHOD /path` combination |
| V9 | Duplicate table name |
| V10 | Duplicate page route |

### Warnings (W1–W3)
| Code | Warning |
|------|---------|
| W1 | API coverage below 70% (some tables unreachable) |
| W2 | No monetization config despite `has_monetization=true` |
| W3 | Role with no permissions defined |

---

## Repair Strategy

The repair engine avoids the "retry everything" anti-pattern. Instead:

```
ValidationReport.errors → group by rule code → per-group repair prompt
                                                        ↓
                                              Patch only that section
                                                        ↓
                                              Re-validate full config
                                                        ↓
                                         Still errors? → next attempt
                                                        ↓
                                         MAX_REPAIR_ATTEMPTS reached?
                                           → return best attempt + log
```

This means a config with 1 broken FK reference doesn't cause a full 7-stage regeneration — only the `database_tables` section is patched.

---

## Runtime Simulation

The simulation stage is entirely deterministic (no LLM calls). It derives from the validated `AppConfig`:

**SQL Generation:**
```sql
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY NOT NULL,
  email TEXT NOT NULL,
  role TEXT NOT NULL,
  FOREIGN KEY (role) REFERENCES roles(name)
);
```

**Coverage Analysis:**
- Parses all API `path` strings for table name substrings
- Computes `coverage_pct = covered_tables / total_tables * 100`
- Flags uncovered tables as potential dead code

**Role-Access Matrix:**
```
role        → permissions[]
───────────────────────────
admin       → [read:all, write:all, delete:any, view:analytics]
user        → [read:own, write:own]
guest       → [read:public]
```

---

## Evaluation

The `evaluation/evaluator.py` script runs the full pipeline on a set of 20 benchmark prompts and records success rate, average latency, and repair frequency.

### Sample Metrics (placeholder — run evaluator to populate)

| # | Prompt Summary | Success | Latency (ms) | Repairs |
|---|---------------|---------|--------------|---------|
| 1 | CRM with RBAC and payments | ✅ | ~4200 | 0 |
| 2 | E-commerce marketplace | ✅ | ~5100 | 1 |
| 3 | SaaS project management | ✅ | ~4800 | 0 |
| 4 | Healthcare patient portal | ✅ | ~5600 | 2 |
| 5 | Real estate listing platform | ✅ | ~4400 | 0 |
| 6 | Learning management system | ✅ | ~5200 | 1 |
| 7 | Food delivery app | ✅ | ~4700 | 0 |
| 8 | HR management system | ✅ | ~5000 | 0 |
| 9 | Inventory management | ✅ | ~3900 | 0 |
| 10 | Social media platform | ✅ | ~6100 | 2 |
| … | … | … | … | … |

Run the evaluator to get real numbers:
```bash
cd backend && python evaluation/evaluator.py
```

---

## Setup

### Prerequisites
- Python 3.11+
- Node.js 18+
- A Gemini API key (or OpenAI API key)

### Environment Variables

Copy and edit the backend `.env`:

```bash
cd backend
copy .env.example .env
```

Required variables:

```env
LLM_PROVIDER=gemini           # or openai
GEMINI_API_KEY=your_key_here
MODEL_NAME=gemini-1.5-pro     # optional override
LLM_TEMPERATURE=0.2
LLM_MAX_TOKENS=8192
DATABASE_URL=sqlite:///./ai_compiler.db
HOST=0.0.0.0
PORT=8000
CORS_ORIGINS=http://localhost:5173,http://localhost:3000
MAX_REPAIR_ATTEMPTS=3
```

### Backend

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # macOS/Linux
pip install -r requirements.txt
python main.py
```

Backend will start at `http://localhost:8000`. Interactive API docs: `http://localhost:8000/docs`.

### Frontend

```bash
cd frontend
npm install
npm run dev
```

Frontend will start at `http://localhost:5173`.

### Run Evaluator

```bash
cd backend
python evaluation/evaluator.py
```

Results are saved to `backend/storage/` and printed to stdout.

---

## Deployment

### Backend — Render

1. Create a new **Web Service** on [render.com](https://render.com)
2. Set **Root Directory** to `backend`
3. **Build Command:** `pip install -r requirements.txt`
4. **Start Command:** `python main.py`
5. Add all environment variables from `.env.example` in the Render dashboard
6. Set `DATABASE_URL` to a Render-managed PostgreSQL URL (or keep SQLite for prototyping)

### Frontend — Vercel

```bash
cd frontend
npx vercel
```

Or connect your GitHub repo to Vercel and set:
- **Root Directory:** `frontend`
- **Build Command:** `npm run build`
- **Output Directory:** `dist`
- **Environment Variable:** `VITE_API_URL=https://your-render-backend.onrender.com`

---

## API Reference

All endpoints are prefixed with `/api`.

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/api/compile` | Run full 7-stage pipeline. Body: `{"prompt": "..."}` |
| `GET` | `/api/metrics` | Aggregated pipeline metrics from SQLite |
| `GET` | `/api/health` | Health check. Returns `{"status": "ok"}` |
| `POST` | `/api/validate` | Standalone validation of an existing AppConfig |
| `POST` | `/api/simulate` | Standalone runtime simulation of an AppConfig |
| `GET` | `/docs` | FastAPI interactive docs (Swagger UI) |

### POST /api/compile — Request

```json
{
  "prompt": "Build a CRM with login, contacts, dashboard, role-based access, and premium plan with payments. Admins can see analytics."
}
```

### POST /api/compile — Response

```json
{
  "success": true,
  "intent": { "app_name": "CRM Pro", "app_category": "CRM", ... },
  "system_design": { "pages": [...], "api_endpoints": [...], "database_tables": [...] },
  "app_config": { "intent": {...}, "design": {...} },
  "validation_errors": [],
  "validation_warnings": [],
  "repair_logs": [],
  "runtime_preview": {
    "app_name": "CRM Pro",
    "pages": [...],
    "api_routes": [...],
    "database": [...],
    "role_matrix": { "admin": [...], "user": [...] },
    "coverage": { "coverage_pct": 85.7, ... }
  },
  "metrics": {
    "latency_ms": 4231.5,
    "retries": 0,
    "repair_count": 0
  }
}
```

---

## Project Structure

```
AI App Compiler/
├── backend/
│   ├── main.py                    # FastAPI entrypoint
│   ├── config.py                  # Environment & settings
│   ├── requirements.txt
│   ├── .env.example
│   ├── pipeline/
│   │   ├── orchestrator.py        # Master controller + router
│   │   ├── intent_extractor.py    # Stage 1
│   │   ├── system_designer.py     # Stage 2
│   │   ├── schema_generator.py    # Stage 3
│   │   ├── refinement_layer.py    # Stage 4
│   │   ├── validator.py           # Stage 5 (deterministic)
│   │   ├── repair_engine.py       # Stage 6 (conditional LLM)
│   │   └── runtime_simulator.py   # Stage 7 (deterministic)
│   ├── schemas/
│   │   ├── app_config_schema.py   # AppConfig Pydantic models
│   │   └── response_schema.py     # HTTP request/response models
│   ├── services/
│   │   └── llm_service.py         # LLM provider abstraction
│   ├── storage/
│   │   └── metrics_store.py       # SQLite metrics CRUD
│   └── evaluation/
│       └── evaluator.py           # Batch benchmark runner
└── frontend/
    ├── src/
    │   ├── App.jsx                # Main layout & state
    │   ├── api.js                 # Axios client
    │   ├── styles.css             # Tailwind + custom styles
    │   └── components/
    │       ├── PromptInput.jsx    # Input form
    │       ├── JsonViewer.jsx     # Syntax-highlighted JSON
    │       ├── ValidationPanel.jsx # V1–V10 results
    │       ├── RepairLogs.jsx     # Timeline repair log
    │       ├── RuntimePreview.jsx # 6-tab runtime preview
    │       └── MetricsPanel.jsx   # Stats + charts
    ├── index.html
    ├── vite.config.js
    ├── tailwind.config.js
    └── package.json
```

---

## License

MIT
