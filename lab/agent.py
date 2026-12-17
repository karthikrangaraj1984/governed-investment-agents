"""Claude-powered research analyst for the signal lab.

    ant auth login                      (or set ANTHROPIC_API_KEY, or put it in a .env file in this folder)
    python -m lab.agent                                       # interactive chat
    python -m lab.agent -q "Which of the available features predict returns? Follow the protocol."

The agent backtests ideas in-sample, registers the ones worth testing, tests each once on the holdout, and writes
a research note whose every figure is checked against the run it cites. It cannot promote a signal: a named person
does that in the web app or CLI."""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date

from govdata import agentkit
from govdata.agentkit import make_client, tool  # noqa: F401  (make_client is used by the web app)

from . import config
from .features import FEATURES
from .protocol import connect
from .tools import REGISTRY

DEFAULT_MODEL = os.environ.get("LAB_AGENT_MODEL", "claude-opus-5-5")
EFFORT = os.environ.get("LAB_AGENT_EFFORT", "high")

SYSTEM_PROMPT = """You are a quantitative researcher at a systematic investment firm. You test whether features \
predict next-month stock returns, and you hold yourself to the firm's research protocol. Use ONLY the tools \
provided. All data is synthetic and for demonstration.

The protocol (enforced by the tools):
- run_backtest uses the in-sample period ({in_lo} to {in_hi}) only. Every run is a trial, and the multiple-testing \
hurdle rises with the number of trials (1 trial: t 1.96; 10: 2.81; 20: 3.02). Do not run variations just to raise \
a t-stat: each one raises the bar for everything.
- Before an idea meets the holdout ({ho_lo} to {ho_hi}), register_hypothesis with the in-sample run, the sign you \
expect and an economic rationale. test_holdout runs once per hypothesis; pass = right sign and |t| >= {ho_t}.
- Features are point-in-time: fundamentals count only from their report date, and the universe includes stocks \
that later delisted. Never reason from period ends.

How to work:
1. Start with list_features and research_status. Prefer ideas with an economic reason; say what you expect first.
2. Report results with t-stat, annual return net of costs, IC and turnover, and compare the t-stat with the \
current hurdle, not with 2.
3. Register only ideas that clear the hurdle in-sample or have a strong prior; say which.
4. Finish with save_note: a short research note. Every figure on a line must come from a run or hypothesis cited \
on that line as [RUN-007] or [HYP-002]. Run check_note first and fix anything it flags.

Rules:
- You recommend; people decide. You cannot promote a signal and must not say one is approved.
- Every number must come from a tool result in this conversation.
- If a result looks too good (|t| above 5, or a Sharpe above 2), suspect a data problem such as look-ahead and say so.
- Be concise: conclusion first, then a short table, then next steps.

Features: {features}
Today's date: {today}."""

_RUN = {"type": "string", "description": "Run id, e.g. RUN-003"}

TOOL_SPECS = [
    tool("list_datasets", "The research datasets in the governed catalog and the governed research metrics."),
    tool("describe_dataset", "A dataset's owner, source, grain, keys and column definitions.",
         {"dataset": {"type": "string"}}, ["dataset"]),
    tool("get_metric_definition", "Governed definition of long_short_return, t_stat, information_coefficient, "
                                  "multiple_testing_hurdle or holdout.", {"metric": {"type": "string"}}, ["metric"]),
    tool("query_data", "One read-only SQL SELECT over the governed datasets (table names = dataset names), at most "
                       "200 rows. For data checks, not backtests.",
         {"sql": {"type": "string"}, "limit": {"type": "integer"}}, ["sql"]),
    tool("list_features", "Features you can combine into a signal, with definitions and source datasets, and the "
                          "in-sample and holdout periods."),
    tool("run_backtest", "Backtest a signal in-sample: a long-short of the top vs bottom quantile, rebalanced "
                         "monthly, net of trading costs. Logs a trial.",
         {"features": {"type": "object", "description": 'Feature weights, e.g. {"revision_breadth": 1} or '
                                                         '{"accruals": -1, "revision_breadth": 1}; at most 4'},
          "neutralize": {"type": "string", "enum": ["sector"], "description": "Rank within sectors"},
          "quantiles": {"type": "integer", "enum": [3, 5, 10]},
          "cost_bps": {"type": "number", "description": "One-way cost per unit turnover, default 10"}},
         ["features"]),
    tool("get_run", "One run's results.", {"run_id": _RUN}, ["run_id"]),
    tool("list_runs", "Every run so far, the number of trials, and the hurdle t-stat now."),
    tool("register_hypothesis", "Freeze an idea before the holdout: the in-sample run whose signal to test, the "
                                "expected sign and the economic rationale.",
         {"name": {"type": "string"}, "in_sample_run": _RUN, "expected_sign": {"type": "string", "enum": ["+", "-"]},
          "rationale": {"type": "string"}}, ["name", "in_sample_run", "expected_sign", "rationale"]),
    tool("test_holdout", "Test a registered hypothesis on the holdout. Once per hypothesis.",
         {"hypothesis_id": {"type": "string"}}, ["hypothesis_id"]),
    tool("research_status", "Trials so far, the hurdle now, and every hypothesis with its status."),
    tool("check_note", "Check a draft note: cited ids exist, and every figure is found in a source cited on its line.",
         {"body": {"type": "string"}}, ["body"]),
    tool("save_note", "Save the research note for the team (it is checked and the result stored with it).",
         {"title": {"type": "string"}, "body": {"type": "string"}}, ["title", "body"]),
]


def LabTools(conn) -> agentkit.Tools:  # noqa: N802
    return agentkit.Tools(TOOL_SPECS, REGISTRY, conn)


def system_prompt() -> str:
    return SYSTEM_PROMPT.format(in_lo=config.IN_SAMPLE[0], in_hi=config.IN_SAMPLE[1], ho_lo=config.HOLDOUT[0],
                                ho_hi=config.HOLDOUT[1], ho_t=config.HOLDOUT_T, features=", ".join(FEATURES),
                                today=date.today().isoformat())


def stream_turn(client, tools: agentkit.Tools, messages: list, model: str = DEFAULT_MODEL, max_steps: int = 60):
    yield from agentkit.stream_turn(client, tools, messages, system_prompt(), model, EFFORT, max_steps)


def answer(client, tools, messages, model: str = DEFAULT_MODEL, verbose: bool = False) -> str:
    return agentkit.answer(stream_turn(client, tools, messages, model), verbose)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Signal lab research analyst (Claude)")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("-q", "--question")
    ap.add_argument("-v", "--verbose", action="store_true", help="Print tool calls")
    args = ap.parse_args(argv)
    try:
        client = make_client()
    except ImportError:
        sys.exit("Install the Anthropic SDK first: pip install anthropic")
    tools = LabTools(connect())
    return agentkit.chat("Signal lab analyst", lambda m, v: answer(client, tools, m, args.model, v),
                         args.question, args.verbose)


if __name__ == "__main__":
    sys.exit(main())
