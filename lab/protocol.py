"""The research protocol: every backtest is logged, ideas are registered before they meet the holdout, the holdout
is used once per idea, and only a named person can promote a signal. Controls are enforced here, not in prompts.

  run_backtest        in-sample only; every run counts as a trial for the multiple-testing hurdle
  register_hypothesis freezes the spec and expected sign, citing an in-sample run with the same spec
  test_holdout        once per hypothesis; pass = right sign and |t| >= 1.65
  decide_promotion    a named person; refused unless the holdout passed. Whether the in-sample t cleared the
                      multiple-testing hurdle that applied at registration is recorded and shown to the reviewer
Statuses: registered -> passed_holdout | failed_holdout -> promoted | rejected"""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from statistics import NormalDist

from . import backtest, config

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (run_id TEXT PRIMARY KEY, spec TEXT NOT NULL, period TEXT NOT NULL,
    metrics TEXT NOT NULL, created_by TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS hypotheses (hypothesis_id TEXT PRIMARY KEY, name TEXT NOT NULL, spec TEXT NOT NULL,
    expected_sign TEXT NOT NULL, rationale TEXT NOT NULL, in_sample_run TEXT NOT NULL, in_sample_t REAL NOT NULL,
    trials_at_registration INTEGER NOT NULL, hurdle_t REAL NOT NULL, holdout_run TEXT, holdout_t REAL,
    status TEXT NOT NULL, registered_by TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS decisions (hypothesis_id TEXT NOT NULL, reviewer TEXT NOT NULL, decision TEXT NOT NULL,
    rationale TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS notes (note_id TEXT PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL,
    check_result TEXT NOT NULL, created_by TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS audit (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, actor TEXT NOT NULL,
    actor_type TEXT NOT NULL, action TEXT NOT NULL, ref TEXT, detail TEXT);
"""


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


def hurdle(trials: int) -> float:
    """Bonferroni hurdle for `trials` tests at 5%, two-sided."""
    return round(NormalDist().inv_cdf(1 - 0.025 / max(1, trials)), 2)


def trials(conn) -> int:
    return conn.execute("SELECT COUNT(*) FROM runs WHERE period='in_sample'").fetchone()[0]


def _summary(m: dict) -> dict:
    return {k: v for k, v in m.items() if k != "monthly"}


# ---- runs ---------------------------------------------------------------------------------------------------

def run_backtest(conn, spec: dict, actor: str = config.AGENT_ID) -> dict:
    """Backtest a signal on the in-sample period and log it as a trial."""
    m = backtest.run(spec, "in_sample")
    n = trials(conn) + 1
    rid = f"RUN-{conn.execute('SELECT COUNT(*) FROM runs').fetchone()[0] + 1:03d}"
    conn.execute("INSERT INTO runs VALUES (?,?,?,?,?,?)",
                 (rid, json.dumps(m["spec"], sort_keys=True), "in_sample", json.dumps(m), actor, _now()))
    conn.commit()
    audit(conn, actor, "backtest", rid, {"spec": m["spec"], "t_stat": m["t_stat"]})
    return {"run_id": rid, **_summary(m), "trials_so_far": n, "hurdle_t_now": hurdle(n)}


def get_run(conn, run_id: str, monthly: bool = False) -> dict:
    r = conn.execute("SELECT * FROM runs WHERE run_id=?", (run_id.upper(),)).fetchone()
    if not r:
        raise LookupError(f"No run {run_id!r}")
    m = json.loads(r["metrics"])
    return {"run_id": r["run_id"], "created_by": r["created_by"], "at": r["at"], **(m if monthly else _summary(m))}


def list_runs(conn) -> list[dict]:
    out = []
    for r in conn.execute("SELECT * FROM runs ORDER BY run_id"):
        m = json.loads(r["metrics"])
        out.append({"run_id": r["run_id"], "period": r["period"], "features": m["spec"]["features"],
                    "neutralize": m["spec"]["neutralize"], "t_stat": m["t_stat"], "sharpe": m["sharpe"],
                    "annual_return_pct": m["annual_return_pct"], "created_by": r["created_by"]})
    return out


# ---- hypotheses -----------------------------------------------------------------------------------------------

def _hyp(r) -> dict:
    d = dict(r)
    d["spec"] = json.loads(d["spec"])
    return d


def register_hypothesis(conn, name: str, in_sample_run: str, expected_sign: str, rationale: str,
                        actor: str = config.AGENT_ID) -> dict:
    """Freeze an idea before it meets the holdout: the spec of an in-sample run, the sign you expect, and why."""
    if expected_sign not in ("+", "-"):
        raise ValueError('expected_sign must be "+" or "-"')
    if len((rationale or "").strip()) < 20:
        raise ValueError("Give an economic rationale of at least a sentence.")
    run = get_run(conn, in_sample_run)
    if run["period"] != "in_sample":
        raise ValueError("Register from an in-sample run.")
    spec = json.dumps(run["spec"], sort_keys=True)
    dup = conn.execute("SELECT hypothesis_id FROM hypotheses WHERE spec=?", (spec,)).fetchone()
    if dup:
        raise ValueError(f"This exact signal is already registered as {dup[0]}.")
    n = trials(conn)
    hid = f"HYP-{conn.execute('SELECT COUNT(*) FROM hypotheses').fetchone()[0] + 1:03d}"
    conn.execute("INSERT INTO hypotheses VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (hid, name.strip(), spec, expected_sign, rationale.strip(), run["run_id"], run["t_stat"], n,
                  hurdle(n), None, None, "registered", actor, _now()))
    conn.commit()
    audit(conn, actor, "registered", hid, {"run": run["run_id"], "expected_sign": expected_sign})
    return get_hypothesis(conn, hid)


def get_hypothesis(conn, hypothesis_id: str) -> dict:
    r = conn.execute("SELECT * FROM hypotheses WHERE hypothesis_id=?", (hypothesis_id.upper(),)).fetchone()
    if not r:
        raise LookupError(f"No hypothesis {hypothesis_id!r}")
    d = _hyp(r)
    d["decisions"] = [dict(x) for x in conn.execute(
        "SELECT reviewer, decision, rationale, at FROM decisions WHERE hypothesis_id=? ORDER BY rowid", (d["hypothesis_id"],))]
    d["clears_hurdle_in_sample"] = abs(d["in_sample_t"]) >= d["hurdle_t"]
    return d


def list_hypotheses(conn) -> list[dict]:
    return [get_hypothesis(conn, r[0]) for r in conn.execute("SELECT hypothesis_id FROM hypotheses ORDER BY 1")]


def test_holdout(conn, hypothesis_id: str, actor: str = config.AGENT_ID) -> dict:
    """Run a registered hypothesis on the holdout, once."""
    h = get_hypothesis(conn, hypothesis_id)
    if h["holdout_run"]:
        raise PermissionError(f"{h['hypothesis_id']} was already tested on the holdout ({h['holdout_run']}). "
                              "The holdout is used once per hypothesis; register a new one to try a change.")
    m = backtest.run(h["spec"], "holdout")
    rid = f"RUN-{conn.execute('SELECT COUNT(*) FROM runs').fetchone()[0] + 1:03d}"
    conn.execute("INSERT INTO runs VALUES (?,?,?,?,?,?)",
                 (rid, json.dumps(m["spec"], sort_keys=True), "holdout", json.dumps(m), actor, _now()))
    sign_ok = (m["t_stat"] > 0) == (h["expected_sign"] == "+")
    passed = sign_ok and abs(m["t_stat"]) >= config.HOLDOUT_T
    conn.execute("UPDATE hypotheses SET holdout_run=?, holdout_t=?, status=? WHERE hypothesis_id=?",
                 (rid, m["t_stat"], "passed_holdout" if passed else "failed_holdout", h["hypothesis_id"]))
    conn.commit()
    audit(conn, actor, "holdout_test", h["hypothesis_id"], {"run": rid, "t_stat": m["t_stat"], "passed": passed})
    return {"hypothesis": get_hypothesis(conn, h["hypothesis_id"]), "holdout_run": rid, **_summary(m),
            "passed": passed, "rule": f"right sign and |t| >= {config.HOLDOUT_T}"}


def decide_promotion(conn, hypothesis_id: str, reviewer: str, decision: str, rationale: str) -> dict:
    """A person promotes a signal to the candidate list for portfolio review, or rejects it."""
    reviewer, decision = (reviewer or "").strip(), (decision or "").strip().lower()
    if not reviewer or _is_agent(reviewer):
        raise PermissionError("Promotion decisions must be made by a named person, not the agent.")
    if not (rationale or "").strip():
        raise ValueError("A written rationale is required.")
    if decision not in ("promote", "reject"):
        raise ValueError("Decision must be promote or reject.")
    h = get_hypothesis(conn, hypothesis_id)
    if h["status"] in ("promoted", "rejected"):
        raise ValueError(f"{h['hypothesis_id']} is already {h['status']}.")
    if decision == "promote":
        if h["status"] != "passed_holdout":
            raise ValueError("Only a hypothesis that passed its holdout test can be promoted.")
    new = "promoted" if decision == "promote" else "rejected"
    conn.execute("INSERT INTO decisions VALUES (?,?,?,?,?)", (h["hypothesis_id"], reviewer, decision, rationale.strip(), _now()))
    conn.execute("UPDATE hypotheses SET status=? WHERE hypothesis_id=?", (new, h["hypothesis_id"]))
    conn.commit()
    audit(conn, reviewer, f"decision:{decision}", h["hypothesis_id"], {"rationale": rationale.strip()})
    return get_hypothesis(conn, h["hypothesis_id"])


def status(conn) -> dict:
    hs = list_hypotheses(conn)
    n = trials(conn)
    return {"in_sample": config.IN_SAMPLE, "holdout": config.HOLDOUT, "trials": n, "hurdle_t_now": hurdle(n),
            "hypotheses": [{k: h[k] for k in ("hypothesis_id", "name", "expected_sign", "in_sample_t", "hurdle_t",
                                                "holdout_t", "status")} for h in hs]}


# ---- research notes with checked citations ---------------------------------------------------------------------

CITE = re.compile(r"\[((?:RUN|HYP)-\d{3})\]")
NUM = re.compile(r"(?<![\w-])[-+−]?\d+(?:\.\d+)?%?")


def _values(obj) -> list[float]:
    out = []
    if isinstance(obj, bool):
        return out
    if isinstance(obj, (int, float)):
        return [float(obj)]
    if isinstance(obj, dict):
        for v in obj.values():
            out += _values(v)
    if isinstance(obj, list):
        for v in obj:
            out += _values(v)
    return out


def _numbers(line: str) -> list[str]:
    clean = CITE.sub("", line)
    clean = re.sub(r"\b(19|20)\d\d(-\d\d(-\d\d)?)?\b", "", clean)  # years and dates are not figures
    return [n for n in NUM.findall(clean) if n.strip("%+-−") not in ("", "0", "1", "2", "3", "4", "5", "10")]


def check_note(conn, body: str) -> dict:
    """Every cited id exists; every figure on a cited line is found (to its shown precision) in a cited source;
    figures on lines without a citation are listed."""
    problems, unsupported, uncited, cited_ids = [], [], [], set()
    for ln, line in enumerate(body.splitlines(), 1):
        ids = CITE.findall(line)
        nums = _numbers(line)
        if not ids:
            uncited += [{"line": ln, "figure": n} for n in nums]
            continue
        vals = []
        for i in ids:
            cited_ids.add(i)
            try:
                src = get_run(conn, i) if i.startswith("RUN") else get_hypothesis(conn, i)
                vals += _values(src)
            except LookupError:
                problems.append({"line": ln, "issue": f"{i} does not exist"})
        for n in nums:
            x = float(n.replace("%", "").replace("−", "-"))
            dp = len(n.split(".")[1].rstrip("%")) if "." in n else 0
            tol = 0.5 * 10 ** -dp + 1e-9
            if not any(abs(abs(x) - abs(v)) <= tol for v in vals):
                unsupported.append({"line": ln, "figure": n, "cited": ids})
    return {"cited_ids": sorted(cited_ids), "missing_sources": problems, "unsupported_figures": unsupported,
            "uncited_figures": uncited, "passed": not problems and not unsupported and not uncited}


def save_note(conn, title: str, body: str, actor: str = config.AGENT_ID) -> dict:
    chk = check_note(conn, body)
    nid = f"NOTE-{conn.execute('SELECT COUNT(*) FROM notes').fetchone()[0] + 1:03d}"
    conn.execute("INSERT INTO notes VALUES (?,?,?,?,?,?)", (nid, title.strip(), body, json.dumps(chk), actor, _now()))
    conn.commit()
    audit(conn, actor, "note_saved", nid, {"passed": chk["passed"]})
    return {"note_id": nid, "check": chk}


def list_notes(conn) -> list[dict]:
    return [{**dict(r), "check_result": json.loads(r["check_result"])}
            for r in conn.execute("SELECT * FROM notes ORDER BY note_id DESC")]


def audit_trail(conn, limit: int = 300) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,))]


def reset(conn) -> None:
    for t in ("runs", "hypotheses", "decisions", "notes", "audit"):
        conn.execute(f"DELETE FROM {t}")
    conn.commit()
