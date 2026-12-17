import json

from breaks import cases, tools
from breaks.agent import TOOL_SPECS, BreakTools, answer, validate

from .fake_claude import FakeClient


def test_agent_has_no_way_to_decide_or_sign_off():
    names = {t["name"] for t in TOOL_SPECS} | set(tools.REGISTRY)
    assert not names & {"record_decision", "accept_resolution", "sign_off_nav", "signoff"}


def test_inputs_are_validated_before_tools_run(conn):
    assert validate("get_break", {"break_id": 5})
    assert validate("propose_resolution", {"break_id": "POS-EQ001", "cause": "GUESS", "commentary": "x",
                                           "proposed_action": "y"})
    assert validate("get_break", {"break_id": "POS-EQ001", "extra": 1})
    out = json.loads(BreakTools(conn).call("get_break", {"break_id": 5}))
    assert "Invalid input" in out["error"]


def test_agent_loop_proposes_a_resolution_for_review(conn):
    client = FakeClient()
    text = answer(client, BreakTools(conn), [{"role": "user", "content": "Investigate POS-EQ004"}])
    assert "with a reviewer" in text
    r = cases.latest(conn, "POS-EQ004")
    assert r["status"] == "pending_review" and r["created_by"] == "agent:break-explainer"
    req = client.requests[0]
    assert req["model"] == "claude-opus-5-5" and req["thinking"] == {"type": "adaptive"}
    assert req["system"][0]["cache_control"] and req["tools"][-1]["cache_control"]
