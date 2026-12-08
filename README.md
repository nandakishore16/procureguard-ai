# ProcureGuard AI

Evidence-backed multi-agent construction procurement intelligence for the
**Kaya AI Grand Challenge 2026, Track 03 - Vertical Agents**.

## Phase B status

The enhancement branch supports bundled synthetic datasets, custom procurement
JSON and supported document uploads. Six specialists are independently callable
through MCP. Gradio and REST use the same evidence-backed assessment services.
The regression suite passed **168/168** with one third-party OpenTelemetry
deprecation warning. Ruff lint and formatting passed.

The synthetic held-out suite measured **8/8 recommendations**, **9/9 source
citations** and **3/3 safe abstentions**. The report lists expected and actual
results, regression counts and measured latency. [Evaluation report](docs/evaluation-report.md) ? [JSON results](docs/evaluation-report.json)

The external MCP stdio demo discovered seven tools and recommended
`SUP-COBALT` for the bundled pack and `SYN-SUP-FEN` for the held-out document pack.
Measured workflow latency was 456.181 ms and 221.543 ms, respectively.
The mounted Gradio app returned HTTP 200. Its synthetic, custom JSON and upload
callbacks completed and rendered the reviewer outputs. A REST upload of seven text-bearing PDFs also recommended
`SYN-SUP-FEN` in 3,541.880 ms of workflow time. REST rejected an
unsupported extension with HTTP 415 and returned `insufficient_evidence` for an
explicit empty document list.

Release verification authenticated the existing Gemini credential and completed
one controlled `gemini-3.5-flash-lite` extraction. Its source-validated price fed
the deterministic bid calculation. The run used 191 input tokens, 584 output
tokens and an estimated USD 0.001517. [Release verification](docs/release-verification.md)

