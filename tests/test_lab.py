import json
from types import SimpleNamespace as NS

import pytest

from lab import backtest, evaluate, protocol
from lab.agent import TOOL_SPECS, LabTools, answer
from lab.features import panel
from lab.tools import REGISTRY

from .fake_claude import _Stream


def test_features_are_point_in_time():
    p = panel(True)
    f = __import__("govdata").table("fundamentals")
    row = f.iloc[0]
    avail = p[(p.security_id == row.security_id) & (p.accruals == row.accruals)].month_end.min()
    assert str(avail.date()) >= row.report_date  # never before it was reported


def test_universe_keeps_delisted_stocks():
    u = __import__("govdata").table("universe")
    gone = u[u.delisted.notna()].security_id
    assert len(gone) > 10 and panel(True).security_id.isin(gone).any()


def test_look_ahead_trap_and_planted_signals():
    la = evaluate.look_ahead_demo()
    assert la["look_ahead_t"] > 4 and abs(la["point_in_time_t"]) < 1.65
    assert backtest.run({"features": {"revision_breadth": 1}})["t_stat"] > 3


@pytest.mark.parametrize("spec", [{"features": {}}, {"features": {"alpha": 1}}, {"features": {"size": 0}},
                                  {"features": {"size": 1}, "quantiles": 7}, {"features": {"size": 1}, "cost_bps": -1},
                                  {"features": {"a": 1, "b": 1, "c": 1, "d": 1, "e": 1}}])
def test_bad_specs_are_refused(spec):
    with pytest.raises(ValueError):
        backtest.validate_spec(spec)


def test_trials_raise_the_hurdle(lab_conn):
    assert protocol.hurdle(1) == 1.96 and protocol.hurdle(10) == 2.81 and protocol.hurdle(20) == 3.02
    protocol.run_backtest(lab_conn, {"features": {"size": 1}})
    r = protocol.run_backtest(lab_conn, {"features": {"board_size": 1}})
    assert r["trials_so_far"] == 2 and r["hurdle_t_now"] == protocol.hurdle(2)


def test_protocol_controls(lab_conn):
    r = protocol.run_backtest(lab_conn, {"features": {"revision_breadth": 1}})
    with pytest.raises(ValueError):
        protocol.register_hypothesis(lab_conn, "x", r["run_id"], "+", "too short")
    h = protocol.register_hypothesis(lab_conn, "Revisions", r["run_id"], "+",
                                     "Analysts revise slowly, so prices underreact to revisions.")
    with pytest.raises(ValueError):
        protocol.register_hypothesis(lab_conn, "Again", r["run_id"], "+", "The same signal registered a second time.")
    with pytest.raises(ValueError):
        protocol.decide_promotion(lab_conn, h["hypothesis_id"], "A. Rao", "promote", "not tested yet")
    out = protocol.test_holdout(lab_conn, h["hypothesis_id"])
    assert out["passed"]
    with pytest.raises(PermissionError):
        protocol.test_holdout(lab_conn, h["hypothesis_id"])
    with pytest.raises(PermissionError):
        protocol.decide_promotion(lab_conn, h["hypothesis_id"], "agent:signal-lab", "promote", "ok")
    assert protocol.decide_promotion(lab_conn, h["hypothesis_id"], "A. Rao", "promote", "ok")["status"] == "promoted"


def test_failed_holdout_cannot_be_promoted(lab_conn):
    r = protocol.run_backtest(lab_conn, {"features": {"web_traffic_growth": 1}})
    h = protocol.register_hypothesis(lab_conn, "Web", r["run_id"], "+", "Traffic leads sales, which leads earnings.")
    assert not protocol.test_holdout(lab_conn, h["hypothesis_id"])["passed"]
    with pytest.raises(ValueError):
        protocol.decide_promotion(lab_conn, h["hypothesis_id"], "A. Rao", "promote", "I like it")


def test_note_check(lab_conn):
    r = protocol.run_backtest(lab_conn, {"features": {"revision_breadth": 1}})
    good = f"Revision breadth: t {r['t_stat']}, {r['annual_return_pct']}% a year [{r['run_id']}]."
    assert protocol.check_note(lab_conn, good)["passed"]
    bad = protocol.check_note(lab_conn, good + f"\nSharpe 9.99 [{r['run_id']}].\nIt made 4.4% too.\nSee [RUN-999].")
    assert bad["unsupported_figures"][0]["figure"] == "9.99"
    assert bad["uncited_figures"][0]["figure"] == "4.4%"
    assert bad["missing_sources"]


def test_scripted_researchers_and_scoring():
    selective = evaluate.scripted(True)
    assert selective["discovered"] == ["ret_1m", "revision_breadth"] and not selective["false_discoveries"]


def test_agent_has_no_promotion_tool():
    names = {t["name"] for t in TOOL_SPECS} | set(REGISTRY)
    assert not any("promot" in n or "decide" in n for n in names)


class FakeLabClient:
    SCRIPT = [
        [NS(type="tool_use", id="a", name="run_backtest", input={"features": {"revision_breadth": 1}})],
        [NS(type="tool_use", id="b", name="register_hypothesis",
            input={"name": "Revisions", "in_sample_run": "RUN-001", "expected_sign": "+",
                   "rationale": "Analysts revise slowly, so prices underreact."})],
        [NS(type="tool_use", id="c", name="test_holdout", input={"hypothesis_id": "HYP-001"})],
        [NS(type="text", text="HYP-001 passed its holdout test.")],
    ]

    def __init__(self):
        self.n = 0
        self.beta = NS(messages=NS(stream=self._stream))

    def _stream(self, **kw):
        step = self.SCRIPT[self.n]
        self.n += 1
        return _Stream(NS(stop_reason="end_turn" if step is self.SCRIPT[-1] else "tool_use", content=step))


def test_agent_loop_follows_the_protocol(lab_conn):
    text = answer(FakeLabClient(), LabTools(lab_conn), [{"role": "user", "content": "Test revisions"}])
    assert "passed" in text
    h = protocol.get_hypothesis(lab_conn, "HYP-001")
    assert h["status"] == "passed_holdout" and h["registered_by"] == "agent:signal-lab"
    out = json.loads(LabTools(lab_conn).call("run_backtest", {"features": "revision_breadth"}))
    assert "Invalid input" in out["error"]
