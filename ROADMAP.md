# ProcureGuard AI — Development Roadmap

**Challenge:** Kaya AI Grand Challenge 2026, Track 03 — Vertical Agents
**Official brief:** <https://kaya-ai-grand-challenge.devpost.com/>
**Submission deadline:** December 6, 2026, 11:45 PM IST
**Current status (December 7, 2026, verified):** Phases 1-2 verified. Phase 3 deterministic
Document Intelligence is implemented; Gemini-assisted extraction was verified live (limited paid calls) with
gemini-3.5-flash-lite (partial provider failures handled safely). Phases 4-5 specialist services and
LangGraph workflow are implemented. Phase 6 MCP server (7 read-only tools, real FastMCP in-process client tests
and external stdio client demo) and FastAPI analysis/dataset/run/review/upload routes are implemented.
Phase 7 SQLite persistence and local telemetry are implemented; Langfuse integration code is implemented/config-gated
(external dashboard/export not verified). Gradio reviewer UI (6 tabs) is implemented and UI rendering/field-mapping
defects were resolved. Dockerfile/docker-compose are provided; Docker image build/runtime not verified.
Local verification: 140 passed, 1 warning (non-blocking third-party FastAPI/OpenTelemetry deprecation),

uff check . pass, 
uff format --check . pass, pip check no broken requirements.
Deterministic evaluation: 8/8 scenarios passed (docs/evaluation-report.md).
Live Gemini recorded (full workflow, Gemini-assisted): 5 model calls attempted, 970 input tokens, 2222 output tokens,
estimated cost USD 0.005846; partial provider failures handled safely. Separate Document Intelligence Gemini-assisted
run latency: 36.57 seconds (recorded). Full-workflow latency not separately recorded. No direct Kaya Amber integration tested.

The roadmap is ordered by dependency, not by calendar. Each phase has a gate: do
not start the next phase until the acceptance criteria are verified. In the final
24 hours, protect the last verified end-to-end path and cut optional polish rather
than adding unverified infrastructure.

---

## Phase 1 — Foundation, configuration, and health

**Goal:** Create a reliable, inspectable Python 3.12 foundation on Windows PowerShell
with safe configuration and a working FastAPI health endpoint.

**Deliverables**

- Modular `src` layout with packages for API, agents, core, MCP server, observability,
  schemas, and services.
- `pyproject.toml`, pinned `requirements.txt`, development requirements, `.gitignore`,
  `.env.example`.
- Central Pydantic Settings module with safe defaults, secret redaction, configurable
  Gemini model, and path settings.
- FastAPI application factory and `/health` endpoint.
- Smoke test for `/health`.
- Local virtual environment and verified test run.

**Acceptance criteria**

- [x] `python -m pytest` passes the health smoke test.
- [x] The application imports and starts without a Gemini API key.
- [x] `/health` returns HTTP 200 with service, version, environment, UTC timestamp,
      and a non-sensitive Gemini configuration flag.
- [x] No secret values or real credentials exist in tracked files.
- [x] The repository has the documented modular structure and README quickstart.
- [x] Works with Windows PowerShell commands documented in `AGENTS.md`.

**Verification commands**

```powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -c "from procureguard.main import app; print(app.title)"
```

**Phase 1 verification evidence (December 5, 2026)**

- **Environment:** Windows PowerShell, Python 3.12.0, local `.venv`.
- **Dependency installation:** `python -m pip install -e ".[dev]"` succeeded;
  `pip install gradio==6.33.0` added the UI dependency discovered during final stack
  review; manifests are now aligned; `python -m pip check` reported no broken
  requirements.
- **Verified direct versions:** FastAPI 0.165.1, Uvicorn 0.55.0, Pydantic 2.14.4,
  pydantic-settings 2.16.4, google-genai 3.7.0, LangGraph 1.2.25, FastMCP 4.2.7,
  PyMuPDF 1.28.2, pandas 2.3.3, Langfuse 5.3.0, python-multipart 0.0.34, Gradio
  6.33.0, httpx 0.29.0, pytest 9.2.0, pytest-cov 7.1.0, Ruff 0.17.6. Exact pins are
  recorded in `pyproject.toml`, `requirements.txt`, and `requirements-dev.txt`.
