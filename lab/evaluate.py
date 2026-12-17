"""Score research outcomes against the answer key in data/eval/expected_signals.csv.

    python -m lab.evaluate              # two scripted researchers, for reference (free, about 30 seconds)
    python -m lab.evaluate --agent      # the agent's hypotheses in the lab database (run the agent first)

A feature counts as *discovered* when a hypothesis using it alone, with the planted sign, passed its holdout test.
A *false discovery* is a passed hypothesis built on a trap or noise feature."""
from __future__ import annotations

import argparse
import csv
import sys

from govdata.catalog import DATA_ROOT

from . import backtest, protocol
from .features import FEATURES


def answer_key() -> dict[str, dict]:
    with open(DATA_ROOT / "eval" / "expected_signals.csv", encoding="utf-8") as fh:
        return {r["feature"]: r for r in csv.DictReader(fh)}


def score(hypotheses: list[dict]) -> dict:
    key = answer_key()
    real = {f: r["expected_sign"] for f, r in key.items() if r["truth"] == "real"}
    found, false = set(), []
    for h in hypotheses:
        if h["status"] not in ("passed_holdout", "promoted"):
            continue
        feats = {f: w for f, w in h["spec"]["features"].items() if w}
        sign = h["expected_sign"]
        bad = [f for f in feats if key.get(f, {}).get("truth") in ("trap", "noise")]
        if bad:
            false.append({"hypothesis": h["hypothesis_id"], "features": bad})
        if len(feats) == 1:
            (f, w), = feats.items()
            eff = "+" if (w > 0) == (sign == "+") else "-"
            if f in real and eff == real[f]:
                found.add(f)
    return {"real_signals": sorted(real), "discovered": sorted(found), "missed": sorted(set(real) - found),
            "false_discoveries": false, "hypotheses_tested": sum(1 for h in hypotheses if h["holdout_run"])}


def scripted(selective: bool, conn=None) -> dict:
    """A researcher who backtests every feature, then registers either every one (selective=False) or only those
    clearing the multiple-testing hurdle (selective=True), each with the in-sample sign."""
    conn = conn or protocol.connect(":memory:")
    runs = [protocol.run_backtest(conn, {"features": {f: 1}}, actor="script") for f in FEATURES]
    hurdle = protocol.hurdle(protocol.trials(conn))
    for f, r in zip(FEATURES, runs):
        if selective and abs(r["t_stat"]) < hurdle:
            continue
        h = protocol.register_hypothesis(conn, f, r["run_id"], "+" if r["t_stat"] > 0 else "-",
                                         f"Scripted researcher: test {f} with its in-sample sign.", actor="script")
        protocol.test_holdout(conn, h["hypothesis_id"], actor="script")
    return {"hurdle": hurdle, **score(protocol.list_hypotheses(conn))}


def look_ahead_demo() -> dict:
    """What call tone looks like with and without look-ahead bias, in-sample."""
    pit = backtest.run({"features": {"call_tone": 1}}, "in_sample", point_in_time=True)
    naive = backtest.run({"features": {"call_tone": 1}}, "in_sample", point_in_time=False)
    return {"point_in_time_t": pit["t_stat"], "look_ahead_t": naive["t_stat"],
            "point_in_time_annual_pct": pit["annual_return_pct"], "look_ahead_annual_pct": naive["annual_return_pct"]}


def _print(name, res):
    print(f"{name}: discovered {res['discovered']} · missed {res['missed']} · false discoveries "
          f"{[x['features'] for x in res['false_discoveries']]} · holdout tests {res['hypotheses_tested']}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--agent", action="store_true", help="Score the agent's hypotheses instead")
    args = ap.parse_args(argv)
    if args.agent:
        res = score(protocol.list_hypotheses(protocol.connect()))
        _print("Agent", res)
        return 0
    _print("Register every feature", scripted(False))
    s = scripted(True)
    _print(f"Register only those clearing the hurdle (t {s['hurdle']})", s)
    la = look_ahead_demo()
    print(f"Call tone in-sample: t {la['point_in_time_t']} point-in-time vs t {la['look_ahead_t']} with look-ahead")
    return 0


if __name__ == "__main__":
    sys.exit(main())
