# ProcureGuard AI

Evidence-backed multi-agent construction procurement intelligence for the
**Kaya AI Grand Challenge 2026, Track 03 — Vertical Agents**.

> **Current status (December 5, 2026):** shared contracts, evidence ledger,
> deterministic confidence, document ingestion, a labeled synthetic procurement pack,
> and six independently callable Python agents are implemented and tested. MCP tool
> registration, FastAPI analysis routes, LangGraph orchestration, persistence,
> observability dashboards, reviewer UI, and Docker packaging are **not implemented
> yet**. See `ROADMAP.md`.

## What this project is

ProcureGuard AI is a read-only decision-support platform whose six specialist agents
are designed to be exposed to external AI agents through MCP:

1. Document Intelligence
2. Bid Leveling
3. Specification & Submittal Compliance
4. Schedule & Delivery Risk
5. Procurement Governance & Reviewer
6. Product Discovery (secondary catalog lookup)

Every material claim carries document/page/row evidence, confidence derived from
evidence completeness, and an explicit human-escalation path for missing or
contradictory information. All bundled procurement data is synthetic and clearly
labeled. The platform never contacts vendors, issues purchase orders, or performs real
procurement transactions.

## Requirements

- Python 3.12
- Windows PowerShell (primary development environment)
- No Gemini API key is required for the health check, the deterministic agents, or the
  test suite. Configure Gemini only to exercise the optional extraction path.

## Quickstart (PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
python -m pip install -e ".[dev]"

Copy-Item .env.example .env   # optional; leave secrets blank locally
python -m pytest
python -m procureguard
```

If script execution is restricted, call the venv interpreter directly:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m procureguard
```

Then open <http://127.0.0.1:8000/health> or
<http://127.0.0.1:8000/docs>.

Example health response:

```json
{
  "status": "ok",
  "service": "ProcureGuard AI",
  "version": "0.1.0",
  "environment": "development",
  "gemini_configured": false,
  "timestamp": "2026-12-05T12:00:00Z"
}
```

## Synthetic analysis example (PowerShell)

```powershell
.\.venv\Scripts\python.exe -c "from procureguard.services.dataset import load_synthetic_pack; from procureguard.services.workflow import run_workflow; result = run_workflow(load_synthetic_pack(), run_id='demo'); print(result.status.value); print(result.payload['governance']['recommendation'], result.payload['governance']['recommended_supplier_id'])"
```

The bundled pack is synthetic and must not be treated as real supplier or project
data. See `datasets/synthetic/dc-electrical-01/README.md` for the scenario notes.

## Repository layout

```text
src/procureguard/
├── api/            # FastAPI routes
├── agents/         # Six independently callable agent packages
├── core/           # Errors and shared infrastructure
├── mcp_server/     # FastMCP server (not registered yet)
├── observability/  # Local deterministic telemetry (Langfuse pending)
├── schemas/        # Shared Pydantic contracts
├── services/       # Deterministic engines and workflow composition
├── config.py       # Central environment-backed settings
└── main.py         # FastAPI application factory

datasets/synthetic/dc-electrical-01/   # Labeled synthetic procurement pack
tests/unit/                            # Contract, evidence, agent, and workflow tests
```

## Documentation

- `AGENTS.md` — requirements, architecture principles, coding and security rules.
- `ROADMAP.md` — eight development phases, acceptance criteria, deliverables.
- `.env.example` — safe configuration template.

## Data and safety

- Only synthetic procurement datasets will be committed, and they will be labeled
  as synthetic in files, metadata, UI, and API output.
- `.env` and all real credentials are git-ignored. Never commit secrets.
- MCP tools are analysis-only and expose no transaction or vendor-contact capability.
- Outputs are decision support and require human review for unresolved evidence.

## License / competition note

Original work created for the Kaya AI Grand Challenge 2026. No third-party project
code is included.
