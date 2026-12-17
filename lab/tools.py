"""The tool surface shared by the Claude agent, the MCP server and the web app. There is deliberately no tool to
promote or reject a signal, or to run a backtest on the holdout outside a registered hypothesis."""
from __future__ import annotations

import govdata

from . import config, protocol
from .features import FEATURES, SOURCES


def list_datasets() -> dict:
    return {"datasets": [d for d in govdata.list_datasets() if d["domain"] == "Research"],
            "metrics": ["long_short_return", "t_stat", "information_coefficient", "multiple_testing_hurdle", "holdout"]}


def describe_dataset(dataset: str) -> dict:
    return govdata.describe_dataset(dataset)


def get_metric_definition(metric: str) -> dict:
    return govdata.get_metric(metric)


def query_data(sql: str, limit: int = 50) -> dict:
    return govdata.query(sql, limit)


def list_features() -> dict:
    return {"features": [{"feature": k, "definition": v, "dataset": SOURCES[k]} for k, v in FEATURES.items()],
            "point_in_time": "Fundamentals are used from their report_date. Every month's universe includes stocks "
                             "that later delisted.",
            "in_sample": config.IN_SAMPLE, "holdout": config.HOLDOUT}


def run_backtest(features: dict, neutralize: str | None = None, quantiles: int = config.DEFAULT_QUANTILES,
                 cost_bps: float = config.DEFAULT_COST_BPS, conn=None) -> dict:
    return protocol.run_backtest(conn, {"features": features, "neutralize": neutralize, "quantiles": quantiles,
                                        "cost_bps": cost_bps})


def get_run(run_id: str, conn=None) -> dict:
    return protocol.get_run(conn, run_id)


def list_runs(conn=None) -> dict:
    return {"runs": protocol.list_runs(conn), "trials": protocol.trials(conn),
            "hurdle_t_now": protocol.hurdle(protocol.trials(conn))}


def register_hypothesis(name: str, in_sample_run: str, expected_sign: str, rationale: str, conn=None) -> dict:
    return protocol.register_hypothesis(conn, name, in_sample_run, expected_sign, rationale)


def test_holdout(hypothesis_id: str, conn=None) -> dict:
    return protocol.test_holdout(conn, hypothesis_id)


def research_status(conn=None) -> dict:
    return protocol.status(conn)


def check_note(body: str, conn=None) -> dict:
    return protocol.check_note(conn, body)


def save_note(title: str, body: str, conn=None) -> dict:
    return protocol.save_note(conn, title, body)


REGISTRY = {
    "list_datasets": (list_datasets, False),
    "describe_dataset": (describe_dataset, False),
    "get_metric_definition": (get_metric_definition, False),
    "query_data": (query_data, False),
    "list_features": (list_features, False),
    "run_backtest": (run_backtest, True),
    "get_run": (get_run, True),
    "list_runs": (list_runs, True),
    "register_hypothesis": (register_hypothesis, True),
    "test_holdout": (test_holdout, True),
    "research_status": (research_status, True),
    "check_note": (check_note, True),
    "save_note": (save_note, True),
}
