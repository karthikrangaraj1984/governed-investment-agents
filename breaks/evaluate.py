"""Score explanations against the answer key in data/eval/expected_breaks.csv.

    python -m breaks.evaluate            # the rules engine (free, deterministic)
    python -m breaks.evaluate --agent    # the latest resolutions the agent proposed (run the agent first)

Each break is scored on three things: the cause, the side in error, and whether it was routed to a reviewer.
Breaks the engine raised that are not in the key (false alarms) and planted breaks it missed are listed too."""
from __future__ import annotations

import argparse
import csv
import sys

from govdata.catalog import DATA_ROOT

from .cases import connect, latest
from .explain import explain
from .recon import find_breaks


def answer_key() -> dict[str, dict]:
    with open(DATA_ROOT / "eval" / "expected_breaks.csv", encoding="utf-8") as fh:
        return {r["break_key"]: r for r in csv.DictReader(fh)}


def score(predict) -> dict:
    """`predict(break)` returns {"cause", "side_in_error", "needs_review"} or None if there is no prediction."""
    key = answer_key()
    rows, found = [], set()
    for b in find_breaks():
        exp = key.get(b["break_key"])
        found.add(b["break_key"])
        p = predict(b)
        row = {"break_id": b["break_id"], "expected": exp["expected_cause"] if exp else "(not planted)",
               "predicted": p["cause"] if p else "(none)"}
        if exp is None:
            row.update(cause_ok=False, side_ok=False, review_ok=False, note="false alarm")
        elif p is None:
            row.update(cause_ok=False, side_ok=False, review_ok=False, note="no prediction")
        else:
            side = p.get("side_in_error")
            row.update(cause_ok=p["cause"] == exp["expected_cause"],
                       side_ok=None if side is None else side == exp["expected_side"],
                       review_ok=p["needs_review"] == (exp["needs_review"] == "yes"), note="")
        rows.append(row)
    missed = sorted(set(key) - found)
    n = len(key)
    cause = sum(r["cause_ok"] for r in rows if r["expected"] != "(not planted)")
    return {"planted": n, "raised": len(rows), "missed": missed,
            "false_alarms": [r["break_id"] for r in rows if r["note"] == "false alarm"],
            "cause_accuracy": round(cause / n, 3) if n else None,
            "side_accuracy": _share([r["side_ok"] for r in rows if r["note"] == "" and r["side_ok"] is not None], n),
            "routing_accuracy": round(sum(r["review_ok"] for r in rows if r["note"] == "") / n, 3) if n else None,
            "rows": rows}


def _share(oks: list, n: int):
    """Share correct out of the planted breaks; None when nothing was predicted (e.g. the agent gives no side)."""
    return round(sum(oks) / n, 3) if oks and n else None


def rules_engine() -> dict:
    return score(lambda b: explain(b["break_id"]))


def agent(conn=None) -> dict:
    conn = conn or connect()

    def pred(b):
        r = latest(conn, b["break_id"])
        if r is None:
            return None
        return {"cause": r["cause"], "needs_review": r["needs_review"]}
    return score(pred)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--agent", action="store_true", help="Score the agent's latest proposals instead")
    args = ap.parse_args(argv)
    res = agent() if args.agent else rules_engine()
    print(f"{'break':<12} {'expected':<30} {'predicted':<30} cause side review")
    for r in res["rows"]:
        print(f"{r['break_id']:<12} {r['expected']:<30} {r['predicted']:<30} "
              f"{'ok' if r['cause_ok'] else 'X':<5} {'-' if r['side_ok'] is None else 'ok' if r['side_ok'] else 'X':<4} {'ok' if r['review_ok'] else 'X'}"
              f"  {r['note']}")
    print(f"\nPlanted {res['planted']}, raised {res['raised']}, missed {len(res['missed'])}, "
          f"false alarms {len(res['false_alarms'])}")
    side = "n/a" if res["side_accuracy"] is None else f"{res['side_accuracy']:.0%}"
    print(f"Cause accuracy {res['cause_accuracy']:.0%} · side in error {side} · "
          f"routing to reviewer {res['routing_accuracy']:.0%}")
    return 0 if res["cause_accuracy"] == 1 else 1


if __name__ == "__main__":
    sys.exit(main())