- **Import verification:** FastAPI, Pydantic, pydantic-settings, google-genai,
  LangGraph, FastMCP, PyMuPDF, pandas, Langfuse, Gradio, Uvicorn, and httpx imported
  successfully. PyMuPDF emits a non-blocking notice that `import fitz` is
  deprecated in favor of `import pymupdf`; project code will use `pymupdf`.
- **Tests:** `python -m pytest -q` → **1 passed in 2.65s** (latest run). The only
  warning is a third-party FastAPI/OpenTelemetry deprecation warning, not project
  code.
- **Lint:** `ruff check .` → all checks passed. `ruff format --check .` → 27 files
  already formatted.
- **Runtime:** Uvicorn on `127.0.0.1:8010`; `GET /health` → **HTTP 200** with
  `{"status":"ok","service":"ProcureGuard AI","version":"0.1.0",...}`;
  `GET /` → **HTTP 200** with service metadata.
- **Configuration:** `.env.example` loads without credentials; blank secrets become
  unconfigured; the `GOOGLE_API_KEY` alias works; `SecretStr` redacts values from
  `repr`.
- **Security:** 41 project files scanned for credential-like patterns, with no hits;
  no local `.env` exists; `.env` and `.venv/` are ignored; `.env.example` is tracked.
- **Blockers:** none for Phase 1. Phase 2 has not been started.

---

## Phase 2 — Shared schemas, evidence ledger, confidence, and synthetic data

**Goal:** Lock the cross-agent contracts before any agent logic exists.

**Deliverables**

- Shared Pydantic models: request/result envelopes, `EvidenceRef`, `Finding`,
  `Confidence`, `Escalation`, `Telemetry`, `ErrorEnvelope`.
- Schema versioning and strict validation.
- Evidence ledger that stores references by stable ID and validates that findings
  only cite evidence present in the request.
- Deterministic confidence calculator with documented components and weights.
- Human-escalation reason-code taxonomy.
- Explicitly labeled synthetic procurement dataset: at least one project pack with
  a specification, three synthetic bids, submittals, and schedule/lead-time data.
- Dataset README and metadata proving all vendors, IDs, and prices are fictional.
- Contract-test harness and JSON fixtures.

**Acceptance criteria**

- [x] Every shared model has unit tests for valid and invalid payloads.
- [x] Findings with dangling evidence IDs are rejected.
- [x] Confidence is reproducible from the same evidence and validation results.
- [x] Synthetic data is labeled in filenames, metadata, README, and service payloads.
- [x] No real vendor names, real prices, or real product identifiers are used.
- [x] Schema version is present in every request/result/error envelope.

**Phase 2 verification evidence (December 5, 2026)**

- Contracts: pydantic v2 `StrictModel` with `extra="forbid"`, `Decimal` money/rates,
  timezone-aware UTC timestamps, `SCHEMA_VERSION = "1.0.0"`.
- Evidence ledger: stable document/page/table/row/line/field IDs, duplicate rejection,
  locator and quote validation, and dangling-citation rejection on agent results.
- Confidence: fixed weights (0.30 source completeness, 0.25 extraction confidence,
  0.25 rule coverage, 0.20 cross-source consistency); model signals are capped by the
  deterministic extraction quality and can never raise the score above it.
- Synthetic pack: `datasets/synthetic/dc-electrical-01/` with RFQ, three supplier
  quotations, nine requirements, submittals, six-task dependent schedule, excluded
  scope, read-only purchase-order records, catalog, and page text. All data is labeled
  synthetic.
- Ingestion: PDF via `import pymupdf`, CSV, XLSX via pandas/openpyxl, JSON, and text;
  tests create real PDF/XLSX fixtures locally with no network.

---

## Phase 3 — Document Intelligence Agent

**Goal:** Turn synthetic procurement PDFs and structured files into evidence-backed
facts without fabrication.

**Deliverables**

