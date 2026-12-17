"""The agent loop shared by both demos: tool specs, input validation, the streaming tool-use loop, and client setup.

Each demo supplies its system prompt, its tool specs and a registry of tool functions; this module does the rest."""
from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Callable

PROJECT_ROOT = Path(__file__).resolve().parents[1]
_TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "object": dict, "array": list}


def tool(name: str, description: str, props: dict | None = None, required: list | None = None) -> dict:
    """A tool definition. Inputs stream as they are generated (eager_input_streaming), so they are validated
    against this schema before the tool runs."""
    return {"name": name, "description": description, "eager_input_streaming": True,
            "input_schema": {"type": "object", "properties": props or {}, "required": required or [],
                             "additionalProperties": False}}


def validate(specs: list[dict], name: str, args) -> str | None:
    """Check tool input against its schema. Returns an error message, or None when the input is valid."""
    spec = next((t for t in specs if t["name"] == name), None)
    if spec is None:
        return f"Unknown tool {name}"
    if not isinstance(args, dict):
        return "Tool input must be a JSON object"
    props, req = spec["input_schema"]["properties"], spec["input_schema"]["required"]
    missing = [k for k in req if k not in args]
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


class Tools:
    """Runs tool functions on one database connection and returns JSON strings for the model."""

    def __init__(self, specs: list[dict], registry: dict[str, tuple[Callable, bool]], conn: sqlite3.Connection):
        names = {t["name"] for t in specs}
        assert names <= set(registry), names - set(registry)
        self.specs, self.registry, self.conn = specs, registry, conn

    def call(self, name: str, args: dict) -> str:
        problem = validate(self.specs, name, args)
        if problem:
            return json.dumps({"error": f"Invalid input: {problem}"})
        fn, needs_conn = self.registry[name]
        kwargs = dict(args or {})
        if needs_conn:
            kwargs["conn"] = self.conn
        try:
            return json.dumps(fn(**kwargs), default=str)
        except (LookupError, ValueError, TypeError, PermissionError) as exc:
            return json.dumps({"error": str(exc)})
        except Exception as exc:  # report, don't crash: the model can explain the failure
            return json.dumps({"error": f"{type(exc).__name__}: {exc}"})


def request(model: str, effort: str, system: str, specs: list[dict], messages: list) -> dict:
    """Request parameters: adaptive thinking, explicit effort, prompt caching on the system prompt and tools, and
    server-side fallbacks so a safety-classifier decline is retried on another model instead of failing."""
    tools = [dict(t) for t in specs]
    tools[-1] = {**tools[-1], "cache_control": {"type": "ephemeral"}}
    return dict(model=model, max_tokens=64000, system=[{"type": "text", "text": system,
                                                        "cache_control": {"type": "ephemeral"}}],
                tools=tools, messages=messages, thinking={"type": "adaptive"}, output_config={"effort": effort},
                betas=["server-side-fallback-2026-07-01"], fallbacks="default")


def stream_turn(client, tools: Tools, messages: list, system: str, model: str, effort: str, max_steps: int = 40):
    """Answer the last user message, yielding events as they happen:

    {"type": "text", "text": ...}                 a piece of the answer, as Claude writes it
    {"type": "tool", "name", "input", "result"}   a tool call and its parsed JSON result
    {"type": "stopped", "text": ...}              gave up (too many steps, output cut off, or declined)

    `messages` is updated in place, so the conversation continues on the next call."""
    for _ in range(max_steps):
        try:
            with client.beta.messages.stream(**request(model, effort, system, tools.specs, messages)) as stream:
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
        if final.stop_reason == "max_tokens":  # a tool input may be cut off: never run this turn's tools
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


def answer(events, verbose: bool = False) -> str:
    parts = []
    for ev in events:
        if ev["type"] in ("text", "stopped"):
            parts.append(ev["text"])
        elif ev["type"] == "tool" and verbose:
            print(f"  → {ev['name']}({json.dumps(ev['input'])})", file=sys.stderr)
    return "".join(parts)


def find_api_key() -> str | None:
    """ANTHROPIC_API_KEY from the environment, else from a .env file in the current or project folder.
    None means: let the SDK find credentials itself (for example a profile from `ant auth login`)."""
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip().strip('"').strip("'")
    if key:
        return key
    for folder in (os.getcwd(), str(PROJECT_ROOT)):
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


def chat(title: str, ask: Callable[[list, bool], str], question: str | None, verbose: bool) -> int:
    """Run a one-shot question, or an interactive terminal chat."""
    messages: list = []
    if question:
        messages.append({"role": "user", "content": question})
        print(ask(messages, verbose))
        return 0
    print(f"{title}. Synthetic data. Ctrl-C to quit.\n")
    while True:
        try:
            q = input("you › ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if q:
            messages.append({"role": "user", "content": q})
            print("\nanalyst › " + ask(messages, verbose) + "\n")
