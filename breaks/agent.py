"""Claude-powered break investigator for fund operations.

    ant auth login                      (or set ANTHROPIC_API_KEY, or put it in a .env file in this folder)
    python -m breaks.agent                                    # interactive chat
    python -m breaks.agent -q "Investigate today's breaks and propose resolutions"

The agent reads data only through the governed data layer, checks the rules engine's explanation of each break
against the underlying records, proposes resolutions, and drafts the NAV commentary. It cannot accept a
resolution or sign off NAV: a named person does that in the web app or CLI."""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from datetime import date

from . import config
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


def _one(name, description, props=None, required=None):
    return {"name": name, "description": description, "eager_input_streaming": True,
            "input_schema": {"type": "object", "properties": props or {}, "required": required or [],
                             "additionalProperties": False}}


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
TOOL_NAMES = {t["name"] for t in TOOL_SPECS}
assert TOOL_NAMES <= set(REGISTRY), TOOL_NAMES - set(REGISTRY)
_SPEC = {t["name"]: t["input_schema"] for t in TOOL_SPECS}
_TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool}


def validate(name: str, args) -> str | None:
    """Check tool input against its schema (inputs stream unvalidated). Returns an error message or None."""
    schema = _SPEC.get(name)
    if schema is None:
        return f"Unknown tool {name}"
    if not isinstance(args, dict):
        return "Tool input must be a JSON object"
    props = schema["properties"]
    missing = [k for k in schema["required"] if k not in args]
    extra = [k for k in args if k not in props]
    if missing or extra:
        return f"Missing {missing} / unexpected {extra}"
    for k, v in args.items():
        want = _TYPES.get(props[k].get("type"))
        if v is not None and want and (not isinstance(v, want) or (want is not bool and isinstance(v, bool))):
            return f"{k} must be {props[k]['type']}"
        if "enum" in props[k] and v not in props[k]["enum"]:
            return f"{k} must be one of {props[k]['enum']}"
    return None


class BreakTools:
    """Runs tool functions on one workflow-database connection and returns JSON strings for the model."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def call(self, name: str, args: dict) -> str:
        problem = validate(name, args)
        if problem:
            return json.dumps({"error": f"Invalid input: {problem}"})
        fn, needs_conn = REGISTRY[name]
        kwargs = dict(args or {})
        if needs_conn:
            kwargs["conn"] = self.conn
        try:
            return json.dumps(fn(**kwargs), default=str)
        except (LookupError, ValueError, TypeError, PermissionError) as exc:
            return json.dumps({"error": str(exc)})
        except Exception as exc:  # report, don't crash: the model can explain the failure
            return json.dumps({"error": f"{type(exc).__name__}: {exc}"})


def _system() -> str:
    f = fund()
    return SYSTEM_PROMPT.format(causes=", ".join(CAUSES), today=date.today().isoformat(), as_of=f["as_of"])


def _request(model: str, messages: list) -> dict:
    system = [{"type": "text", "text": _system(), "cache_control": {"type": "ephemeral"}}]
    tools = [dict(t) for t in TOOL_SPECS]
    tools[-1] = {**tools[-1], "cache_control": {"type": "ephemeral"}}
    return dict(model=model, max_tokens=64000, system=system, tools=tools, messages=messages,
                thinking={"type": "adaptive"}, output_config={"effort": EFFORT},
                # If a safety classifier declines, the API retries on a fallback model instead of failing.
                betas=["server-side-fallback-2026-07-01"], fallbacks="default")


def stream_turn(client, tools: BreakTools, messages: list, model: str = DEFAULT_MODEL, max_steps: int = 40):
    """Answer the last user message, yielding events as they happen:

    {"type": "text", "text": ...}                 a piece of the answer, as Claude writes it
    {"type": "tool", "name", "input", "result"}   a tool call and its parsed JSON result
    {"type": "stopped", "text": ...}              gave up (too many steps, output cut off, or declined)

    `messages` is updated in place, so the conversation continues on the next call."""
    for _ in range(max_steps):
        try:
            with client.beta.messages.stream(**_request(model, messages)) as stream:
                for text in stream.text_stream:
                    yield {"type": "text", "text": text}
                final = stream.get_final_message()
        except ValueError as exc:  # a streamed tool input that is not valid JSON
            yield {"type": "stopped", "text": f"The model produced an unreadable tool call ({exc}); please retry."}
            return
        messages.append({"role": "assistant", "content": final.content})
        if final.stop_reason == "refusal":
            yield {"type": "stopped", "text": "The model declined this request. Try rephrasing the question."}
            return
        if final.stop_reason == "max_tokens":
            yield {"type": "stopped", "text": "The answer was cut off; ask a narrower question."}
            return
        if final.stop_reason != "tool_use":
            return
        results = []
        for block in final.content:
            if block.type != "tool_use":
                continue
            out = tools.call(block.name, block.input)
            try:
                parsed = json.loads(out)
            except ValueError:
                parsed = {"raw": out}
            yield {"type": "tool", "name": block.name, "input": block.input, "result": parsed}
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": out,
                            **({"is_error": True} if isinstance(parsed, dict) and "error" in parsed else {})})
        messages.append({"role": "user", "content": results})
    yield {"type": "stopped", "text": "Stopped after too many tool steps; try a narrower question."}


def answer(client, tools: BreakTools, messages: list, model: str = DEFAULT_MODEL, verbose: bool = False) -> str:
    parts = []
    for ev in stream_turn(client, tools, messages, model):
        if ev["type"] == "text":
            parts.append(ev["text"])
        elif ev["type"] == "tool" and verbose:
            print(f"  → {ev['name']}({json.dumps(ev['input'])})", file=sys.stderr)
        elif ev["type"] == "stopped":
            parts.append(ev["text"])
    return "".join(parts)


def find_api_key() -> str | None:
    """ANTHROPIC_API_KEY from the environment, else from a .env file in the current or project folder.
    None means: let the SDK find credentials itself (for example a profile from `ant auth login`)."""
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip().strip('"').strip("'")
    if key:
        return key
    for folder in (os.getcwd(), str(config.PROJECT_ROOT)):
        env_file = os.path.join(folder, ".env")
        if os.path.exists(env_file):
            with open(env_file, encoding="utf-8-sig") as fh:
                for line in fh:
                    name, _, value = line.partition("=")
                    if name.strip() == "ANTHROPIC_API_KEY" and value.strip():
                        return value.strip().strip('"').strip("'")
    return None


def make_client():
    import anthropic
    key = find_api_key()
    return anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()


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
    messages: list = []
    if args.question:
        messages.append({"role": "user", "content": args.question})
        print(answer(client, tools, messages, args.model, args.verbose))
        return 0
    print("Break investigator. Synthetic data. Ctrl-C to quit.\n")
    while True:
        try:
            q = input("you › ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if q:
            messages.append({"role": "user", "content": q})
            print("\nanalyst › " + answer(client, tools, messages, args.model, args.verbose) + "\n")


if __name__ == "__main__":
    sys.exit(main())
