"""The tool surface shared by the Claude agent, the MCP server and the web app. Each tool returns JSON-ready data.
There is deliberately no tool to accept, reject or escalate a resolution, or to sign off NAV: those are human
steps in the web app or the CLI."""
from __future__ import annotations

import govdata
from govdata import records

from . import cases
from .explain import explain
from .recon import find_breaks, fund, get_break, nav_bridge


def _as_of() -> str:
    return fund()["as_of"]


# ---- governed data layer --------------------------------------------------------------------------------------

def list_datasets() -> dict:
    return {"datasets": govdata.list_datasets(), "metrics": sorted(govdata.METRICS)}


def describe_dataset(dataset: str) -> dict:
    return govdata.describe_dataset(dataset)


def get_metric_definition(metric: str) -> dict:
    return govdata.get_metric(metric)


def query_data(sql: str, limit: int = 50) -> dict:
    return govdata.query(sql, limit)


def data_quality() -> dict:
    checks = govdata.quality_checks()
    return {"as_of": _as_of(), "passed": sum(c["passed"] for c in checks), "failed": [c for c in checks if not c["passed"]],
            "total": len(checks)}


# ---- reconciliation ---------------------------------------------------------------------------------------------

def list_breaks(conn=None) -> dict:
    """All breaks, largest first, with the latest resolution status of each."""
    rows = []
    for b in find_breaks():
        r = cases.latest(conn, b["break_id"]) if conn is not None else None
        rows.append({"break_id": b["break_id"], "kind": b["kind"], "ticker": b["ticker"], "currency": b["currency"],
                     "fields": b["fields"], "break_value_usd": b["break_value_usd"],
                     "break_value_bps": b["break_value_bps"], "material": b["material"],
                     "resolution": r["resolution_id"] if r else None, "status": r["status"] if r else "open"})
    return {"as_of": _as_of(), "count": len(rows), "material": sum(r["material"] for r in rows), "breaks": rows,
            "lineage": ["positions_internal", "positions_pb", "cash_balances"]}


def explain_break(break_id: str) -> dict:
    return explain(break_id)


def get_trades(security_id: str) -> dict:
    return {"security_id": security_id, "internal": records("trades_internal", security_id=security_id),
            "prime_broker": records("trades_pb", security_id=security_id),
            "pb_cutoff": fund()["pb_cutoff"], "lineage": ["trades_internal", "trades_pb"]}


def get_security(security_id: str) -> dict:
    sec = records("securities", security_id=security_id)
    if not sec:
        raise LookupError(f"No security {security_id!r}")
    return {"security": sec[0], "prices": records("prices_vendor", security_id=security_id),
            "corporate_actions": records("corporate_actions", security_id=security_id),
            "lineage": ["securities", "prices_vendor", "corporate_actions"]}


def get_cash_activity(currency: str) -> dict:
    ccy = currency.upper()
    return {"currency": ccy, "internal": records("cash_activity_internal", currency=ccy),
            "prime_broker": records("cash_activity_pb", currency=ccy),
            "receivables": records("receivables_internal", currency=ccy),
            "lineage": ["cash_activity_internal", "cash_activity_pb", "receivables_internal"]}


# ---- workflow ---------------------------------------------------------------------------------------------------

def propose_resolution(break_id: str, cause: str, commentary: str, proposed_action: str,
                       adjustment_usd: float | None = None, conn=None) -> dict:
    return cases.propose_resolution(conn, break_id, cause, commentary, proposed_action, adjustment_usd)


def list_resolutions(status: str | None = None, conn=None) -> dict:
    return {"resolutions": cases.list_resolutions(conn, status)}


def get_resolution(resolution_id: str, conn=None) -> dict:
    return cases.get_resolution(conn, resolution_id)


def signoff_status(conn=None) -> dict:
    return cases.signoff_status(conn)


# name -> (function, needs a database connection)
REGISTRY = {
    "list_datasets": (list_datasets, False),
    "describe_dataset": (describe_dataset, False),
    "get_metric_definition": (get_metric_definition, False),
    "query_data": (query_data, False),
    "data_quality": (data_quality, False),
    "list_breaks": (list_breaks, True),
    "get_break": (get_break, False),
    "explain_break": (explain_break, False),
    "get_trades": (get_trades, False),
    "get_security": (get_security, False),
    "get_cash_activity": (get_cash_activity, False),
    "nav_bridge": (nav_bridge, False),
    "propose_resolution": (propose_resolution, True),
    "list_resolutions": (list_resolutions, True),
    "get_resolution": (get_resolution, True),
    "signoff_status": (signoff_status, True),
}
