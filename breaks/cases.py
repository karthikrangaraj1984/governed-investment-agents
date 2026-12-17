"""The review workflow: the agent proposes, people decide. Every step is written to an audit trail.

Statuses of a resolution:
  cleared_by_policy        a self-clearing break (timing, corporate action, FX rate) whose cause the agent and the
                           rules engine agree on, and which policy says needs no reviewer
  pending_review           waiting for a person
  pending_second_approval  accepted once; its adjustment is at or above the four-eyes limit
  accepted | rejected | escalated
  superseded               replaced by a newer proposal for the same break

Controls are enforced here, not in prompts: the agent cannot decide or sign off; every decision needs a named
person and a rationale; an UNEXPLAINED break cannot be accepted; large adjustments need two different approvers;
NAV cannot be signed off while any break lacks an accepted resolution."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

from . import config
from .explain import CAUSES, explain, review_policy
from .recon import find_breaks, fund, get_break, nav_bridge

SCHEMA = """
CREATE TABLE IF NOT EXISTS resolutions (
    resolution_id TEXT PRIMARY KEY, break_id TEXT NOT NULL, as_of TEXT NOT NULL, status TEXT NOT NULL,
    cause TEXT NOT NULL, rules_cause TEXT NOT NULL, agrees_with_rules INTEGER NOT NULL,
    commentary TEXT NOT NULL, proposed_action TEXT NOT NULL, adjustment_usd REAL,
    needs_review INTEGER NOT NULL, review_reasons TEXT NOT NULL, created_by TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS decisions (
    resolution_id TEXT NOT NULL, reviewer TEXT NOT NULL, decision TEXT NOT NULL, rationale TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, actor TEXT NOT NULL, actor_type TEXT NOT NULL,
    action TEXT NOT NULL, ref TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS signoffs (
    as_of TEXT PRIMARY KEY, signed_by TEXT NOT NULL, at TEXT NOT NULL, nav REAL NOT NULL, note TEXT);
"""

OPEN = ("pending_review", "pending_second_approval")
DONE = ("accepted", "cleared_by_policy")


def connect(path=None) -> sqlite3.Connection:
    p = path or config.DB_PATH
    if str(p) != ":memory:":
        config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _is_agent(actor: str) -> bool:
    return actor.strip().lower().startswith("agent")


def audit(conn, actor, action, ref=None, detail=None):
    conn.execute("INSERT INTO audit (at, actor, actor_type, action, ref, detail) VALUES (?,?,?,?,?,?)",
                 (_now(), actor, "agent" if _is_agent(actor) else "person", action, ref,
                  json.dumps(detail, default=str) if isinstance(detail, (dict, list)) else detail))
    conn.commit()


def _row(r) -> dict:
    d = dict(r)
    d["agrees_with_rules"] = bool(d["agrees_with_rules"])
    d["needs_review"] = bool(d["needs_review"])
    d["review_reasons"] = json.loads(d["review_reasons"])
    return d


def latest(conn, break_id: str) -> dict | None:
    r = conn.execute("SELECT * FROM resolutions WHERE break_id=? AND status!='superseded' "
                     "ORDER BY created_at DESC, rowid DESC LIMIT 1", (break_id,)).fetchone()
    return _row(r) if r else None


def propose_resolution(conn, break_id: str, cause: str, commentary: str, proposed_action: str,
                       adjustment_usd: float | None = None, actor: str = config.AGENT_ID) -> dict:
    """Record a proposed explanation and action for a break. The agent may only propose."""
    b = get_break(break_id)
    cause = cause.strip().upper()
    if cause not in CAUSES:
        raise ValueError(f"Unknown cause {cause!r}. Use one of: {', '.join(CAUSES)}")
    if not commentary.strip() or not proposed_action.strip():
        raise ValueError("Commentary and proposed action are required.")
    rules = explain(b["break_id"])
    agrees = cause == rules["cause"]
    needs, reasons = review_policy(cause, b["material"])
    if not agrees:
        needs = True
        reasons = reasons + [f"proposed cause differs from the rules engine ({rules['cause']})"]
    if adjustment_usd:
        needs = True
        reasons = reasons + [f"adjustment of USD {abs(adjustment_usd):,.2f} to our books"]
    status = "pending_review" if needs else "cleared_by_policy"
    for r in conn.execute("SELECT resolution_id FROM resolutions WHERE break_id=? AND status IN (?,?,?)",
                          (b["break_id"], *OPEN, "cleared_by_policy")).fetchall():
        conn.execute("UPDATE resolutions SET status='superseded' WHERE resolution_id=?", (r[0],))
        audit(conn, actor, "superseded", r[0])
    n = conn.execute("SELECT COUNT(*) FROM resolutions WHERE break_id=?", (b["break_id"],)).fetchone()[0] + 1
    rid = f"RES-{b['break_id']}-{n}"
    conn.execute("INSERT INTO resolutions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (rid, b["break_id"], fund()["as_of"], status, cause, rules["cause"], int(agrees), commentary.strip(),
                  proposed_action.strip(), adjustment_usd, int(needs), json.dumps(reasons), actor, _now()))
    conn.commit()
    audit(conn, actor, "proposed", rid, {"cause": cause, "status": status, "adjustment_usd": adjustment_usd})
    return get_resolution(conn, rid)


def get_resolution(conn, resolution_id: str) -> dict:
    r = conn.execute("SELECT * FROM resolutions WHERE resolution_id=?", (resolution_id,)).fetchone()
    if not r:
        raise LookupError(f"No resolution {resolution_id!r}")
    d = _row(r)
    d["decisions"] = [dict(x) for x in conn.execute(
        "SELECT reviewer, decision, rationale, at FROM decisions WHERE resolution_id=? ORDER BY rowid", (resolution_id,))]
    return d


def list_resolutions(conn, status: str | None = None) -> list[dict]:
    q, args = "SELECT * FROM resolutions", ()
    if status:
        q, args = q + " WHERE status=?", (status,)
    return [_row(r) for r in conn.execute(q + " ORDER BY created_at, rowid", args)]


def record_decision(conn, resolution_id: str, reviewer: str, decision: str, rationale: str) -> dict:
    """A person accepts, rejects or escalates a proposed resolution."""
    reviewer, decision = (reviewer or "").strip(), (decision or "").strip().lower()
    if not reviewer or _is_agent(reviewer):
        raise PermissionError("Decisions must be made by a named person, not the agent.")
    if not (rationale or "").strip():
        raise ValueError("A written rationale is required.")
    if decision not in ("accept", "reject", "escalate"):
        raise ValueError("Decision must be accept, reject or escalate.")
    res = get_resolution(conn, resolution_id)
    if res["status"] not in OPEN:
        raise ValueError(f"{resolution_id} is {res['status']}; only pending resolutions can be decided.")
    if decision == "accept" and res["cause"] == "UNEXPLAINED":
        raise ValueError("An UNEXPLAINED break cannot be accepted. Reject it for more work, or escalate.")
    prior = [d["reviewer"].lower() for d in res["decisions"] if d["decision"] == "accept"]
    if decision == "accept" and reviewer.lower() in prior:
        raise PermissionError("The second approval must come from a different person.")
    new = {"reject": "rejected", "escalate": "escalated"}.get(decision)
    if decision == "accept":
        big = abs(res["adjustment_usd"] or 0) >= config.FOUR_EYES_USD
        new = "pending_second_approval" if big and not prior else "accepted"
    conn.execute("INSERT INTO decisions VALUES (?,?,?,?,?)", (resolution_id, reviewer, decision, rationale.strip(), _now()))
    conn.execute("UPDATE resolutions SET status=? WHERE resolution_id=?", (new, resolution_id))
    conn.commit()
    audit(conn, reviewer, f"decision:{decision}", resolution_id, {"status": new, "rationale": rationale.strip()})
    return get_resolution(conn, resolution_id)


def signoff_status(conn) -> dict:
    """Whether today's NAV can be signed off, and what blocks it."""
    as_of = fund()["as_of"]
    blockers = []
    for b in find_breaks():
        r = latest(conn, b["break_id"])
        if r is None:
            blockers.append({"break_id": b["break_id"], "reason": "no resolution proposed"})
        elif r["status"] not in DONE:
            blockers.append({"break_id": b["break_id"], "reason": f"resolution {r['resolution_id']} is {r['status']}"})
    done = conn.execute("SELECT * FROM signoffs WHERE as_of=?", (as_of,)).fetchone()
    return {"as_of": as_of, "ready": not blockers and not done, "signed_off": dict(done) if done else None,
            "blockers": blockers, "breaks": len(find_breaks())}


def sign_off_nav(conn, person: str, note: str = "") -> dict:
    person = (person or "").strip()
    if not person or _is_agent(person):
        raise PermissionError("NAV sign-off must be made by a named person.")
    st = signoff_status(conn)
    if st["signed_off"]:
        raise ValueError(f"NAV for {st['as_of']} was already signed off by {st['signed_off']['signed_by']}.")
    if st["blockers"]:
        raise ValueError(f"Cannot sign off: {len(st['blockers'])} break(s) without an accepted resolution.")
    nav = nav_bridge()["nav_internal"]
    conn.execute("INSERT INTO signoffs VALUES (?,?,?,?,?)", (st["as_of"], person, _now(), nav, note))
    conn.commit()
    audit(conn, person, "nav_signed_off", st["as_of"], {"nav": nav, "note": note})
    return signoff_status(conn)


def audit_trail(conn, limit: int = 200) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,))]


def reset(conn) -> None:
    for t in ("resolutions", "decisions", "audit", "signoffs"):
        conn.execute(f"DELETE FROM {t}")
    conn.commit()
