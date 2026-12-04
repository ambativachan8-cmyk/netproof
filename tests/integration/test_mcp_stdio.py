"""End-to-end MCP: a real MCP client spawns `netproof mcp` over stdio and verifies a change
in the live twin. This is the same path Claude Code, Cursor or MCP Inspector would use."""

import asyncio
import os
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.lab
ROOT = Path(__file__).resolve().parents[2]


def test_agent_verifies_change_over_mcp_stdio():
    pytest.importorskip("mcp")
    from mcp.client.client import Client
    from mcp.client.stdio import StdioServerParameters

    params = StdioServerParameters(
        command=sys.executable, args=["-m", "netproof.mcp_server"], cwd=str(ROOT),
        env={**os.environ, "NETPROOF_LAB": "containerlab", "NETPROOF_ROOT": str(ROOT)})
    change = (ROOT / "changes" / "03-ospf-cost-path-shift.yaml").read_text()

    async def run():
        async with Client(params, read_timeout_seconds=600) as client:
            verdict = await client.call_tool("verify_change", {"change_yaml": change})
            evidence = await client.call_tool(
                "get_evidence", {"evidence_id": verdict.structured_content["evidence_id"]})
            return verdict.structured_content, evidence.structured_content

    verdict, evidence = asyncio.run(run())
    assert verdict["verdict"] == "BLOCK"
    assert [c["name"] for c in verdict["failed_checks"]] == ["h1-internet-uses-direct-uplink"]
    assert evidence["observation"]["after"]["route_lookups"]   # raw FRR RIB lookups recorded
