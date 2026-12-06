r"""External MCP stdio client example for ProcureGuard AI.

Usage (Windows PowerShell, from repo root, venv activated):
  .\.venv\Scripts\python.exe scripts/mcp_client_demo.py

This starts the ProcureGuard MCP server as a subprocess over stdio and invokes
real MCP tools. Stdout is reserved for MCP protocol by the server.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

from fastmcp import Client
from fastmcp.client.transports import StdioTransport


async def main() -> None:
    repo = Path(__file__).resolve().parents[1]
    python = sys.executable
    env = dict(os.environ)
    # Ensure src is importable when running from source checkout.
    env["PYTHONPATH"] = str(repo / "src") + os.pathsep + env.get("PYTHONPATH", "")
    transport = StdioTransport(
        command=python,
        args=["-m", "procureguard.mcp_server"],
        env=env,
        cwd=str(repo),
    )
    async with Client(transport) as client:
        tools = await client.list_tools()
        print("TOOLS:")
        for t in tools:
            print(f" - {t.name}")

        result = await client.call_tool(
            "run_procurement_assessment",
            {"dataset_id": "dc-electrical-01", "run_id": "mcp-external-demo"},
        )
        data = result.data
        r = data["result"] if isinstance(data, dict) and "result" in data else data
        gov = r["payload"]["governance"]
        print("\nASSESSMENT:")
        print(" status:", r["status"])
        print(" recommendation:", gov["recommendation"])
        print(" recommended_supplier:", gov["recommended_supplier_id"])
        print(" human_review_required:", gov["human_review_required"])
        print(" synthetic:", r["synthetic"])
        print(" escalations:", len(r["escalations"]))


if __name__ == "__main__":
    asyncio.run(main())
