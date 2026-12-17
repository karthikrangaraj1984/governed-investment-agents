"""Command line for the human steps and quick checks.

    python -m breaks.cli init                       create the workflow database
    python -m breaks.cli reset                      delete all resolutions, decisions, sign-offs and audit
    python -m breaks.cli breaks                     today's breaks with the rules engine's cause
    python -m breaks.cli explain POS-EQ003          one break, with evidence
    python -m breaks.cli pending                    resolutions waiting for a person
    python -m breaks.cli decide RES-POS-EQ003-1 --reviewer "A. Rao" --decision accept --rationale "..."
    python -m breaks.cli signoff --person "A. Rao" [--note "..."]
    python -m breaks.cli audit"""
from __future__ import annotations

import argparse
import json
import sys

from . import cases
from .explain import explain
from .recon import find_breaks, nav_bridge


def main(argv=None):
    ap = argparse.ArgumentParser(description="Break explainer: human steps and checks")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    sub.add_parser("reset")
    sub.add_parser("breaks")
    e = sub.add_parser("explain")
    e.add_argument("break_id")
    sub.add_parser("pending")
    d = sub.add_parser("decide")
    d.add_argument("resolution_id")
    d.add_argument("--reviewer", required=True)
    d.add_argument("--decision", required=True, choices=["accept", "reject", "escalate"])
    d.add_argument("--rationale", required=True)
    s = sub.add_parser("signoff")
    s.add_argument("--person", required=True)
    s.add_argument("--note", default="")
    sub.add_parser("audit")
    args = ap.parse_args(argv)
    conn = cases.connect()
    try:
        if args.cmd == "init":
            print(f"Workflow database ready at {cases.config.DB_PATH}")
        elif args.cmd == "reset":
            cases.reset(conn)
            print("Cleared resolutions, decisions, sign-offs and audit trail.")
        elif args.cmd == "breaks":
            nb = nav_bridge()
            print(f"As of {nb['as_of']}: our NAV USD {nb['nav_internal']:,.2f}, prime broker USD {nb['nav_pb']:,.2f}\n")
            for b in find_breaks():
                x = explain(b["break_id"])
                print(f"{b['break_id']:<11} {', '.join(b['fields']):<16} USD {b['break_value_usd']:>15,.2f} "
                      f"{b['break_value_bps']:>8.2f} bp  {x['cause']:<29} {'REVIEW' if x['needs_review'] else ''}")
        elif args.cmd == "explain":
            print(json.dumps(explain(args.break_id), indent=1, default=str))
        elif args.cmd == "pending":
            for r in cases.list_resolutions(conn):
                if r["status"] in cases.OPEN:
                    print(f"{r['resolution_id']:<20} {r['status']:<24} {r['cause']:<29} {r['proposed_action']}")
        elif args.cmd == "decide":
            r = cases.record_decision(conn, args.resolution_id, args.reviewer, args.decision, args.rationale)
            print(f"{r['resolution_id']} is now {r['status']}")
        elif args.cmd == "signoff":
            st = cases.sign_off_nav(conn, args.person, args.note)
            print(f"NAV for {st['as_of']} signed off by {st['signed_off']['signed_by']}")
        elif args.cmd == "audit":
            for a in cases.audit_trail(conn):
                print(f"{a['at']}  {a['actor_type']:<6} {a['actor']:<24} {a['action']:<18} {a['ref'] or ''}")
    except (LookupError, ValueError, PermissionError) as exc:
        print(f"Refused: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
