# AGENTS.md — ProcureGuard AI

This file is the operating contract for every human or AI agent working in this
repository. Read it before changing code. If a requirement in this file conflicts
with a convenience shortcut, the requirement wins.

## 1. Mission

ProcureGuard AI is a multi-agent construction procurement intelligence platform for
the **Kaya AI Grand Challenge 2026, Track 03 — Vertical Agents**:

<https://kaya-ai-grand-challenge.devpost.com/>

The platform must let external AI agents independently call specialist procurement
agents through **MCP**, receive **validated structured JSON**, and obtain
**evidence-backed recommendations**. It is decision support, not an autonomous
buyer: it must never issue purchase orders, contact vendors, submit bids, or perform
any other real procurement transaction.

**Submission deadline: December 8, 2026, 11:59 PM IST.**

## 2. Product scope

The finished product contains five specialist agents plus a deterministic evidence
and governance layer:

| Agent | Responsibility | Required failure behavior |
|---|---|---|
| Document Intelligence | Extract pages, tables, clauses, dates, quantities, vendor facts, and product identifiers from procurement documents with page/table/row provenance. | Return `insufficient_evidence`; never invent missing text, identifiers, or citations. |
| Bid Leveling | Normalize comparable bids, reconcile units/quantities/currency, compute deterministic landed totals, and rank bids with assumptions surfaced. | Escalate on missing prices, incompatible units, ambiguous scope, or contradictory terms. |
| Specification & Submittal Compliance | Compare submittals and bid scope against specification requirements; identify compliant, non-compliant, and unverifiable items. | Escalate when a requirement or submittal is missing, ambiguous, or contradictory. |
| Schedule & Delivery Risk | Validate lead times and milestones; compute deterministic delivery-risk indicators and explain schedule exposure. | Escalate on missing dates, impossible sequences, or unsupported lead-time claims. |
| Procurement Governance & Reviewer | Enforce policy checks, aggregate specialist findings, detect contradictions, calculate an overall readiness decision, and route cases to a human reviewer. | Fail closed: unresolved critical evidence gaps block approval. |

All agents share the same schema, evidence, confidence, error, and telemetry
contracts. No specialist may define a private, incompatible output shape.

## 3. Non-negotiable requirements

1. **Independently callable through MCP.** Each specialist agent must be exposed as
   a separately discoverable and invocable MCP tool. A caller must not need to run a
   full workflow to use one specialist.
2. **Validated JSON at every boundary.** Inputs and outputs use shared Pydantic
   models with strict validation. Reject malformed or unsupported requests with a
   structured error, not a fabricated answer.
3. **Evidence references.** Every material claim must cite a document-level,
   page-level, or row-level reference. References must point to content that actually
   exists in the supplied inputs.
4. **Evidence-based confidence.** Confidence must be derived from evidence
   completeness, extraction quality, rule coverage, and validation outcomes. It must
   not be a free-floating model opinion.
5. **Human escalation.** Missing, contradictory, ambiguous, low-confidence, or
   insufficient evidence must produce an explicit escalation with a reason and the
   minimum information needed to resolve it.
6. **No fabrication.** Never invent facts, vendors, prices, product identifiers,
   dates, specification clauses, citations, or document content. Use `null`,
   `unknown`, or `insufficient_evidence` when the source does not support a claim.
7. **Synthetic data is labeled.** Any bundled procurement dataset is synthetic and
   must be clearly marked as synthetic in filenames, metadata, README text, and API
   responses. It must not be represented as real supplier or project data.
8. **Deterministic core.** Financial arithmetic, unit conversion, ranking,
   compliance rules, schedule calculations, confidence aggregation, and policy
   decisions must be deterministic, testable, and independent of LLM sampling.
9. **Observability.** Track model name, prompt/request identifiers, token usage,
   estimated cost, latency, tool calls, validation failures, and escalation events.
   Do not log secrets or full sensitive document contents by default.
