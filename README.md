# ProcureGuard AI

Evidence-backed multi-agent construction procurement intelligence for the
**Kaya AI Grand Challenge 2026, Track 03 — Vertical Agents**.

> **Phase 1 status:** foundation only. The repository currently provides application
> configuration, a FastAPI health endpoint, and a smoke test. The five specialist
> agents, MCP tools, LangGraph workflow, persistence, observability, and reviewer UI
> are **not implemented yet**. See `ROADMAP.md`.

## What this project will be

ProcureGuard AI is a read-only decision-support platform that will let external AI
agents call five specialist procurement agents through MCP:

1. Document Intelligence
2. Bid Leveling
3. Specification & Submittal Compliance
4. Schedule & Delivery Risk
5. Procurement Governance & Reviewer

Every material claim will carry document/page/row evidence, confidence derived from
evidence completeness, and an explicit human-escalation path for missing or
contradictory information. All bundled procurement data will be synthetic and
clearly labeled. The platform will never contact vendors, issue purchase orders, or
perform real procurement transactions.

## Requirements

- Python 3.12
- Windows PowerShell (primary development environment)
- No Gemini API key is required for the Phase 1 health check or tests.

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

## Repository layout

```text
src/procureguard/
├── api/            # FastAPI routes
├── agents/         # Five specialist agent packages (placeholders in Phase 1)
├── core/           # Logging and shared infrastructure
├── mcp_server/     # FastMCP server (future phase)
├── observability/  # Telemetry and Langfuse adapters (future phase)
├── schemas/        # Shared Pydantic contracts (future phase)
├── services/       # Deterministic engines and orchestration (future phase)
├── config.py       # Central environment-backed settings
└── main.py         # FastAPI application factory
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
