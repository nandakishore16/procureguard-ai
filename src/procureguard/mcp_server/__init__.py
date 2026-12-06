"""FastMCP server and tool registration.

Each specialist agent is exposed as an independently discoverable MCP tool. The
tools are analysis-only; no real procurement transaction is possible.
"""

from procureguard.mcp_server.server import create_mcp_server, main

__all__ = ["create_mcp_server", "main"]