- PyMuPDF page extraction with page numbers, text blocks, and table extraction.
- Document classification and metadata extraction.
- Vendor, product, quantity, unit, price, date, and clause extraction.
- Evidence references at document/page/table/row level with normalized IDs.
- Bounded Gemini structured-extraction prompts with configurable model.
- Post-extraction validation: every extracted fact must map to supplied content.
- Unsupported or missing fields become `unknown` plus escalation.

**Acceptance criteria**

- [x] Extracts text and tables from the synthetic pack deterministically.
- [x] Every material extracted fact has a valid page/table/row evidence reference.
- [x] A citation that cannot be matched to source content is rejected.
- [x] No fabricated vendor, product ID, price, or clause appears in outputs.
- [x] Missing pages/tables trigger an escalation, not a guess.
- [x] Token usage, latency, and estimated cost are recorded for model calls.
- [ ] Agent is registered as an independent MCP tool with validated JSON (agent
      function is independently callable now; MCP registration is Phase 8).

**Phase 3 verification evidence (December 5, 2026)**

- Deterministic extraction supports supplier, quotation, product, quantity, unit,
  unit price, dates, standards, clauses, requirements, delivery lead time, and
  currency patterns.
- Optional Gemini extraction uses a Pydantic response schema, and every model fact is
  rejected unless its page exists and its quote appears in supplied page text.
- Malformed model output produces `model_output_rejected`; unmatched quotes produce
  `invalid_evidence`. Neither path invents a fact.
- Deterministic runs report `model_calls=0`, null tokens, and zero estimated cost.
  Model runs report only provider-supplied token counts and configured pricing.

---

## Phase 4 — Bid Leveling Agent

**Goal:** Compare normalized bids with deterministic financial math and transparent
assumptions.

**Deliverables**

- Bid normalization across units, quantities, currency, tax/freight inclusion, and
  scope coverage.
- Deterministic `Decimal`-based extended-price, subtotal, tax, freight, and landed
  total calculations.
- Scope-gap detection and comparability checks.
- Ranking with explicit tie-breaking rules.
- Evidence for every price, quantity, unit, and assumption.
- Escalation for missing prices, incompatible units, unclear currency, or
  contradictory commercial terms.

**Acceptance criteria**

- [x] All money math uses `Decimal` and is unit-tested for rounding and edge cases.
- [x] Known synthetic scenarios produce reproducible rankings.
- [x] Bids with missing or incompatible line items are not silently ranked.
- [x] Every ranking claim cites bid evidence.
- [x] Human review is triggered for material assumptions.
- [ ] Agent is registered through MCP with validated JSON (Python entry point is
      independently callable now; MCP registration is Phase 8).

---

## Phase 5 — Specification & Submittal Compliance Agent

**Goal:** Check synthetic submittals and bid scope against specification requirements
with deterministic rules and explicit uncertainty.

**Deliverables**

- Requirement extraction and stable requirement IDs.
- Rule-based compliance checks for dimensions, materials, certifications, standards,
  quantities, and submittal completeness.
- Compliant / non-compliant / unverifiable / conflicting statuses.
- Cross-document contradiction detection.
- Escalation for missing requirements, missing submittals, ambiguous standards, or
  unsupported claims.
- Review-ready compliance matrix with evidence.

**Acceptance criteria**

- [x] Each compliance result maps to a requirement ID and evidence.
- [x] Missing submittals are marked unverifiable and escalated.
- [x] Contradictory sources are detected and never averaged into a compliant result.
- [x] Deterministic rule tests cover pass, fail, and unknown paths.
- [x] No standard or certification is invented.
- [ ] Agent is registered through MCP with validated JSON (Python entry point is
      independently callable now; MCP registration is Phase 8).

---

## Phase 6 — Schedule & Delivery Risk Agent

**Goal:** Quantify delivery and schedule risk from lead times, milestones, and
procurement constraints.

**Deliverables**

- Milestone and lead-time normalization with timezone-aware dates.
- Deterministic float/slack and delivery-window calculations.
- Risk scoring based on missing dates, negative slack, lead-time variance, and
  schedule conflicts.
