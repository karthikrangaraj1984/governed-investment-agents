"""MCP server: the signal lab tools for Claude Desktop or Claude Code.

Run:  python -m lab.server        (stdio transport)

It can backtest, register hypotheses, test them once on the holdout and save notes. It cannot promote a signal:
people do that in the web app or with `python -m lab.cli decide`."""
from __future__ import annotations

import json
from typing import Optional

try:  # mcp >= 2
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server

from . import tools as t
from .protocol import connect

INSTRUCTIONS = """Signal research on a synthetic, point-in-time equity dataset under a research protocol: in-sample
backtests count as trials against a rising multiple-testing hurdle; register a hypothesis before its single holdout
test; cite runs in notes. You cannot promote signals."""

mcp = _Server("signal-lab", instructions=INSTRUCTIONS)
_conn = None


def _db():
    global _conn
    if _conn is None:
        _conn = connect()
    return _conn


def _j(x) -> str:
    return json.dumps(x, default=str, indent=1, ensure_ascii=False)


@mcp.tool()
def list_features() -> str:
    """Features available for signals, with definitions and the in-sample and holdout periods."""
    return _j(t.list_features())


@mcp.tool()
def describe_dataset(dataset: str) -> str:
    """A research dataset's owner, source, grain, keys and column definitions."""
    return _j(t.describe_dataset(dataset))


@mcp.tool()
def get_metric_definition(metric: str) -> str:
    """Governed definition of a research metric."""
    return _j(t.get_metric_definition(metric))


@mcp.tool()
def query_data(sql: str, limit: int = 50) -> str:
    """One read-only SQL SELECT over the governed datasets, at most 200 rows."""
    return _j(t.query_data(sql, limit))


@mcp.tool()
def run_backtest(features: dict[str, float], neutralize: Optional[str] = None, quantiles: int = 5,
                 cost_bps: float = 10.0) -> str:
    """In-sample long-short backtest of a weighted feature signal; logged as a trial."""
    return _j(t.run_backtest(features, neutralize, quantiles, cost_bps, conn=_db()))


@mcp.tool()
def list_runs() -> str:
    """Every run, the trial count and the current hurdle t-stat."""
    return _j(t.list_runs(conn=_db()))


@mcp.tool()
def register_hypothesis(name: str, in_sample_run: str, expected_sign: str, rationale: str) -> str:
    """Freeze an idea (spec of an in-sample run, expected sign + or -, rationale) before its holdout test."""
    return _j(t.register_hypothesis(name, in_sample_run, expected_sign, rationale, conn=_db()))


@mcp.tool()
def test_holdout(hypothesis_id: str) -> str:
    """Test a registered hypothesis on the holdout, once."""
    return _j(t.test_holdout(hypothesis_id, conn=_db()))


@mcp.tool()
def research_status() -> str:
    """Trials, hurdle and hypotheses."""
    return _j(t.research_status(conn=_db()))


@mcp.tool()
def check_note(body: str) -> str:
    """Check a note's citations and figures."""
    return _j(t.check_note(body, conn=_db()))


@mcp.tool()
def save_note(title: str, body: str) -> str:
    """Save a research note; the citation check is stored with it."""
    return _j(t.save_note(title, body, conn=_db()))


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