Docker Desktop runtime verification passed. The API and Gradio containers
became healthy, and both deterministic assessment paths passed. The two saved
runs and all seven uploaded files survived replacement of both containers.
External Langfuse export and direct Kaya Amber integration remain unverified.
[Docker release verification](docs/release-verification.md#docker-runtime-verification)

## Problem statement and solution

Construction procurement decisions are slow and error-prone: bids arrive in inconsistent formats, quotes omit scope/taxes/freight,
submittals miss mandatory requirements, and delivery promises conflict with schedules. ProcureGuard AI provides read-only,
evidence-backed decision support. It parses procurement inputs, normalizes and levels bids deterministically, checks spec compliance,
evaluates schedule/delivery risk, discovers catalog alternatives (only from supplied catalog data), and produces a governance-reviewed
recommendation that requires human review. It never issues purchase orders, contacts vendors, or executes transactions.

## Track 03 alignment (Vertical Agents)

- **Specialized domain:** construction procurement (RFQ/quotation leveling, submittal compliance, delivery risk, governance).
- **Six specialist agents:** Document Intelligence, Bid Leveling, Specification & Submittal Compliance, Schedule & Delivery Risk,
  Procurement Governance & Reviewer, Product Discovery.
- **Independently callable via MCP:** 7 read-only FastMCP tools (one per specialist + full assessment).
- **Validated JSON:** Pydantic schemas at boundaries; malformed requests return structured errors.
- **Evidence-backed:** findings reference document/page/row/field evidence IDs; evidence validated against supplied inputs.
- **Human escalation:** missing/contradictory/low-confidence cases escalate; critical gaps block approval.
- **Observability:** local telemetry + SQLite run/event/metric persistence; optional Langfuse tracing (safe metadata only).

## Actual implemented capabilities

- Shared Pydantic contracts/envelopes (`src/procureguard/schemas/`), evidence ledger, deterministic confidence.
- Document ingestion (PDF via `pymupdf`, CSV, XLSX, JSON, text) with safe size/extension checks.
- Deterministic Document Intelligence; optional Gemini structured extraction path (config-gated, evidence-quote validated).
- Deterministic Bid Leveling (Decimal money, unit normalization, tax/freight/additional scope, eligibility/ranking).
- Deterministic Compliance agent (min/max/exact/tolerance/range, missing/unverifiable/contradiction escalation).
- Deterministic Schedule & Delivery Risk (dependency graph, cycle/missing-task checks, late-delivery/downstream impact).
- Product Discovery over supplied synthetic catalog only (no external search/transactions).
- Governance & Reviewer (evidence validation, blocking escalations, recommend-for-review / no-recommendation / escalate; no autonomous award).
- LangGraph orchestration with conditional routing (`src/procureguard/services/orchestration.py`).
- SQLite persistence (`src/procureguard/persistence/`) for runs, events, findings, escalations, metrics, human reviews.
- FastAPI endpoints: health, datasets, assessment, per-agent assessment endpoints, document upload, runs/events/findings/escalations/metrics/reviews.
- FastMCP server (`python -m procureguard.mcp_server`) exposing 7 tools.
- Gradio reviewer UI (`python -m procureguard.ui`) with 6 tabs.
- Reproducible held-out evaluation (`scripts/evaluate_holdout.py`) and generated Markdown and JSON reports.
- External MCP stdio client demo (`scripts/mcp_client_demo.py`).

## Architecture

```text
                        +----------------------+
                        |   Gradio Reviewer UI |
                        | (6 tabs, read-only)  |
                        +----------+-----------+
                                   |
+-------------------+      +-------v--------+      +----------------------+
| External AI Agent |<---->| FastMCP Server |      | FastAPI (REST)       |
| (MCP stdio/SSE)   |      | 7 tools        |      | /api/v1/*            |
+-------------------+      +-------+--------+      +----------+-----------+
                                   |                          |
                                   +-----------+--------------+
                                               |
                                     +---------v----------+
                                     |  Invocation/Service |
                                     |  layer (validated)  |
                                     +---------+----------+
                                               |
                                     +---------v----------+
                                     | LangGraph Workflow  |
                                     | conditional routing |
                                     +---------+----------+
      +-----------+-----------+-----------+-----------+-----------+-----------+
      |           |           |           |           |           |           |
  Doc Intel   Bid Level   Compliance  Sched Risk  Prod Disc   Governance   (shared)
      \           \           \           /           /           /
       \           \           \         /           /           /
        +------------------- Evidence Ledger / Confidence ----------------+
                                      |
                        +-------------+-------------+
                        | SQLite persistence        |
                        | runs/events/metrics/review|
                        +-------------+-------------+
                                      |
                        +-------------v-------------+
                        | Local telemetry / optional|
                        | Langfuse (safe metadata)  |
                        +---------------------------+
```

## Technology stack

Python 3.12, FastAPI, Pydantic v2, google-genai, LangGraph, FastMCP, PyMuPDF, Pandas, SQLite, Gradio, Langfuse SDK, pytest, Ruff, Docker.

## Windows installation and startup (PowerShell)

Install Python 3.12 and add it to PATH, then run these commands
from the repository root. The deterministic demo runs with blank API keys.

```powershell
python --version   # should report Python 3.12.x
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Run checks:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m pip check
```

Start FastAPI:

```powershell
.\.venv\Scripts\python.exe -m procureguard
# http://127.0.0.1:8000/health
# http://127.0.0.1:8000/docs
```

Start Gradio reviewer UI:

```powershell
.\.venv\Scripts\python.exe -m procureguard.ui
# http://127.0.0.1:7860
```

Start MCP server (stdio, for MCP clients):

```powershell
.\.venv\Scripts\python.exe -m procureguard.mcp_server
```

## Docker startup

Start Docker Desktop in Linux container mode and free host ports 8000 and 7860.
From the repository root, use the example environment file for a deterministic
run with provider credentials unset in the shell.

```powershell
docker compose --env-file .env.example up --build --wait
docker compose --env-file .env.example ps
# API: http://127.0.0.1:8000/health
# UI:  http://127.0.0.1:7860
```

Both services use the shared `procureguard-ai:local` image. SQLite runs and
uploaded files use separate named volumes shared between the two services.
The image excludes local dotenv files. Optional provider credentials come from
runtime environment configuration.

## MCP tool descriptions and client configuration

Read-only tools (all return validated structured JSON; errors are structured):

| Tool | Purpose |
|---|---|
| `parse_procurement_documents` | Document Intelligence extraction/normalization with evidence. |
| `level_supplier_bids` | Deterministic bid normalization and ranking. |
| `check_spec_compliance` | Requirement/submittal compliance matrix. |
| `assess_delivery_risk` | Schedule/delivery risk assessment. |
| `discover_product_alternatives` | Catalog-only product alternatives (supplied catalog). |
| `review_procurement_decision` | Governance/reviewer aggregation and human-review recommendation. |
| `run_procurement_assessment` | Full LangGraph assessment across specialists. |

### Windows stdio MCP client config example

```json
{
  "mcpServers": {
    "procureguard-ai": {
      "command": "C:/path/to/procureguard-ai/.venv/Scripts/python.exe",
      "args": ["-m", "procureguard.mcp_server"],
      "cwd": "C:/path/to/procureguard-ai",
      "env": {
        "PYTHONPATH": "C:/path/to/procureguard-ai/src"
      }
    }
  }
}
```

### Reproducible external MCP client demo (actual protocol)

```powershell
.\.venv\Scripts\python.exe scripts/mcp_client_demo.py
```

Verified locally on December 6, 2026: discovered 7 tools and completed `run_procurement_assessment` for `dc-electrical-01`
with `status=escalated`, `recommendation=recommend_for_review`, `recommended_supplier=SUP-COBALT`, `human_review_required=True`.

## Synthetic dataset

`datasets/synthetic/dc-electrical-01/` is a fictional, labeled synthetic procurement pack (UPS/generator electrical procurement).
It is marked `synthetic: true` in metadata and must not be treated as real supplier/project data. The UI and APIs expose synthetic labels.

## Confidence methodology

Confidence is deterministic and evidence-based (not an LLM opinion). Components include source completeness, extraction confidence,
rule coverage, and cross-source consistency/validation outcomes. Missing evidence lowers confidence and can produce blocking escalations.
Governance fails closed: critical unresolved gaps prevent approval and require human review.

## Observability and evaluation methodology

- **Local telemetry (verified):** per-run/agent latency, status, model calls, token counts (only when provider reports), configured-cost estimate, validation outcome, escalation counts; persisted in SQLite.
- **Langfuse (implemented, config-gated):** optional trace/span export of safe metadata only (no document contents/secrets). Requires valid `LANGFUSE_*` settings; local telemetry remains fallback. External dashboard export not independently verified in this session.
- **Evaluation:** Manually specified outcomes cover unseen suppliers, commercial exclusions, compliance and delivery changes, unsupported data, catalog unit conversion, and safe abstention. The Gradio Evaluation tab reruns the frozen synthetic cases. [Evaluation report](docs/evaluation-report.md)

## Model configuration and cost estimation

Gemini is optional and config-gated via `.env` (`GEMINI_API_KEY` / `GOOGLE_API_KEY`, `GEMINI_MODEL`, temperature/tokens/timeout, pricing).
No key is required for deterministic tests. Cost is estimated only from provider-reported token usage and configured per-million USD prices;
Unavailable provider usage remains null. Estimated cost uses the configured rates only when reported input and output token counts are available.

## Security and governance controls

- No real procurement transactions, vendor contact, bids, POs, or payments.
- Secrets loaded from env/ignored `.env`; `.env.example` contains placeholders only.
- Structured errors; no secret leakage in responses.
- Upload size/extension checks; local-only storage.
- Evidence references validated against supplied inputs; unsupported claims rejected/escalated.
- Human review is advisory and recorded; recommendations do not auto-award.

## Known limitations

- Langfuse external dashboard/export not verified (integration code is config-gated; local telemetry is the verified fallback).
- Langfuse dashboard export not externally verified (SDK/config path implemented; local fallback works).
- Gradio UI is a functional reviewer console, not a production auth/multi-user deployment.
- Evaluation scenarios are deterministic sanity/regression checks, not statistical real-world accuracy benchmarks.

## Demo walkthrough

See `DEMO_SCRIPT.md` for a 5-minute demo flow (problem, agents, assessment, evidence, human review, observability, MCP interoperability).

### File uploads and direct document assessment

For REST, POST each file as multipart field `file` to
`/api/v1/documents/upload`. Collect each response's `document` object and POST
`{"documents": [...], "parameters": {"use_model": false}}` to
`/api/v1/assessment`. The MCP `run_procurement_assessment` tool accepts the same
`documents` array of ingested records. In Gradio, use the file upload control,
preview extraction, then run the assessment.

The verified normalization layout uses labeled UTF-8 text or Markdown, text-bearing
PDF pages, or recognized tables with explicit field headers. Ingestion also
accepts CSV, XLSX and JSON tables. It tests source structure before a pack can be
assessed. Include an RFQ with requested lines, supplier quotations with explicit
currency, quantities, unit prices and lead times, technical requirements and
corresponding supplier submittals, and a dated schedule. Use identifiers or exact
product or description matches to reconcile quotation and RFQ lines. The
`stage2-complete` fixture contains representative synthetic layouts.

Blocking extraction diagnostics return `insufficient_evidence` with the
information a reviewer needs to provide. An explicit empty document array also
returns insufficient evidence. Scanned PDFs, generic unstructured tender
formats, uncertain product mappings, and conflicting quotation revisions require
review. Optional model assistance is limited to quotations without recognized
line layouts. Accepted price values require a quoted unit-price expression and
still pass deterministic pack and bid validation.

### Reviewer mitigation and catalog suitability

Catalog queries accept mandatory `required_attributes` and optional
`optional_attributes` mappings. For example, use `{"rating": ">=500 kVA"}` as a
mandatory constraint and `{"transfer": "<=0.02 s"}` as an optional preference.
Discovery compares supported compatible units and reports suitable, partial,
failed and insufficient-evidence outcomes against the supplied catalog. Product
suitability covers the specified attributes. It does not certify substitution,
availability or full technical equivalence.

The reviewer interface shows corrective actions alongside escalations, including
priority, source evidence, and supplier and finding IDs when identifiable. A
pack-wide gap can have no attributable supplier. Review and remediation remain
advisory.
