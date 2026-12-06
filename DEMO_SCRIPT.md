# ProcureGuard AI - 5 Minute Demo Script

## 0:00-0:30 Problem
- Construction procurement decisions fail on messy evidence: inconsistent bids, missing prices/scope, non-compliant submittals, delivery slips.
- ProcureGuard is read-only decision support: it produces evidence-backed recommendations and escalates to humans. No POs, no vendor contact.

## 0:30-1:15 Architecture / agents
- Show 6 specialist agents: Document Intelligence, Bid Leveling, Compliance, Schedule & Delivery Risk, Product Discovery, Governance & Reviewer.
- Emphasize: independently callable via MCP; validated JSON; deterministic core; evidence IDs; fail-closed human review.

## 1:15-2:30 Live assessment (Gradio UI - Assessment tab)
- Start UI: `.\.venv\Scripts\python.exe -m procureguard.ui` (http://127.0.0.1:7860).
- Load synthetic dataset `dc-electrical-01` (labeled synthetic).
- Run LangGraph assessment.
- Show summary: status escalated, recommendation `recommend_for_review`, recommended supplier `SUP-COBALT`, human review required, confidence/metrics.

## 2:30-3:15 Evidence and bid/compliance/risk
- Bid Analysis tab: quoted vs evaluated totals, tax/freight/additional scope, ineligible bid and missing-price reason.
- Compliance & Risk tab: requirement matrix (pass/fail/unverifiable), mandatory violation; delivery variance/late impact.
- Evidence & Human Review tab: open finding/escalation JSON, evidence index with document/page/row/quote. Point out blocking vs non-blocking escalations.

## 3:15-4:00 Human review + observability
- Record advisory review decision (accept/reject/request more info) with reviewer identity and rationale.
- Agent Observability tab: persisted run history, timeline/events, latency, model calls/tokens/cost (unavailable shown as unavailable; deterministic run shows model_calls=0).

## 4:00-4:40 MCP interoperability
- Run external MCP client: `.\.venv\Scripts\python.exe scripts/mcp_client_demo.py`.
- Show 7 discovered tools and real `run_procurement_assessment` result over stdio MCP protocol.
- Mention FastAPI endpoints (`/docs`) use same validated services.

## 4:40-5:00 Close
- Safety: synthetic data labeled, secrets external, no autonomous procurement actions.
- Limits stated honestly: live Gemini/Langfuse export/Docker runtime not verified in this session; local deterministic path verified.
