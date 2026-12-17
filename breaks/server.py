"""MCP server: the governed data layer and the break tools, for Claude Desktop or Claude Code.

Run:  python -m breaks.server        (stdio transport)

Like the chat agent, it can propose resolutions but cannot decide them or sign off NAV. People do that in the
web app (Review page) or with `python -m breaks.cli decide`."""
from __future__ import annotations

import json
from typing import Optional

try:  # mcp >= 2
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server

from . import tools as t
from .cases import connect
from .recon import get_break as _get_break, nav_bridge as _nav_bridge

INSTRUCTIONS = """Fund operations reconciliation on synthetic data: our books against the prime broker's statement.
Read data only through these tools; each result names its source datasets. Explain breaks with evidence, propose
resolutions, and say what needs a person. You cannot accept resolutions or sign off NAV. Quote the valuation date."""

mcp = _Server("break-explainer", instructions=INSTRUCTIONS)
_conn = None


def _db():
    global _conn
    if _conn is None:
        _conn = connect()
    return _conn


def _j(x) -> str:
    return json.dumps(x, default=str, indent=1, ensure_ascii=False)


@mcp.tool()
def list_datasets() -> str:
    """The governed catalog: datasets you may read and governed metric names."""
    return _j(t.list_datasets())


@mcp.tool()
def describe_dataset(dataset: str) -> str:
    """A dataset's owner, source system, grain, keys and column definitions."""
    return _j(t.describe_dataset(dataset))


@mcp.tool()
def get_metric_definition(metric: str) -> str:
    """Governed definition of nav, nav_per_unit, break, break_value or materiality."""
    return _j(t.get_metric_definition(metric))


@mcp.tool()
def query_data(sql: str, limit: int = 50) -> str:
    """One read-only SQL SELECT over the governed datasets (table names = dataset names), at most 200 rows."""
    return _j(t.query_data(sql, limit))


@mcp.tool()
def data_quality() -> str:
    """Unique keys, keys present and freshness checks on every dataset."""
    return _j(t.data_quality())


@mcp.tool()
def list_breaks() -> str:
    """Today's breaks, largest first, with materiality and resolution status."""
    return _j(t.list_breaks(conn=_db()))


@mcp.tool()
def get_break(break_id: str) -> str:
    """Both sides of one break, the differences and its value in USD and bps of NAV."""
    return _j(_get_break(break_id))


@mcp.tool()
def explain_break(break_id: str) -> str:
    """The rules engine's cause, side in error, evidence, action, owner and review requirement."""
    return _j(t.explain_break(break_id))


@mcp.tool()
def get_trades(security_id: str) -> str:
    """Today's trades for a security, ours and the prime broker's."""
    return _j(t.get_trades(security_id))


@mcp.tool()
def get_security(security_id: str) -> str:
    """Security master, vendor prices (today and prior day) and corporate actions."""
    return _j(t.get_security(security_id))


@mcp.tool()
def get_cash_activity(currency: str) -> str:
    """Today's cash entries (ledger and prime broker) and open receivables for a currency."""
    return _j(t.get_cash_activity(currency))


@mcp.tool()
def nav_bridge() -> str:
    """Our NAV, the prime broker's, and the bridge between them."""
    return _j(_nav_bridge())


@mcp.tool()
def propose_resolution(break_id: str, cause: str, commentary: str, proposed_action: str,
                       adjustment_usd: Optional[float] = None) -> str:
    """Propose a cause, commentary and action for a break; it goes to a reviewer unless policy clears it."""
    return _j(t.propose_resolution(break_id, cause, commentary, proposed_action, adjustment_usd, conn=_db()))


@mcp.tool()
def list_resolutions(status: Optional[str] = None) -> str:
    """Proposed resolutions, optionally filtered by status."""
    return _j(t.list_resolutions(status, conn=_db()))


@mcp.tool()
def signoff_status() -> str:
    """Whether today's NAV can be signed off, and what blocks it."""
    return _j(t.signoff_status(conn=_db()))


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