10. **Unseen inputs.** No hardcoded answers or vendor-specific shortcuts. The system
    must process new procurement packs through the same schemas and rules.
11. **Read-only external behavior.** No real external procurement transactions,
    vendor communications, bid submissions, or unauthorized actions. MCP tools are
    analysis-only.
12. **Secure configuration.** Secrets come from environment variables or a local
    `.env` that is git-ignored. Never commit real keys, tokens, or credentials.
    Use `SecretStr` and redact secrets from logs, errors, traces, and API responses.
13. **Gemini is configurable.** Never assume a specific model is available. Model
    name, temperature, token limits, and timeouts must be environment-configurable.
    The application must start and pass health checks without a Gemini key.

## 4. Architecture principles

1. **MCP-first, not UI-first.** The MCP tools and shared schemas are the product
   surface. FastAPI and Gradio are adapters over the same services.
2. **Separate reasoning from calculation.** Gemini may extract and explain; Python
   performs all money, unit, rule, date, ranking, and confidence math.
3. **Evidence ledger over prose.** Store normalized evidence records once and
   reference them by stable IDs. Reports cite evidence IDs, not regenerated quotes.
4. **Fail closed.** Uncertainty blocks approval and creates a human-review task.
   Never silently substitute defaults for missing procurement facts.
5. **Shared contracts.** Put cross-agent models in `src/procureguard/schemas/`.
   Agent packages may add private internal models but must expose shared envelopes.
6. **Composable workflows.** LangGraph orchestrates the five agents, but each agent
   remains independently callable and testable without the graph.
7. **Deterministic by default.** Temperature defaults to `0.0`; prompts request
   structured output; post-validation rejects unsupported fields and citations.
8. **Idempotent analysis.** The same input pack and configuration must produce the
   same deterministic core results. Record model-dependent fields separately.
9. **Thin adapters.** API routes, MCP tools, and UI callbacks delegate to services;
   they do not contain business logic.
10. **Observable execution.** Every agent run emits latency, token, cost, validation,
    and escalation telemetry through one shared wrapper.
11. **Security by construction.** Validate uploads, cap sizes, normalize paths,
    never execute document content, and keep all state local unless explicitly
    configured.
12. **Hackathon-scoped reliability.** Prefer a small verified end-to-end path over
    unverified infrastructure. Do not add a dependency without a concrete need.

## 5. Target repository layout

```text
procureguard-ai/
├── AGENTS.md
├── ROADMAP.md
├── README.md
├── pyproject.toml
├── requirements.txt
├── requirements-dev.txt
├── .env.example
├── .gitignore
├── src/
│   └── procureguard/
│       ├── __init__.py
│       ├── __main__.py
│       ├── config.py
│       ├── main.py                 # FastAPI application factory
│       ├── api/                    # HTTP adapters
│       ├── agents/                 # Five specialist packages
│       ├── core/                   # logging, errors, shared utilities
│       ├── mcp_server/             # FastMCP server and tool registration
│       ├── observability/          # Langfuse + local telemetry
│       ├── schemas/                # Shared Pydantic contracts
│       └── services/               # Deterministic engines and orchestration
├── datasets/
│   └── synthetic/                  # Explicitly labeled synthetic procurement packs
├── data/                           # Local SQLite and generated state (git-ignored)
├── artifacts/                      # Generated reports/traces (git-ignored)
└── tests/
    ├── unit/
    ├── integration/
    └── contract/
```

As of December 7, 2026, the six specialist agents (including Product Discovery) are
implemented as deterministic Python services with independently callable entry points
under src/procureguard/agents/. LangGraph orchestration (src/procureguard/services/orchestration.py),
SQLite persistence (src/procureguard/persistence/), FastAPI analysis/dataset/run/review/upload routes,
a FastMCP server exposing 7 read-only tools, and a Gradio reviewer UI (src/procureguard/ui/) are implemented and verified by local tests/smoke runs.
External MCP stdio client integration is verified (scripts/mcp_client_demo.py).
UI rendering and field-mapping defects reported in manual review were resolved.

