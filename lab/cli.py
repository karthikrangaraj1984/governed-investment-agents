"""Command line for the human steps and quick checks.

    python -m lab.cli init | reset
    python -m lab.cli backtest revision_breadth=1 accruals=-1 [--sector]
    python -m lab.cli status                        trials, hurdle and hypotheses
    python -m lab.cli decide HYP-001 --reviewer "A. Rao" --decision promote --rationale "..."
    python -m lab.cli notes | audit"""
from __future__ import annotations

import argparse
import sys

from . import protocol


def main(argv=None):
    ap = argparse.ArgumentParser(description="Signal lab: human steps and checks")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    sub.add_parser("reset")
    b = sub.add_parser("backtest")
    b.add_argument("weights", nargs="+", help="feature=weight")
    b.add_argument("--sector", action="store_true", help="Neutralise within sectors")
    sub.add_parser("status")
    d = sub.add_parser("decide")
    d.add_argument("hypothesis_id")
    d.add_argument("--reviewer", required=True)
    d.add_argument("--decision", required=True, choices=["promote", "reject"])
    d.add_argument("--rationale", required=True)
    sub.add_parser("notes")
    sub.add_parser("audit")
    args = ap.parse_args(argv)
    conn = protocol.connect()
    try:
        if args.cmd == "init":
            print(f"Lab database ready at {protocol.config.DB_PATH}")
        elif args.cmd == "reset":
            protocol.reset(conn)
            print("Cleared runs, hypotheses, decisions, notes and audit trail.")
        elif args.cmd == "backtest":
            w = {k: float(v) for k, v in (x.split("=") for x in args.weights)}
            r = protocol.run_backtest(conn, {"features": w, "neutralize": "sector" if args.sector else None},
                                      actor="cli")
            print(f"{r['run_id']}: t {r['t_stat']}, {r['annual_return_pct']}% a year net, Sharpe {r['sharpe']}, "
                  f"IC {r['ic_mean']}, turnover {r['avg_turnover_pct']}% · hurdle now t {r['hurdle_t_now']} "
                  f"after {r['trials_so_far']} trials")
        elif args.cmd == "status":
            s = protocol.status(conn)
            print(f"{s['trials']} in-sample trials; hurdle now t {s['hurdle_t_now']}")
            for h in s["hypotheses"]:
                print(f"{h['hypothesis_id']}  {h['name']:<28} {h['expected_sign']}  in-sample t {h['in_sample_t']:>6} "
                      f"(hurdle {h['hurdle_t']})  holdout t {h['holdout_t']}  {h['status']}")
        elif args.cmd == "decide":
            h = protocol.decide_promotion(conn, args.hypothesis_id, args.reviewer, args.decision, args.rationale)
            print(f"{h['hypothesis_id']} is now {h['status']}")
        elif args.cmd == "notes":
            for n in protocol.list_notes(conn):
                print(f"{n['note_id']}  {n['title']}  check {'passed' if n['check_result']['passed'] else 'FAILED'}")
        elif args.cmd == "audit":
            for a in protocol.audit_trail(conn):
                print(f"{a['at']}  {a['actor_type']:<6} {a['actor']:<20} {a['action']:<16} {a['ref'] or ''}")
    except (LookupError, ValueError, PermissionError) as exc:
        print(f"Refused: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
