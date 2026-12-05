# ProcureGuard AI — Development Roadmap

**Challenge:** Kaya AI Grand Challenge 2026, Track 03 — Vertical Agents
**Official brief:** <https://kaya-ai-grand-challenge.devpost.com/>
**Submission deadline:** December 6, 2026, 11:45 PM IST
**Current status:** Phase 1 verified complete on December 5, 2026. Phase 2 has not
started; specialist agents remain unimplemented.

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

- [ ] Every shared model has unit tests for valid and invalid payloads.
- [ ] Findings with dangling evidence IDs are rejected.
- [ ] Confidence is reproducible from the same evidence and validation results.
- [ ] Synthetic data is labeled in filenames, metadata, README, and API responses.
- [ ] No real vendor names, real prices, or real product identifiers are used.
- [ ] Schema version is present in every envelope.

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

- [ ] Extracts text and tables from the synthetic pack deterministically.
- [ ] Every material extracted fact has a valid page/table/row evidence reference.
- [ ] A citation that cannot be matched to source content is rejected.
- [ ] No fabricated vendor, product ID, price, or clause appears in outputs.
- [ ] Missing pages/tables trigger an escalation, not a guess.
- [ ] Token usage, latency, and estimated cost are recorded for model calls.
- [ ] Agent is callable as an independent MCP tool with validated JSON.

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

- [ ] All money math uses `Decimal` and is unit-tested for rounding and edge cases.
- [ ] Known synthetic scenarios produce reproducible rankings.
- [ ] Bids with missing or incompatible line items are not silently ranked.
- [ ] Every ranking claim cites bid evidence.
- [ ] Human review is triggered for material assumptions.
- [ ] Agent is independently callable through MCP with validated JSON.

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

- [ ] Each compliance result maps to a requirement ID and evidence.
- [ ] Missing submittals are marked unverifiable and escalated.
- [ ] Contradictory sources are detected and never averaged into a compliant result.
- [ ] Deterministic rule tests cover pass, fail, and unknown paths.
- [ ] No standard or certification is invented.
- [ ] Agent is independently callable through MCP with validated JSON.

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

- [ ] Date math is deterministic and covered by boundary tests.
- [ ] Negative float and impossible sequences are detected.
- [ ] Risk scores are explainable from named components.
- [ ] Every date and lead time cites evidence.
- [ ] Missing schedule data triggers escalation.
- [ ] Agent is independently callable through MCP with validated JSON.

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

- [ ] Governance cannot approve a case with a blocking escalation.
- [ ] Contradictions between agents are surfaced, not hidden.
- [ ] Every decision is reproducible from persisted evidence and rule versions.
- [ ] Human reviewer actions are recorded with timestamp and rationale.
- [ ] End-to-end synthetic scenario reaches a correct reviewed decision.
- [ ] Graph failure paths fail closed and preserve a safe audit record.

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
| 1 | Five specialist agents, each independently callable via MCP | 3–8 | Not started |
| 2 | Shared validated JSON input/output schemas | 2 | Not started |
| 3 | Document/page/row evidence references on material claims | 2–7 | Not started |
| 4 | Evidence-based confidence scores | 2–7 | Not started |
| 5 | Human escalation for missing/contradictory/insufficient evidence | 2–7 | Not started |
| 6 | No fabricated facts, vendors, IDs, or citations | All | Guardrails in AGENTS.md |
| 7 | Explicitly labeled synthetic procurement datasets | 2 | Not started |
| 8 | Deterministic financial and compliance calculations | 4–7 | Not started |
| 9 | Model, token, cost, and latency tracking | 8 | Config placeholders only |
| 10 | Unseen-input support without hardcoded answers | 3–8 | Not started |
| 11 | Read-only behavior; no real procurement transactions | All | Guardrails in AGENTS.md |
| 12 | Secure environment variables; no committed secrets | 1 | Complete (verified 2026-12-05) |
| 13 | FastAPI service and health endpoint | 1, 8 | Phase 1 complete (verified 2026-12-05) |
| 14 | LangGraph orchestration | 7 | Not started |
| 15 | SQLite persistence | 8 | Not started |
| 16 | Gradio reviewer UI | 8 | Not started |
| 17 | Langfuse observability integration | 8 | Not started |
| 18 | Docker packaging | 8 | Not started |
| 19 | Pytest coverage: unit, contract, integration, end-to-end | 1–8 | Health smoke test only |
| 20 | Documentation, demo script, and honest limitations | 8 | Phase 1 README only |

## MVP cut line

If time is short, the minimum credible submission is:

1. Phases 1–2 complete.
2. Document Intelligence, Bid Leveling, and Governance implemented end-to-end.
3. All five MCP tools registered, with the unimplemented ones returning explicit
   `not_implemented` errors rather than false results.
4. Synthetic dataset, evidence validation, deterministic financial math, escalation,
   telemetry, Docker, and an honest README.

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