- Explanation of exposure and assumptions with evidence.
- Escalation for missing dates, impossible sequences, or unsupported lead-time
  claims.

**Acceptance criteria**

- [x] Date math is deterministic and covered by boundary tests.
- [x] Negative float and impossible sequences are detected.
- [x] Risk scores are explainable from named components.
- [x] Every date and lead time cites evidence.
- [x] Missing schedule data triggers escalation.
- [ ] Agent is registered through MCP with validated JSON (Python entry point is
      independently callable now; MCP registration is Phase 8).

---

## Phase 7 — Governance & Reviewer Agent with human escalation

**Goal:** Aggregate specialist findings, enforce procurement policy, and route cases
to a human reviewer with an auditable decision.

**Deliverables**

- LangGraph workflow: intake → document intelligence → bid leveling → compliance →
  schedule risk → governance → human-review gate.
- Deterministic policy rules and approval thresholds.
- Contradiction and completeness checks across specialist outputs.
- Overall readiness decision: approved / approved-with-conditions / needs-review /
  blocked.
- Human-review queue with reason codes and missing-evidence requests.
- Immutable audit event log.
- Reviewer decision capture and final structured report.

**Acceptance criteria**

- [x] Governance cannot approve a case with a blocking escalation.
- [x] Contradictions between agents are surfaced, not hidden.
- [ ] Every decision is reproducible from persisted evidence and rule versions
      (deterministic in memory; SQLite persistence is Phase 8).
- [ ] Human reviewer actions are recorded with timestamp and rationale.
- [ ] End-to-end synthetic scenario reaches a correct reviewed decision (it reaches a
      deterministic `recommend_for_review`; reviewer capture is Phase 8).
- [ ] Graph failure paths fail closed and preserve a safe audit record (the plain
      deterministic workflow fails closed; LangGraph plus audit persistence is Phase 8).

**Phase 4–7 verification evidence (December 5, 2026)**

- Bid Leveling computes evaluated totals as priced included lines + applicable tax +
  applicable freight + explicitly excluded scope. Synthetic totals are Atlas
  `786,487.50 USD`, Cobalt `813,200.00 USD`; Beacon is not rankable because its
  switchgear line has no price. Atlas ranks lowest but is not recommended because of
  mandatory compliance failures.
- Compliance finds Atlas non-compliant on ATS transfer time (`120 ms` > `100 ms`) and
  contradictory on transformer impedance (submittal `5.75` versus quotation note
  `5.90`). Beacon is non-compliant on UPS efficiency and impedance and is missing a
  switchgear response. Cobalt has no mandatory violations on the supplied submittal.
- Schedule Risk computes Atlas promised `2027-04-06` (22 days late), Beacon
  `2027-06-01` (late), and Cobalt `2027-03-09` (on time) against `2027-03-15`, and
  propagates downstream task exposure through the dependency graph.
- Governance recommends Cobalt for **human review** despite Atlas's lower evaluated
  price. It never approves, never issues a purchase order, and rejects non-read-only
  purchase-order records or transaction-execution requests.
- Product Discovery searches only supplied catalog entries, labels synthetic data,
  and returns `no_catalog_match` rather than inventing a product.

---

## Phase 8 — MCP/API integration, observability, UI, Docker, and submission hardening

**Goal:** Deliver the complete, independently callable, demonstrable submission.

**Deliverables**

- FastMCP server exposing all five specialist tools plus a governance workflow tool.
- MCP tool discovery documentation and an external demo client.
- FastAPI endpoints for health, analysis, evidence, escalations, and reports.
- Langfuse tracing plus local telemetry fallback for model, tokens, cost, and latency.
- SQLite persistence for runs, evidence, escalations, and reviewer decisions.
- Gradio reviewer console for evidence inspection and human decisions.
- Dockerfile and Docker Compose run path.
- End-to-end tests against the labeled synthetic pack.
- README, architecture diagram, MCP contract, evidence/confidence methodology,
  security notes, limitations, and honest demo script.
- Devpost submission text, screenshots, and verified demo recording.

**Acceptance criteria**

