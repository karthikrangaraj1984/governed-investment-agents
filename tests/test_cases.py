import pytest

from breaks import cases
from breaks.explain import explain
from breaks.recon import find_breaks


def test_self_clearing_break_is_cleared_by_policy(conn):
    r = cases.propose_resolution(conn, "POS-EQ001", "TIMING_LATE_BOOKING", "Late booking T-5007.", "None")
    assert r["status"] == "cleared_by_policy" and not r["needs_review"]


def test_disagreeing_with_the_rules_engine_needs_review(conn):
    r = cases.propose_resolution(conn, "POS-EQ001", "STALE_PRICE", "Looks like a price issue.", "Reprice")
    assert r["status"] == "pending_review"
    assert any("differs from the rules engine" in x for x in r["review_reasons"])


def test_agent_cannot_decide_and_rationale_is_required(conn):
    r = cases.propose_resolution(conn, "POS-EQ003", "STALE_PRICE", "PB price = prior close.", "Ask PB to reprice")
    with pytest.raises(PermissionError):
        cases.record_decision(conn, r["resolution_id"], "agent:break-explainer", "accept", "fine")
    with pytest.raises(ValueError):
        cases.record_decision(conn, r["resolution_id"], "A. Rao", "accept", "  ")
    assert cases.record_decision(conn, r["resolution_id"], "A. Rao", "accept", "Checked VendorA")["status"] == "accepted"


def test_large_adjustment_needs_two_different_approvers(conn):
    r = cases.propose_resolution(conn, "POS-EQ004", "MISSING_INTERNAL_TRADE", "ORD-9917", "Book it", -520440.0)
    rid = r["resolution_id"]
    assert cases.record_decision(conn, rid, "A. Rao", "accept", "Desk confirmed")["status"] == "pending_second_approval"
    with pytest.raises(PermissionError):
        cases.record_decision(conn, rid, "a. rao", "accept", "again")
    assert cases.record_decision(conn, rid, "B. Iyer", "accept", "Agree")["status"] == "accepted"


def test_unexplained_cannot_be_accepted(conn):
    r = cases.propose_resolution(conn, "POS-EQ006", "UNEXPLAINED", "No trade explains 1,375.", "Ask PB")
    with pytest.raises(ValueError):
        cases.record_decision(conn, r["resolution_id"], "A. Rao", "accept", "ok")
    assert cases.record_decision(conn, r["resolution_id"], "A. Rao", "escalate", "Needs PB")["status"] == "escalated"


def test_new_proposal_supersedes_the_open_one(conn):
    a = cases.propose_resolution(conn, "POS-EQ003", "PRICE_SOURCE_DIFFERENCE", "x", "y")
    b = cases.propose_resolution(conn, "POS-EQ003", "STALE_PRICE", "x", "y")
    assert cases.get_resolution(conn, a["resolution_id"])["status"] == "superseded"
    assert cases.latest(conn, "POS-EQ003")["resolution_id"] == b["resolution_id"]


def test_signoff_is_blocked_until_every_break_is_resolved(conn):
    with pytest.raises(ValueError):
        cases.sign_off_nav(conn, "A. Rao")
    for b in find_breaks():
        x = explain(b["break_id"])
        cause = x["cause"] if x["cause"] != "UNEXPLAINED" else "MISSING_INTERNAL_TRADE"  # pretend it was found
        r = cases.propose_resolution(conn, b["break_id"], cause, "evidence", "action")
        if r["status"] != "cleared_by_policy":
            cases.record_decision(conn, r["resolution_id"], "A. Rao", "accept", "ok")
    with pytest.raises(PermissionError):
        cases.sign_off_nav(conn, "agent:break-explainer")
    st = cases.sign_off_nav(conn, "A. Rao", "9am meeting")
    assert st["signed_off"]["signed_by"] == "A. Rao"
    actors = {a["actor_type"] for a in cases.audit_trail(conn)}
    assert actors == {"agent", "person"}