Phase B verification (December 8, 2026) covers the supplied-document REST,
MCP and Gradio paths, document-driven recommendation changes, catalog constraint
assessment, and reviewer mitigation. All 168 regression tests and Ruff checks passed.
The held-out report records actual regression
counts, source citation checks, recommendations, safe abstentions and latency.
[Held-out evaluation](docs/evaluation-report.md)

On December 7 the configured Gemini model `gemini-3.5-flash-lite` recorded
5 attempted calls, 970 input tokens, 2,222 output tokens and a USD 0.005846
estimated cost in a workflow with partial provider failures. On December 8 one
live request returned an authentication or permission failure with no usage
reported. The Phase B integration is also covered by an injected extractor test.

Docker Desktop build and runtime passed for FastAPI and Gradio, including both
deterministic assessment paths and persistence across container recreation.
External Langfuse export and direct Kaya Amber integration remain unverified.
[Docker verification](docs/release-verification.md#docker-runtime-verification)

## 6. Shared contract rules

Define these in `src/procureguard/schemas/` before implementing agent logic:

- `EvidenceRef`: `document_id`, optional `page`, optional `table_id`, optional
  `row_id`, optional `quote`, optional `bounding_box`; at least one locator must be
  present.
- `Confidence`: numeric score in `[0, 1]`, method/version, component scores, and a
  short rationale. Confidence must not be accepted from an LLM without validation.
- `Finding`: stable `finding_id`, category, status, statement, evidence IDs,
  confidence, and assumptions/limitations.
- `Escalation`: reason code, severity, message, missing evidence, suggested owner,
  and blocking flag.
- `AgentRequest` / `AgentResult`: common envelope with schema version, run ID,
  timestamps, agent name/version, status, findings, escalations, telemetry, and
  validated payload.
- `Telemetry`: model, prompt version, input/output tokens, estimated cost, latency,
  retries, and validation outcome.
- `ErrorEnvelope`: stable error code, safe message, field-level details, and run ID.

Rules:

- Use `Decimal` for currency and quantities that affect money. Never use binary
  floats for financial totals.
- Use timezone-aware UTC datetimes in storage and ISO 8601 at boundaries.
- Use explicit enums for statuses. Do not introduce unvalidated free-text statuses.
- Bump the schema version for breaking changes; never silently change field meaning.
- Validate that every evidence ID referenced by a finding exists in the evidence set.
- Reject unknown fields by default where it improves safety, but version MCP tool
  inputs so callers get clear errors.

## 7. Evidence, confidence, and escalation policy

- Confidence components should include, at minimum: source completeness, extraction
  confidence, rule coverage, and cross-source consistency. Weighting must be
  documented and unit-tested.
- An LLM-provided confidence value is only a signal; the system computes the final
  confidence from validated evidence and rules.
- Escalate when:
  - a required document, page, table, row, price, unit, date, or clause is missing;
  - two sources disagree or a total cannot be reconciled;
  - a quote or citation cannot be matched back to supplied content;
  - evidence completeness is below the configured threshold;
  - a financial or compliance calculation would require an assumption with material
    impact;
  - a model returns malformed output after bounded retries.
- Escalations must state exactly what is missing and what a human must provide. Do
  not phrase an escalation as a guessed answer.
- Critical unresolved escalations block approval. The governance agent must never
  upgrade an escalated case to approved.

## 8. Engineering constraints

- **Language/runtime:** Python 3.12 only.
- **OS:** must work on Windows PowerShell. Use `pathlib` and avoid shell-specific
  paths in Python.
- **Core stack:** FastAPI, Pydantic v2, google-genai, LangGraph, FastMCP, PyMuPDF,
  Pandas, SQLite, Gradio, Langfuse, Pytest, Docker.
- **Dependency policy:** keep dependencies lightweight and pinned in
  `requirements.txt`; add a dependency only when a phase requires it.
- **No copied projects:** all code and prompts must be original for this
  competition.
- **No unverified claims:** do not claim a feature works, a test passes, or a model
  is available unless it was run and verified in this repository.
- **No network dependence in unit tests.** Mock Gemini and external services.
- **No secrets in git.** `.env` is ignored; `.env.example` contains placeholders
  only. Use the central `Settings` object, not scattered `os.getenv` calls.
- **No real transactions.** Do not add code that sends email, contacts vendors,
  submits forms, or writes to external procurement systems.
- **Synthetic data only in the repository.** Any demo pack must be traceable to the
  synthetic dataset folder and labeled as such.

## 9. Coding conventions

- Type hints on all public functions; Google-style docstrings for non-trivial code.
- Pydantic models for all boundaries. Return typed objects internally.
- Stable, machine-readable error codes; never leak stack traces or secrets to API or
  MCP callers.
- Prefer pure functions for calculation and policy rules so they are easy to test.
- Keep modules focused. Business logic belongs in `services/`, not route handlers or
  MCP decorators.
- Log a correlation/run ID for every agent invocation.
- Use `logger.exception` only where the stack trace is safe and useful.
- Tests: arrange/act/assert, one behavior per test, deterministic inputs, no sleeps.
- Formatting/linting target: Ruff, 100-character lines.

## 10. Definition of done for every phase

A phase is complete only when all of the following are true:

1. The phase acceptance criteria in `ROADMAP.md` are met.
2. Unit tests cover the new deterministic behavior and edge cases.
3. Contract tests prove the JSON boundary validates and rejects malformed input.
4. Evidence references are validated against supplied inputs.
5. Confidence and escalation behavior is tested, including missing-evidence paths.
6. Telemetry records latency, tokens, and estimated cost for model calls.
7. No secrets, fabricated facts, or real procurement actions were introduced.
8. The feature runs on Windows PowerShell and the documented commands pass.
9. Documentation is updated with honest implemented/not-implemented status.
10. `pytest` passes with no network access required.

## 11. Local commands (PowerShell)

```powershell
# Create and use the virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# Install the project and development tools
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"

# Run the API
python -m procureguard

# Run tests
python -m pytest

# Run lint checks
python -m ruff check .
```

If PowerShell blocks activation, use the interpreter directly:

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pytest
```

## 12. Current status, scope, and guardrails

Track 03 work is divided into six independently callable agents plus shared
infrastructure:

- Document Intelligence extracts deterministic facts with page evidence and an
  optional configuration-gated Gemini path. Model facts are accepted only when their
  quote exists in supplied page text.
- Bid Leveling normalizes units/currency, computes Decimal evaluated totals including
  tax, freight, and excluded scope, and ranks only eligible bids.
- Specification & Submittal Compliance checks minimum, maximum, exclusive, exact, and
  tolerance rules, marks missing responses unverifiable, and detects contradictions.
- Schedule & Delivery Risk validates the dependency graph, detects cycles and missing
  tasks, and computes deterministic late-delivery exposure.
- Procurement Governance & Reviewer validates specialist evidence, aggregates
  findings, blocks approval on critical gaps, and returns
  `recommend_for_review` rather than an autonomous award.
- Product Discovery (secondary) filters and scores only supplied catalog entries.

Shared contracts, evidence IDs, deterministic confidence, ingestion, telemetry,
MCP registration, FastAPI routes, LangGraph, SQLite and the Gradio reviewer are
implemented. Document normalization supports labeled text and recognized tables
with explicit commercial and technical fields. Keep arbitrary layouts, OCR,
ambiguous line mappings and contradictory revisions subject to human review.
Product Discovery assesses mandatory and optional catalog attributes with
unit-aware rules. Mitigations link validated supplier, finding and source evidence
where available.

When in doubt: preserve evidence integrity, fail toward human review, and report
only what has actually been verified.