- [ ] An external MCP client can discover and call each specialist independently.
- [ ] All tool inputs/outputs validate against shared schemas; malformed inputs return
      structured errors.
- [ ] One full synthetic scenario runs end-to-end with evidence and escalation.
- [ ] Telemetry shows tokens, estimated cost, and latency per model call.
- [ ] Langfuse failure does not break analysis (local fallback works).
- [ ] Docker image builds and the health check passes inside the container.
- [ ] `pytest` passes, including contract and end-to-end tests.
- [ ] No secrets, real transactions, or fabricated facts exist in the repository or
      demo.
- [ ] README clearly labels synthetic data and states what is and is not implemented.

---

## Mandatory hackathon deliverables checklist

| # | Deliverable | Target phase | Status |
|---|---|---|---|
| 1 | Five specialist agents, each independently callable via MCP | 3–8 | Python entry points complete; MCP registration pending |
| 2 | Shared validated JSON input/output schemas | 2 | Complete (verified 2026-12-05) |
| 3 | Document/page/row evidence references on material claims | 2–7 | Complete (verified 2026-12-05) |
| 4 | Evidence-based confidence scores | 2–7 | Complete (verified 2026-12-05) |
| 5 | Human escalation for missing/contradictory/insufficient evidence | 2–7 | Complete (verified 2026-12-05) |
| 6 | No fabricated facts, vendors, IDs, or citations | All | Guardrails and tests (verified 2026-12-05) |
| 7 | Explicitly labeled synthetic procurement datasets | 2 | Complete (verified 2026-12-05) |
| 8 | Deterministic financial and compliance calculations | 4–7 | Complete (verified 2026-12-05) |
| 9 | Model, token, cost, and latency tracking | 8 | Local telemetry complete; Langfuse pending |
| 10 | Unseen-input support without hardcoded answers | 3–8 | Tested with unseen pack/suppliers (verified 2026-12-05) |
| 11 | Read-only behavior; no real procurement transactions | All | Guardrails and tests (verified 2026-12-05) |
| 12 | Secure environment variables; no committed secrets | 1 | Complete (verified 2026-12-05) |
| 13 | FastAPI service and health endpoint | 1, 8 | Phase 1 complete; analysis endpoints pending |
| 14 | LangGraph orchestration | 7 | Plain deterministic workflow complete; LangGraph pending |
| 15 | SQLite persistence | 8 | Not started |
| 16 | Gradio reviewer UI | 8 | Not started |
| 17 | Langfuse observability integration | 8 | Not started |
| 18 | Docker packaging | 8 | Not started |
| 19 | Pytest coverage: unit, contract, integration, end-to-end | 1–8 | 108 tests passing (verified 2026-12-05) |
| 20 | Documentation, demo script, and honest limitations | 8 | README/ROADMAP/AGENTS updated; demo script pending |

## MVP cut line

If time is short, the minimum credible submission is:

1. Phases 1–2 complete.
2. Document Intelligence, Bid Leveling, Compliance, Schedule Risk, and Governance
   implemented end-to-end (complete as Python services on December 5, 2026).
3. All five specialist agents plus Product Discovery registered as MCP tools, with
   malformed requests returning structured errors rather than fabricated results.
4. Synthetic dataset, evidence validation, deterministic financial math, escalation,
   telemetry, Docker, and an honest README. Docker and MCP registration remain to do.

Never replace a missing agent with a fabricated answer just to make a demo look
complete.

## Cross-phase risks and mitigations

| Risk | Mitigation |
|---|---|
| Gemini model/key unavailable | Configurable model; start without a key; deterministic fallbacks and clear errors; mock model tests. |
| Hallucinated citations | Evidence ID validation; reject unmatched quotes; require source spans. |
| Inconsistent agent contracts | Phase 2 shared schemas and contract tests before agent work. |
| Financial rounding disputes | `Decimal`, explicit rounding policy, golden tests. |
| Time lost to infrastructure | SQLite + local files first; Docker and Langfuse last. |
| Windows path/encoding issues | `pathlib`, UTF-8 settings, PowerShell commands tested. |
| Demo overclaiming | README status table and explicit not-implemented errors. |
