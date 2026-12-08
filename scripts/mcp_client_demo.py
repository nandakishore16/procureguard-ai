r"""External MCP stdio client example for ProcureGuard AI.

Usage (Windows PowerShell, from repo root, venv activated):
  .\.venv\Scripts\python.exe scripts/mcp_client_demo.py

This starts the ProcureGuard MCP server as a subprocess over stdio and invokes
real MCP tools. Stdout is reserved for MCP protocol by the server.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from fastmcp import Client
from fastmcp.client.transports import StdioTransport

from procureguard.services.ingestion import ingest_file


def _display_result(label: str, data: dict) -> dict:
    result = data["result"]
    governance = result["payload"]["governance"]
    print(f"\n{label}")
    print(" status:", result["status"])
    print(" recommendation:", governance["recommendation"])
    print(" recommended_supplier:", governance["recommended_supplier_id"])
    print(" human_review_required:", governance["human_review_required"])
    print(" synthetic:", result["synthetic"])
    print(" escalations:", len(result["escalations"]))
    print(" workflow latency ms:", result["telemetry"]["latency_ms"])
    return governance


async def main() -> None:
    """Run bundled and uploaded-document assessments over external MCP stdio."""
    repo = Path(__file__).resolve().parents[1]
    fixture = repo / "datasets" / "synthetic" / "evaluation-holdout" / "synthetic-holdout.json"
    sources = json.loads(fixture.read_text(encoding="utf-8"))["sources"]
    with TemporaryDirectory(prefix="procureguard-mcp-demo-") as directory:
        demo_root = Path(directory)
        documents = []
        for name, source in sources.items():
            path = demo_root / name
            path.write_text(source, encoding="utf-8")
            documents.append(ingest_file(path, synthetic=True).model_dump(mode="json"))

        env = dict(os.environ)
        env["PYTHONPATH"] = str(repo / "src") + os.pathsep + env.get("PYTHONPATH", "")
        env["DATABASE_URL"] = f"sqlite:///{(demo_root / 'mcp.db').as_posix()}"
        env["LANGFUSE_ENABLED"] = "false"
        transport = StdioTransport(
            command=sys.executable,
            args=["-m", "procureguard.mcp_server"],
            env=env,
            cwd=str(repo),
        )
        async with Client(transport) as client:
            tools = await client.list_tools()
            print("DISCOVERED TOOLS")
            for tool in tools:
                print(f" - {tool.name}")

            bundled = await client.call_tool(
                "run_procurement_assessment",
                {"dataset_id": "dc-electrical-01", "run_id": "mcp-external-demo"},
            )
            uploaded = await client.call_tool(
                "run_procurement_assessment",
                {"documents": documents, "run_id": "mcp-external-documents"},
            )
            baseline = _display_result("BUNDLED SYNTHETIC DATASET", bundled.data)
            document_case = _display_result("INGESTED SYNTHETIC UPLOADS", uploaded.data)
            assert baseline["recommended_supplier_id"] == "SUP-COBALT"
            assert document_case["recommended_supplier_id"] == "SYN-SUP-FEN"
            assert document_case["human_review_required"]


if __name__ == "__main__":
    asyncio.run(main())
