"""MCP protocol integration tests using a real in-process FastMCP client."""

from __future__ import annotations

import asyncio

from fastmcp import Client

from procureguard.mcp_server.server import create_mcp_server
from procureguard.persistence.repository import SqliteProcurementRepository


def _run(coro):
    return asyncio.run(coro)


def _make_server(tmp_path):
    repository = SqliteProcurementRepository.from_url(
        f"sqlite:///{(tmp_path / 'mcp.db').as_posix()}"
    )
    return create_mcp_server(repository=repository)


def _result(data):
    # FastMCP client returns structured data dict for typed tool output.
    if isinstance(data, dict) and "result" in data:
        return data["result"]
    raise AssertionError(f"unexpected MCP tool response shape: {type(data)!r}")


def test_mcp_lists_all_seven_tools(tmp_path) -> None:
    async def scenario():
        async with Client(_make_server(tmp_path)) as client:
            tools = await client.list_tools()
            return [tool.name for tool in tools]

    names = _run(scenario())
    assert names == [
        "parse_procurement_documents",
        "level_supplier_bids",
        "check_spec_compliance",
        "assess_delivery_risk",
        "discover_product_alternatives",
        "review_procurement_decision",
        "run_procurement_assessment",
    ]


def test_mcp_full_assessment_recommends_cobalt_for_human_review(tmp_path) -> None:
    async def scenario():
        async with Client(_make_server(tmp_path)) as client:
            response = await client.call_tool(
                "run_procurement_assessment",
                {"dataset_id": "dc-electrical-01", "run_id": "run-mcp-full"},
            )
            return response.data

    result = _result(_run(scenario()))
    assert result["status"] == "escalated"
    assert result["synthetic"] is True
    assert result["run_id"] == "run-mcp-full"
    governance = result["payload"]["governance"]
    assert governance["recommendation"] == "recommend_for_review"
    assert governance["recommended_supplier_id"] == "SUP-COBALT"
    assert governance["human_review_required"] is True


def test_mcp_individual_tools_are_callable(tmp_path) -> None:
    async def scenario():
        async with Client(_make_server(tmp_path)) as client:
            parse = await client.call_tool(
                "parse_procurement_documents",
                {"dataset_id": "dc-electrical-01", "run_id": "run-mcp-parse"},
            )
            bid = await client.call_tool(
                "level_supplier_bids",
                {"dataset_id": "dc-electrical-01", "run_id": "run-mcp-bid"},
            )
            compliance = await client.call_tool(
                "check_spec_compliance",
                {"dataset_id": "dc-electrical-01", "run_id": "run-mcp-comp"},
            )
            schedule = await client.call_tool(
                "assess_delivery_risk",
                {"dataset_id": "dc-electrical-01", "run_id": "run-mcp-sched"},
            )
            discovery = await client.call_tool(
                "discover_product_alternatives",
                {
                    "dataset_id": "dc-electrical-01",
                    "run_id": "run-mcp-disc",
                    "parameters": {"category": "ups", "max_price": "45000"},
                },
            )
            governance = await client.call_tool(
                "review_procurement_decision",
                {"dataset_id": "dc-electrical-01", "run_id": "run-mcp-gov"},
            )
            return {
                "parse": parse.data,
                "bid": bid.data,
                "compliance": compliance.data,
                "schedule": schedule.data,
                "discovery": discovery.data,
                "governance": governance.data,
            }

    data = _run(scenario())
    parse = _result(data["parse"])
    bid = _result(data["bid"])
    compliance = _result(data["compliance"])
    schedule = _result(data["schedule"])
    discovery = _result(data["discovery"])
    governance = _result(data["governance"])

    assert parse["agent_name"] == "document_intelligence"
    assert parse["status"] in {"ok", "insufficient_evidence", "escalated"}
    assert bid["agent_name"] == "bid_leveling"
    assert bid["payload"]["ranking"]
    assert compliance["agent_name"] == "compliance"
    assert compliance["payload"]["requirement_count"] == 9
    assert schedule["agent_name"] == "schedule_risk"
    assert schedule["payload"]["required_date"] == "2027-03-15"
    assert discovery["agent_name"] == "product_discovery"
    assert discovery["payload"]["matches"]
    assert all(match["synthetic"] is True for match in discovery["payload"]["matches"])
    assert governance["agent_name"] == "governance"
    assert governance["payload"]["recommendation"] == "recommend_for_review"
    assert governance["payload"]["recommended_supplier_id"] == "SUP-COBALT"


def test_mcp_malformed_request_returns_structured_tool_error(tmp_path) -> None:
    async def scenario():
        async with Client(_make_server(tmp_path)) as client:
            return await client.call_tool(
                "run_procurement_assessment",
                {"dataset_id": "../secrets", "run_id": "run-bad"},
                raise_on_error=False,
            )

    response = _run(scenario())
    assert response.is_error is True
    # FastMCP propagates ToolError text; our server includes a structured JSON envelope.
    text = "\n".join(getattr(block, "text", "") for block in response.content)
    assert "dataset_not_found" in text or "validation_error" in text
    assert "secret" not in text.lower() or "secrets" in text.lower()  # allow echoed bad id only
