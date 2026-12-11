[日本語](README.md) | English

# Kobai Agent — Procurement Approval Assistant

A full-stack web application for indirect-material procurement teams (laptops & peripherals, office furniture, tools & consumables, safety gear, etc.) that supports the end-to-end workflow from **requesting and comparing multi-format supplier quotes to checking purchasing regulations, drafting fact-verified purchase applications, and running multi-tier approvals**.

- **AI reads and drafts only**: Extracts structured values with verbatim source citations from messy, heterogeneous quotes, and drafts or revises purchase justifications with inline fact citations.
- **Deterministic code calculates and verifies**: Computes Total Cost of Acquisition (TCO), evaluates 14 purchasing regulation rules, ranks recommendations, and verifies every number, date, and supplier name in the application before submission.
- **People confirm evidence and decide**: Buyers verify highlighted citations side-by-side against original documents, choose the final supplier, and approvers review and sign off from desktop or mobile.

> **Live Demo (AWS / Amazon Lightsail)**: [https://54-252-8-95.sslip.io](https://54-252-8-95.sslip.io) (Pick any role on the login screen — demo data resets daily at 04:00 JST.)
>
> **Fictional Data & UI Language Note**: The company (*Asanagi Seimitsu Kogyo Co., Ltd.* / 朝凪精密工業株式会社), purchasing regulation, suppliers, and procurement cases are entirely fictional and unrelated to any real organization. The application UI is in Japanese; actual Japanese UI labels are included in parentheses throughout the walkthrough below for easy reference.

![End-to-end workspace flow: comparing quotes on total procurement cost, streaming an AI-drafted purchase application, verifying every number with code, and inspecting linked source facts](docs/assets/hero-workspace.gif)

---

## Table of Contents

- [Problems Solved & Evaluation Results](#problems-solved--evaluation-results)
- [Key Features & Interface](#key-features--interface)
- [Quickstart](#quickstart)
  - [Option A: One-Command Docker Compose (Fastest)](#option-a-one-command-docker-compose-fastest)
  - [Option B: Local Development Mode](#option-b-local-development-mode)
  - [Demo Accounts & Guided Walkthrough](#demo-accounts--guided-walkthrough)
- [System Architecture](#system-architecture)
- [Repository Structure](#repository-structure)
- [Core Engineering Design](#core-engineering-design)
- [Development, Testing, Evaluation & Configuration Reference](#development-testing-evaluation--configuration-reference)
- [Data, Privacy, Security & License](#data-privacy-security--license)
- [Documentation](#documentation)

---

## Problems Solved & Evaluation Results

Designed and benchmarked against four operational bottlenecks modeled on the fictional procurement department of *Asanagi Seimitsu Kogyo* (5 indirect-materials buyers, 1,320 annual purchase applications, 132 returns/year, and an estimated 80 minutes per case — see [company & domain setup](docs/domain/01_company.md)).

| Challenge | Operational Bottleneck | How Kobai Agent Solves It | Evaluation Results ([Summary](docs/eval/summary.md)) |
|---|---|---|---|
| **1. Reading Quotes** | Manually transcribing quotes across inconsistent formats (Excel, PDF, scans, e-mail, Word, CSV, web — ~12 min/case) | LLM extracts structured fields with verbatim citations; code verifies that every quote exists in the source text and that `unit_price × qty == amount`, flagging anything suspect for human review | **100/100** key fields on 100 generated quotes, **24/24** on benchmark & edge-case docs, **0 silent errors** (~3.1s & ~¥0.51/doc) |
| **2. Evaluation & Selection** | Comparing headline prices misses hidden shipping, mandatory warranties, or regulation disqualifications (81.1% of returns occur during comparison & drafting) | Deterministic code computes **Total Cost of Acquisition** (including required options, shipping, and MOQ surplus) and evaluates all 14 regulation rules to rank recommendations | **43/43** end-to-end (extraction → recommendation) on generated cases; 100% pass on golden benchmark suite |
| **3. Drafting Applications** | Writing selection and non-selection justifications takes ~20 min/case and frequently triggers approval returns | Agent streams justifications grounded exclusively in a numbered **Fact Sheet (`F1, F2, …`)**; code verifies every number, date, and supplier name against the sheet | **0** ungrounded facts slipped through; **30/31** instruction compliance & **30/31** scope preservation across 31 revisions; non-factual judgment blanks left for humans |
| **4. Preventing Incidents** | 9 documented procurement failures (hidden shipping, missing warranty, split orders, shipment date misread as arrival date, etc.) were caught only after ordering | Reproduces all 9 incident scenarios and halts violations in the rule engine and verifier prior to submission | **9/9** past incidents caught before ordering (both rule-only and from raw quote documents); **0** malformed edge-case files passed silently |

> Cost figures are estimates based on paid API list rates in [`backend/app/llm/pricing.yaml`](backend/app/llm/pricing.yaml). Built-in work-time measurement (`監査 ＞ 作業時間` / *Audit > Work Time*) records active foreground tab interaction per workflow stage (counting only intervals with activity within the last 30 seconds).

---

## Key Features & Interface

### 1. Unified Case Workspace (Comparison, Selection & Drafting)

Compares suppliers on true **Total Cost of Acquisition** rather than headline subtotal — surfacing mandatory warranty extensions, hidden shipping fees, budget caps, delivery priority, and regulation verdicts in one view. A cost-vs-delivery trade-off scatter plot and a contextual bottom action bar guide the buyer step-by-step from comparison to application submission.

![Case REQ-2026-0512 comparison workspace recommending Aoba Information Systems over an apparently cheaper quote that exceeds budget once mandatory 3-year warranty and shipping are included](docs/assets/compare-workspace.png)

### 2. Side-by-Side Quote Verification & Source Highlighting

Supports 9 quote formats: Excel (`.xlsx`), text PDF, scanned PDF, images (JPEG/PNG), Japanese & English e-mail (`.eml`), Word (`.docx`), CSV, and HTML. Clicking any extracted value highlights the exact verbatim span inside the original document alongside deterministic verification alerts (e.g., citation mismatches, shipment-date-to-arrival `+2 business days` conversion, and budget overruns).

![Quote Q-0512-02 PDF review screen showing blue highlight on the original shipment date alongside deterministic verification warnings and Total Cost of Acquisition breakdown](docs/assets/quote-review.png)

### 3. Mobile Approvals, Real-Time Notifications & Mail Loop

| Mobile Approver View (Dark Theme) | Operational & Workflow Capabilities |
|---|---|
| <img src="docs/assets/mobile-approver.png" alt="Mobile dark-mode approval screen for Procurement Manager reviewing a pending purchase application" width="280" /> | • **4-Tier Approval Routing**: Automatically assigns approvers (`T1` Procurement Manager through `T4` Executive Director) based on total cost and 30-day split-order aggregation. Approvers can inspect numbered facts and tap **Approve** (`承認する`) or **Return** (`差し戻す`) from a phone.<br>• **Interactive Scoped Revision**: Revise specific sections with presets (e.g., *"More concise"* / `簡潔に`, *"Lead with delivery rationale"* / `納期の根拠を先に`), free-form notes (including non-Japanese input translated into formal Japanese), or return comments, and accept/reject via inline diff.<br>• **Automated RFQ & Inquiry Mail Loop**: Send regulation-filtered RFQs and missing-info inquiries via e-mail; inbound quote attachments and inquiry answers are routed deterministically and ingested automatically.<br>• **Live SSE Updates & Auditability**: PostgreSQL `LISTEN/NOTIFY` → SSE push notifications and toasts, full audit log of human decisions and LLM calls, and pre-save impact previews before suspending suppliers or editing masters. |

---

## Quickstart

### Option A: One-Command Docker Compose (Fastest)

**Prerequisites**
- Docker Engine / Docker Desktop (with Docker Compose v2)

**1. Clone and launch**

```bash
git clone https://github.com/peinniku/kobai-agent.git
cd kobai-agent
docker compose up -d --build
```

On startup, the backend automatically runs Alembic migrations and seeds the demo database (shifting all dates to today while preserving Japanese business-day intervals).

**2. Open in your browser**

| Service | URL | Purpose |
|---|---|---|
| **Web Application** | http://localhost:8080 | Main UI (pick a role on the login screen) |
| **Supplier Simulator** | http://localhost:8080/simulator | Control automatic/manual supplier replies to RFQs & inquiries |
| **Mailpit (Local Inbox)** | http://localhost:8025 | Inspect all outbound/inbound demo e-mails (zero external mail sent) |

> **Works out of the box with no API key**: All seeded demo cases run end-to-end using bundled offline replays (`domain/replays/`).
>
> **To extract newly uploaded quotes with a live LLM**: Copy `.env.example` to `.env`, set `GEMINI_API_KEY`, and restart Compose. Live API calls are capped by a daily JPY budget (`KOBAI_LLM_DAILY_BUDGET_JPY=100` by default), and repeated requests are served from the PostgreSQL cache.

---

### Option B: Local Development Mode

Run the frontend and backend locally with hot reload while using Docker only for PostgreSQL 16 and Mailpit.

**Prerequisites**
- Docker (for PostgreSQL 16 and Mailpit)
- Python `>=3.13` and [uv](https://docs.astral.sh/uv/)
- Node.js `24` and `npm`

**1. Install dependencies and prepare `.env`**

```bash
# Backend
cd backend
cp .env.example .env
uv sync --frozen

# Frontend
cd ../frontend
npm ci
```

**2. Start services (in separate terminals)**

```bash
# Terminal 1: PostgreSQL (:54329) & Mailpit (:1025 / :8025)
make db

# Terminal 2: FastAPI backend (:8000, auto-runs migrations & seed)
make api

# Terminal 3: Supplier Simulator (:8100)
make sim

# Terminal 4: Vite frontend (:5173, proxies /api and /sim/api automatically)
make web
```

Once running, open the app at http://localhost:5173 and inspect the OpenAPI docs (Swagger UI) at http://localhost:8000/api/docs.

---

### Demo Accounts & Guided Walkthrough

On the login page, click any role card under **Try the Demo** (`デモで試す`) for one-click sign-in (or expand **Sign in with ID & password** / `ID とパスワードでログイン` using shared password `kobai-demo`). Session tokens are stored per browser tab in `sessionStorage`, allowing you to **keep Buyer, Approver, and Admin tabs logged in side by side**.

| Role | Representative Accounts (Login ID) | Responsibilities |
|---|---|---|
| **Buyer** (`購買担当` / `buyer`) | Haruka Mizuno (`mizuno`), Ren Kitamura (`kitamura`) | Send RFQs, review quotes, compare TCO, draft & submit applications |
| **Approver** (`決裁者` / `approver`) | Chihiro Okada (`okada` / T1), Kyosuke Ishida (`ishida` / T2), Miki Matsuura (`matsuura` / T3), Masakazu Hori (`hori` / T4) | Approve or return applications within their amount tier (mobile-ready) |
| **Requester** (`依頼者` / `requester`) | Shota Harada (`harada`) + 4 others | Track status of their own department's purchase requests |
| **Admin** (`システム管理者` / `admin`) | Kenichi Mori (`mori`) | Manage accounts, audit logs & work time, system health, and master data |

**Recommended 5-Minute Walkthrough**
1. Click **Buyer** (`購買担当` — `mizuno`) on the login screen, open **Cases** (`案件`), and select **`REQ-2026-0512`** (*14-inch Business Laptop* / `ノート PC 14 インチ（法人モデル）`).
2. Inspect the comparison table: notice how *TechnoLink* (`テクノリンク`) has the lowest base subtotal (¥2,040,000), yet is disqualified (`除外`) for exceeding the ¥2.3M budget once its mandatory 3-year onsite warranty (+¥285,000) and shipping (+¥15,000) are added, making *Aoba Information Systems* (`アオバ情報システム`) the delivery-priority recommendation.
3. Click **Draft with Aoba Information Systems** (`アオバ情報システムで下書きを作る`) in the bottom bar to watch live SSE streaming, automated code verification, and click **Expand** (`広げる`, or `⌘ .` / `Ctrl .`) plus any inline blue citation number to highlight its source in the **Evidence** (`根拠`) panel.
4. Submit the application (`調達部長に提出する`), then open a second tab as **Approver** (`決裁者` — `ishida` or `okada`) to test approval or returning with field-level comments.
5. To explore the e-mail loop, open **`REQ-2026-0541`** (RFQ dispatch) or **`REQ-2026-0525`** (missing-shipping inquiry) alongside **Demo > Supplier Simulator** (`デモ ＞ 仕入先シミュレータ`) in the sidebar (run `make demo-mail-reset` anytime to replay). See [docs/demo.md](docs/demo.md) for full 5-minute and 15-minute scripts.

**Keyboard Shortcuts**

| Shortcut | Action |
|---|---|
| `⌘ \` / `Ctrl \` | Toggle navigation sidebar |
| `⌘ .` / `Ctrl .` | Toggle expanded Application + Fact Sheet view (`広げる` / `比較と並べる`) |
| `⌘ Enter` | Submit application draft / revision instruction |
| `Esc` | Stop active streaming generation |

---

## System Architecture

![Kobai Agent System Architecture](docs/assets/architecture.svg)

### Architectural Principles: Separation of Concerns & Independent Verification

1. **No LLM in decisions**: Total Cost of Acquisition, all 14 regulation rules, supplier ranking, and approval routing live in pure deterministic functions (`backend/app/domain/rules.py`) — guaranteeing identical output for identical input.
2. **No LLM self-grading**: Verbatim citation checks, line arithmetic (`unit_price × qty`), and full application verification (every number, date, and supplier name against the Fact Sheet) are performed independently by deterministic code.
3. **Stop where facts end**: When a regulation requires human judgment not present in the data (e.g., justifying a single-quote waiver or policy exception), the agent leaves an explicit `【理由を書いてください】` placeholder rather than fabricating rationale.

### Task-Specific Model Selection

Models are evaluated on identical benchmark suites under a fixed rule: among models achieving **0 silent errors**, choose the cheaper model when within 1 percentage point of the best primary metric, and break ties by latency ([full model comparison](docs/eval/m7-models.md)).

| Task | Gemini 3.5 Flash-Lite (Default) | Gemini 3.8 Flash (Escalation) | DeepSeek Flash |
|---|---|---|---|
| **Quote Extraction** (100 generated × 2 runs + 24 benchmark/edge docs) | 100% key fields, **0** silent errors, 3.1s · ¥0.51/doc | 22/24 benchmark, 1 silent error, 17.8s · ¥1.77/doc | 100% key fields, **0** silent errors, 3.5s · ¥0.35/doc |
| **Application Revision** (31 instructions: followed / out-of-scope intact) | **30/31** · 30/31, 5.4s | 28/31 · 31/31, 15.8s | 27/31 · 31/31, 2.0s |
| **Inquiry Answer Extraction** (12 replies) | **12/12** | **12/12** | **12/12** |

---

## Repository Structure

| Path | Stack & Responsibility |
|---|---|
| [`frontend/`](frontend/) | React 19 + TypeScript + Vite 8, TanStack Router / Query, Tailwind CSS v4, Radix UI, Sonner; typed API client (`openapi-fetch`) generated directly from FastAPI OpenAPI |
| [`backend/app/domain/`](backend/app/domain/) | Pure, DB-free & LLM-free purchasing regulation engine (14 rules, TCO calculation, deterministic recommendation, Japanese holiday business-day calendar) |
| [`backend/app/ingest/`](backend/app/ingest/) | 9-format document preprocessor (positioned text / JPEG), structured LLM extraction, citation & arithmetic verifier/normalizer, 1x escalation retry |
| [`backend/app/application/`](backend/app/application/) | Numbered `FactSheet` builder, SSE streaming draft/revision agent, code-only verifier (`R-D1`), offline template fallback |
| [`backend/app/llm/`](backend/app/llm/) | Unified LLM gateway (`llm_call` DB cache → offline replay → daily-budget-capped live API), Gemini / Anthropic / DeepSeek providers, cost estimation |
| [`backend/app/mail/`](backend/app/mail/) | Mailpit SMTP sender, Webhook receiver, deterministic `In-Reply-To` / `[REQ-xxxx]` case routing, quote & inquiry answer ingestion |
| [`backend/app/notify/`](backend/app/notify/) | Single PostgreSQL `LISTEN kobai` connection fanning out RBAC-filtered SSE events (`/api/stream`) with `Last-Event-ID` replay |
| [`backend/app/simulator/`](backend/app/simulator/) | Standalone FastAPI process (`:8100`) polling Mailpit to simulate automatic/manual supplier replies, scenario switching, and declines |
| [`backend/app/seed/`](backend/app/seed/) | Business-day-preserving `DateMapper`, 2-year (~2,500 records) purchase order history generator reconciled with supplier/budget master KPIs |
| [`backend/app/docgen/`](backend/app/docgen/) | Deterministic multi-format quote fixture generator producing byte-identical outputs from YAML definitions |
| [`backend/app/eval/`](backend/app/eval/) | Automated evaluation runners for extraction, synthetic quotes, past incidents, application drafting, inquiry replies, and model comparison |
| [`domain/`](domain/) | Single source of truth (YAML) for company, masters, benchmark cases, edge cases, and incidents; deterministic quote fixtures (`documents/`) and zero-cost offline replays (`replays/`) |
| [`deploy/`](deploy/) & [`scripts/`](scripts/) | Caddy 2 config (auto HTTPS, `flush_interval -1` SSE streaming), PostgreSQL init SQL, single-server Ubuntu deployment script |
| [`docs/`](docs/) | Domain specifications, subsystem design docs, evaluation reports, demo scripts, and README media assets (`docs/assets/`) |

---

## Core Engineering Design

### 1. Document Preprocessing & Verbatim Citation Grounding

Text-capable formats (Excel, text PDF, Word, CSV, HTML, EML) are converted into **location-tagged text segments** (e.g., `[御見積書!F21]`, `[p1 L23]`, with normalized PDF bounding boxes for UI highlighting); only image-only scans and photos are sent as JPEG. After structured extraction, `normalize.py` deterministically verifies:

- The extracted value literally appears inside its cited quote (`value_not_in_quote`)
- The cited quote literally exists in the preprocessed source document (`not_in_document`)
- Line arithmetic (`unit_price × quantity == amount`), date ordering (`valid_until >= issued_on`), tax-included to tax-excluded conversion, currency, unit, and quantity consistency
- Any failure on key fields automatically triggers one escalation retry with `gemini-3.8-flash`; unresolved issues are surfaced to the buyer as review flags rather than silently accepted.

### 2. Deterministic TCO & 14-Rule Purchasing Regulation Engine

`backend/app/domain/rules.py` recomputes the entire case on every factual change, calculating Total Cost of Acquisition and evaluating 5 case-level rules (`R-A1`–`R-A5`) plus 9 quote-level rules (`R-B1`–`R-B9`):

```text
Order Qty   = max(requested_qty, min_order_qty)
Base Cost   = Σ lines (unit_price × order_qty)         # computed from lines, not stated subtotal
Add-on Cost = Σ mandatory requirement options + shipping (if separate) + required installation
Total Cost  = Base Cost + Add-on Cost − discount       (tax-excluded)
```

- **Split-Order Detection (`R-A4` / Art. 16)**: Aggregates non-withdrawn cases from the same department and category created within 30 days; if the combined total crosses into a higher approval tier, emits a warning and escalates the required approver automatically.
- **Shipment-to-Arrival Conversion (`R-B3` / Art. 11)**: When a quote specifies only a shipment date, converts it to an estimated arrival date by adding **2 Japanese business days** using the `holidays` calendar and raises a warning.
- **Targeted Recommendation Hold (`R-C1` / Art. 13)**: Holds the recommendation only when an incomplete (`missing`) quote could plausibly beat the current top candidate based on its known lower bound — prompting an inquiry instead of stalling unnecessarily.

### 3. Fact-Grounded Application Agent & Code-Only Verifier

Application drafting constructs a numbered `FactSheet` (`F1, F2, …`) from the request, quotes, TCO breakdown, and rule findings, and streams the justification over SSE. Once finished, `app/application/verify.py` (`R-D1`) deterministically checks:

- Every **number and date** in the prose exists in the `FactSheet`
- No **foreign supplier names** or **misattributed cost items** (e.g., blaming Supplier A for Supplier B's shipping fee) appear
- All `[[Fn]]` citations resolve cleanly and every mandatory special/non-selection section is present
- No premature approval claims (e.g., claiming prior sign-off before the approval step)

If verification fails, the agent runs one targeted self-correction pass with the structured error list; any remaining issues block submission until resolved by the buyer.

### 4. Three-Tier LLM Gateway (Cache → Replay → Budget-Capped Live API)

`LLMService` resolves every hashed request key in strict order: **1. PostgreSQL `llm_call` cache (¥0) → 2. `domain/replays/` recorded fixtures (¥0) → 3. Live API** (within `KOBAI_LLM_DAILY_BUDGET_JPY`, retrying `429`/5xx up to 2 times with 2s/8s backoff). Replay responses stream at `replay_stream_cps` (default 260 chars/sec), preserving identical streaming UX and enabling zero-cost CI regression tests.

### 5. Type Contract, Business-Day Shifting & Real-Time SSE Broker

- **OpenAPI Type Sync**: `frontend/src/api/schema.d.ts` is generated from FastAPI's OpenAPI dump and verified for zero drift in CI.
- **Business-Day-Preserving Date Shift**: Seed data authored for anchor date `2026-10-01` is mapped to today via `DateMapper` preserving Japanese business-day distances, ensuring deadlines never land on weekends/holidays and rule verdicts remain invariant on any calendar date.
- **Reconciled 2-Year History**: Seeding generates ~2,500 historical purchase orders whose aggregated on-time delivery rates and budget utilization match the domain master definitions.
- **Single-Connection `LISTEN/NOTIFY` SSE Broker**: One `asyncpg` listener on channel `kobai` fans out case events and notifications to connected tabs filtered by role/department visibility, replaying up to 200 missed events on reconnect via `Last-Event-ID`.

---

## Development, Testing, Evaluation & Configuration Reference

### Makefile Targets

| Command | Description |
|---|---|
| `make db` | Start local PostgreSQL (`:54329`) and Mailpit (`:1025` / `:8025`) via Docker |
| `make api` | Run Alembic migrations, seed data, and start FastAPI (`:8000`) with hot reload |
| `make web` | Start Vite dev server (`:5173`) |
| `make sim` | Start Supplier Simulator (`:8100`) with hot reload |
| `make seed` | Truncate all tables and re-seed fresh demo data (`--reset`) |
| `make demo-mail-reset` | Reset e-mail demo cases (`REQ-2026-0541` & `REQ-2026-0525`) to initial state |
| `make measure-cases` | Seed cases for work-time measurement (`BUYER=kitamura SETS=2` configurable) |
| `make test` | Run all backend (`pytest`) and frontend (`vitest`) tests |
| `make lint` | Run `ruff check`, `ruff format --check`, `pyright`, `oxlint`, and `tsc --noEmit` |
| `make gen-api` | Regenerate `frontend/openapi.json` and `frontend/src/api/schema.d.ts` from FastAPI |
| `make up` / `make down` | Start (`:8080`) or stop the full Docker Compose stack |

**Additional Verification Commands**

```bash
# Mobile approval E2E test (requires at least 1 pending approval in the running environment)
cd frontend && npm run e2e

# Verify quote fixtures match deterministic docgen byte-for-byte (checked in CI)
cd backend && uv run python -m app.docgen --check
```

### Evaluation CLI Suite

All evaluation commands run at ¥0 cost in `--mode replay` using bundled recordings; pass `--mode live` to call live APIs.

```bash
cd backend
uv run python -m app.eval.extraction --mode replay  # 24 benchmark & edge-case quote docs
uv run python -m app.eval.generated --oracle        # 100 synthetic quotes oracle verification
uv run python -m app.eval.incidents                 # 9 historical procurement incidents
uv run python -m app.eval.drafting --mode replay    # Application drafting & revision checks
uv run python -m app.eval.inquiry                   # 12 supplier inquiry answer cases
uv run python -m app.eval.models_report             # Regenerate docs/eval/m7-models.md
```

### Key Environment Variables

Settings are loaded from `.env` and environment variables with prefix `KOBAI_` (standard API key names are also accepted — see [`backend/app/core/config.py`](backend/app/core/config.py)).

| Variable | Default | Description |
|---|---|---|
| `KOBAI_ENV` | `dev` | Runtime environment (`dev` / `test` / `prod`) |
| `KOBAI_DATABASE_URL` | `postgresql+asyncpg://kobai:kobai@localhost:54329/kobai` | Async PostgreSQL connection URL |
| `KOBAI_DEMO_PASSWORD` | `kobai-demo` | Shared password for demo accounts |
| `KOBAI_DEMO_LOGIN_HINT` | `true` | Show demo account cards & password hint on the login screen |
| `KOBAI_LLM_PROVIDER` | `auto` | `auto` (live API if key present) / `replay` (offline only) / `gemini` / `anthropic` / `fake` |
| `GEMINI_API_KEY` | unset | Gemini API key (`ANTHROPIC_API_KEY` / `DEEPSEEK_API_KEY` also supported) |
| `KOBAI_LLM_MODEL_EXTRACT` | `gemini-3.5-flash-lite` | Default extraction model (escalation: `KOBAI_LLM_MODEL_EXTRACT_ESCALATE=gemini-3.8-flash`) |
| `KOBAI_LLM_MODEL_DRAFT` | `gemini-3.5-flash-lite` | Model used for application drafting & revision |
| `KOBAI_LLM_DAILY_BUDGET_JPY` | `100.0` | Daily (JST) estimated live API spending cap in JPY |
| `KOBAI_FIXED_TODAY` | unset | Pin "today" for reproducible tests/demos (e.g., `2026-10-01`); defaults to Tokyo today |
| `KOBAI_SMTP_HOST` / `KOBAI_MAILPIT_URL` | `localhost` / `http://localhost:8025` | Mailpit SMTP & API endpoints (`mailpit` inside Compose) |
| `KOBAI_MAIL_WEBHOOK_TOKEN` | empty | Shared token validating inbound Mailpit webhooks (set a random secret in prod) |
| `SITE_ADDRESS` | `:80` | Caddy site address; set a domain (e.g., `kobai.example.com`) for automatic HTTPS |
| `WEB_PORT` / `DB_PORT` | `8080` / `54329` | Host ports for local Docker Compose |

### Single-Server Production Deployment (AWS Lightsail, etc.)

The public live demo runs on a single **Amazon Lightsail** Ubuntu instance (`2 vCPU / 2 GB RAM`, `ap-southeast-2`, static IP, with TCP `80`/`443` and UDP `443` for HTTP/3 open).

`compose.prod.yaml` and `scripts/deploy-server.sh` provision any Ubuntu host end-to-end:

- Installs Docker on first run, opens ports `80`/`443`, and adds a 2 GB swapfile automatically when RAM < 4 GB
- Configures Caddy 2 automatic HTTPS (`<ip>.sslip.io` or custom `SITE_ADDRESS` domain, with HTTP/3)
- Generates server-side secrets in `.env` and registers a daily 04:00 JST demo data reset cron job

```bash
scripts/deploy-server.sh <server-ip> [path-to-ssh-key]
```

---

## Data, Privacy, Security & License

- **Strict Data Isolation**: All organizations, suppliers, cases, and e-mail addresses (`*.example.jp`) are fictional. E-mail flows are trapped inside local Mailpit — zero external e-mails are ever delivered.
- **Controlled External API Usage**: With no API key configured (or `KOBAI_LLM_PROVIDER=replay`), zero outbound LLM requests are made. When live APIs are enabled, DB caching and `KOBAI_LLM_DAILY_BUDGET_JPY` cap daily spend, and API keys are wrapped in `SecretStr` so they are never logged or sent to the UI.
- **Authentication & HTTP Security**: Passwords are hashed with Argon2 (`pwdlib[argon2]`), and 256-bit session tokens are persisted in PostgreSQL exclusively as SHA-256 digests. Caddy applies `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, and strict `Permissions-Policy` headers.
- **License**: No repository-wide open-source license file (`LICENSE`) is currently included in this repository. The bundled Japanese PDF generation font `BIZUDPGothic-Regular.ttf` is distributed under the SIL Open Font License 1.1 ([`backend/app/docgen/fonts/OFL.txt`](backend/app/docgen/fonts/OFL.txt)).

---

## Documentation

- **Domain Specifications** *(Japanese)*: [Overview](docs/domain/README.md) · [Company & Challenges](docs/domain/01_company.md) · [Purchasing Regulation](docs/domain/02_regulation.md) · [Masters](docs/domain/03_masters.md) · [Rule Catalog](docs/domain/04_rules.md) · [Benchmark Cases](docs/domain/05_cases.md) · [Past Incidents](docs/domain/06_incidents.md)
- **Design Documents** *(Japanese)*: [Plan & Decisions](docs/plan.md) · [Quote Ingest & LLM Layer](docs/m3_ingest.md) · [Application Agent & Approvals](docs/m4_application.md) · [Case Workspace](docs/m4b_workspace.md) · [Mail & Simulator](docs/m5_mail.md) · [Operations, Notifications & Audit](docs/m6_operations.md) · [Evaluation Design](docs/m7_evaluation.md)
- **Evaluation Reports** *(Japanese)*: [Summary](docs/eval/summary.md) · [Extraction](docs/eval/m3-extraction.md) · [Drafting](docs/eval/m4-drafting.md) · [Mail & Inquiry](docs/eval/m5-mail.md) · [Incidents & Edge Cases](docs/eval/m7-incidents.md) · [Model Comparison](docs/eval/m7-models.md)
- **Demo Script** *(Japanese)*: [5-Minute & 15-Minute Walkthrough](docs/demo.md)
