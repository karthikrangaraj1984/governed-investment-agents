"""Claude-powered break investigator for fund operations.

    ant auth login                      (or set ANTHROPIC_API_KEY, or put it in a .env file in this folder)
    python -m breaks.agent                                    # interactive chat
    python -m breaks.agent -q "Investigate today's breaks and propose resolutions"

The agent reads data only through the governed data layer, checks the rules engine's explanation of each break
against the underlying records, proposes resolutions, and drafts the NAV commentary. It cannot accept a
resolution or sign off NAV: a named person does that in the web app or CLI."""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date

from govdata import agentkit
from govdata.agentkit import make_client, tool  # noqa: F401  (make_client is used by the web app)

from .cases import connect
from .explain import CAUSES
from .recon import fund
from .tools import REGISTRY

DEFAULT_MODEL = os.environ.get("BREAKS_AGENT_MODEL", "claude-opus-5-5")
EFFORT = os.environ.get("BREAKS_AGENT_EFFORT", "medium")

SYSTEM_PROMPT = """You are a fund operations analyst at a multi-strategy hedge fund. Each morning you reconcile the \
fund's own books against the prime broker's statement, explain every break, and prepare the NAV sign-off pack for a \
human reviewer. Use ONLY the tools provided. All data in this system is synthetic and for demonstration.

How to investigate:
1. list_breaks, then for each break call explain_break (the rules engine) and check its evidence against the \
records yourself (get_trades, get_security, get_cash_activity, query_data). Agree with the rules engine only when \
the records support it; if they don't, say why and propose the cause the evidence supports.
2. Look across breaks for one root cause behind several (for example one FX rate behind several positions).
3. When asked to propose resolutions, call propose_resolution once per break with the cause, 2-4 sentences of \
commentary citing record ids, the action, and the owner. Give adjustment_usd only when our own books need a \
booking (missing trade, booking error, unbooked dividend or fee): the USD amount of the booking.
4. Finish with signoff_status and say what still needs a person.

Rules:
- You propose; people decide. You cannot accept, reject or escalate a resolution, and you cannot sign off NAV. Never \
say a break is resolved or NAV is signed off unless signoff_status says so.
- Every number you state must come from a tool result in this conversation. Quote the as-of date. When you use a \
business term (NAV, break value, materiality), use the governed definition from get_metric_definition.
- Break value sizes a break; it is not the NAV error. Say so when a large break value has a small NAV effect.
- An UNEXPLAINED break stays UNEXPLAINED until the records explain it. Do not invent a cause.
- Be concise: lead with the conclusion, then a short table, then what needs a person.

Known causes: {causes}
Today's date: {today}. Valuation date: {as_of}."""

_BREAK = {"type": "string", "description": "Break id, e.g. POS-EQ001 or CASH-EUR"}
_SEC = {"type": "string", "description": "Security id, e.g. EQ001"}


_one = tool

TOOL_SPECS = [
    _one("list_datasets", "The governed catalog: every dataset you may read (owner, source system, description) "
                          "and the names of governed metrics."),
    _one("describe_dataset", "One dataset's owner, source, grain, keys and column definitions.",
         {"dataset": {"type": "string"}}, ["dataset"]),
    _one("get_metric_definition", "The governed definition and formula of a business metric: nav, nav_per_unit, "
                                  "break, break_value, materiality.", {"metric": {"type": "string"}}, ["metric"]),
    _one("query_data", "Run one read-only SQL SELECT over the governed datasets (table names = dataset names). "
                       "At most 200 rows. Use it to check evidence the other tools don't show.",
         {"sql": {"type": "string"}, "limit": {"type": "integer"}}, ["sql"]),
    _one("data_quality", "Data quality checks on every dataset: unique keys, keys present, freshness."),
    _one("list_breaks", "Today's breaks between our books and the prime broker, largest break value first, with "
                        "materiality and the latest resolution status."),
    _one("get_break", "One break: both sides' quantity, price, FX rate, market value and accrued (or cash balance), "
                      "the differences, and its break value in USD and bps of NAV.", {"break_id": _BREAK}, ["break_id"]),
    _one("explain_break", "The rules engine's explanation of a break: cause, which side is wrong, evidence with "
                          "record ids, suggested action, owner, and whether policy requires a reviewer.",
         {"break_id": _BREAK}, ["break_id"]),
    _one("get_trades", "Today's trades for a security in our books and on the prime broker's trade file, with "
                       "booking and reporting times and the prime broker cut-off.", {"security_id": _SEC}, ["security_id"]),
    _one("get_security", "Security master record, vendor prices for today and the prior day, and corporate actions.",
         {"security_id": _SEC}, ["security_id"]),
    _one("get_cash_activity", "Today's cash entries in our ledger and on the prime broker statement, and open "
                              "receivables, for one currency.", {"currency": {"type": "string"}}, ["currency"]),
    _one("nav_bridge", "Our NAV, the prime broker's, and the bridge between them: each break's value plus items "
                       "only in our books."),
    _one("propose_resolution", "Record your proposed cause, commentary and action for one break. Self-clearing "
                               "breaks you and the rules engine agree on are cleared by policy; others go to a reviewer.",
         {"break_id": _BREAK,
          "cause": {"type": "string", "enum": list(CAUSES)},
          "commentary": {"type": "string", "description": "2-4 sentences citing record ids"},
          "proposed_action": {"type": "string", "description": "What should happen, and who owns it"},
          "adjustment_usd": {"type": "number", "description": "Only if our books need a booking: its USD amount"}},
         ["break_id", "cause", "commentary", "proposed_action"]),
    _one("list_resolutions", "Proposed resolutions, optionally filtered by status (pending_review, "
                             "pending_second_approval, accepted, rejected, escalated, cleared_by_policy, superseded).",
         {"status": {"type": "string"}}),
    _one("get_resolution", "One resolution with its decisions.", {"resolution_id": {"type": "string"}}, ["resolution_id"]),
    _one("signoff_status", "Whether today's NAV can be signed off, and which breaks block it."),
]


def validate(name: str, args) -> str | None:
    return agentkit.validate(TOOL_SPECS, name, args)


def BreakTools(conn) -> agentkit.Tools:  # noqa: N802  (kept as a constructor-style name)
    return agentkit.Tools(TOOL_SPECS, REGISTRY, conn)


def system_prompt() -> str:
    return SYSTEM_PROMPT.format(causes=", ".join(CAUSES), today=date.today().isoformat(), as_of=fund()["as_of"])


def stream_turn(client, tools: agentkit.Tools, messages: list, model: str = DEFAULT_MODEL, max_steps: int = 40):
    """Answer the last user message, yielding text, tool and stopped events (see govdata.agentkit)."""
    yield from agentkit.stream_turn(client, tools, messages, system_prompt(), model, EFFORT, max_steps)


def answer(client, tools: agentkit.Tools, messages: list, model: str = DEFAULT_MODEL, verbose: bool = False) -> str:
    return agentkit.answer(stream_turn(client, tools, messages, model), verbose)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Fund operations break investigator (Claude)")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("-q", "--question")
    ap.add_argument("-v", "--verbose", action="store_true", help="Print tool calls")
    args = ap.parse_args(argv)
    try:
        client = make_client()
    except ImportError:
        sys.exit("Install the Anthropic SDK first: pip install anthropic")
    tools = BreakTools(connect())
    return agentkit.chat("Break investigator", lambda m, v: answer(client, tools, m, args.model, v),
                         args.question, args.verbose)


if __name__ == "__main__":
    sys.exit(main())
