from breaks import evaluate
from breaks.explain import explain
from breaks.recon import find_breaks, nav_bridge


def test_rules_engine_matches_the_answer_key():
    res = evaluate.rules_engine()
    assert res["missed"] == [] and res["false_alarms"] == []
    assert res["cause_accuracy"] == res["side_accuracy"] == res["routing_accuracy"] == 1


def test_nav_bridge_reconciles_to_within_tolerance():
    nb = nav_bridge()
    assert abs(nb["within_tolerance"]) < 1_000  # two tiny yen positions inside the FX tolerance
    assert round(sum(s["impact_usd"] for s in nb["steps"]) + nb["within_tolerance"], 2) == nb["difference"]


def test_evidence_names_records():
    assert any("ORD-9917" in e for e in explain("POS-EQ004")["evidence"])
    assert any("REC-311" in e for e in explain("CASH-EUR")["evidence"])
    assert any("CA-901" in e for e in explain("POS-EQ002")["evidence"])


def test_one_fx_cause_behind_four_breaks():
    fx = [b["break_id"] for b in find_breaks() if explain(b["break_id"])["cause"] == "FX_RATE_DIFFERENCE"]
    assert sorted(fx) == ["CASH-JPY", "POS-EQ026", "POS-EQ028", "POS-EQ030"]
