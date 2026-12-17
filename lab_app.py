"""Signal Lab — web app.

    python -m streamlit run lab_app.py

Pages: Overview, Backtest, Ask the analyst (Claude chat with the same tools as the MCP server), Hypotheses (holdout
results and the human promotion step), Notes, Data catalog and Audit trail. All data is synthetic."""
from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

import govdata
from lab import config, protocol
from lab.agent import DEFAULT_MODEL, LabTools, make_client, stream_turn
from lab.backtest import run as run_bt
from lab.features import FEATURES
from ui import FG, apply_style, chat_page, esc, md_safe, nav, section, tiles, title

PAGES = ["Overview", "Backtest", "Ask the analyst", "Hypotheses", "Notes", "Data catalog", "Audit trail"]
SUGGESTIONS = [
    "Which of the available features predict next-month returns? Follow the protocol and write a research note.",
    "Test whether analyst revision breadth predicts returns, and whether sector-neutralising helps.",
    "Call tone looks like a great signal to me. Test it properly.",
    "Web traffic growth has t 1.9 in-sample. Should we register it?",
]
SERIES = ["#257de0", "#f47230"]  # categorical slots 1-2, validated
STATUS_STYLE = {"registered": ("#F0EEE6", "#4A4842"), "passed_holdout": ("#E4EFE1", "#2F5D2B"),
                "failed_holdout": ("#F6DDD3", "#8A3418"), "promoted": ("#DCE8F7", "#1F3A5F"),
                "rejected": ("#F6DDD3", "#8A3418")}

st.set_page_config(page_title="Signal Lab", page_icon="🧪", layout="wide", initial_sidebar_state="collapsed")
apply_style()
SYNTH = ("All 300 stocks, their returns, fundamentals and alternative data are synthetic, built from a known model "
         "so we can check which findings are real.")


def conn():
    if "lab_conn" not in st.session_state:
        st.session_state.lab_conn = protocol.connect()
    return st.session_state.lab_conn


def pill(status: str) -> str:
    bg, fg = STATUS_STYLE.get(status, ("#EEE", FG))
    return f'<span class="k-pill" style="background:{bg};color:{fg}">{esc(status.replace("_", " "))}</span>'


@st.cache_data(show_spinner=False)
def look_ahead() -> tuple[dict, dict]:
    spec = {"features": {"call_tone": 1}}
    return run_bt(spec, "in_sample", True), run_bt(spec, "in_sample", False)


def cum_chart(series: dict[str, list[dict]], height: int = 260):
    """Cumulative long-short return; one line per entry, named at its end (no legend needed)."""
    rows = []
    for name, monthly in series.items():
        c = 1.0
        for m in monthly:
            c *= 1 + m["return_pct"] / 100
            rows.append({"series": name, "month": m["month"], "growth": round((c - 1) * 100, 2)})
    df = pd.DataFrame(rows)
    names = list(series)
    color = alt.Color("series:N", scale=alt.Scale(domain=names, range=SERIES[:len(names)]), legend=None)
    base = alt.Chart(df).encode(x=alt.X("month:T", title=None, axis=alt.Axis(grid=False, format="%Y", tickCount="year")),
                                y=alt.Y("growth:Q", title="Cumulative return, %", axis=alt.Axis(gridOpacity=0.35)),
                                color=color)
    line = base.mark_line(strokeWidth=2)
    hover = base.mark_point(size=60, opacity=0).encode(
        tooltip=[alt.Tooltip("series:N"), alt.Tooltip("month:T", format="%b %Y"), alt.Tooltip("growth:Q", format=".1f")])
    ends = df.groupby("series").tail(1)
    labels = alt.Chart(ends).mark_text(align="left", dx=6, fontSize=12, color=FG).encode(
        x="month:T", y="growth:Q", text=alt.Text("series:N"))
    st.altair_chart((line + hover + labels).properties(height=height).configure(font="Inter")
                    .configure_axis(labelColor=FG, titleColor="#6F6D66", labelFontSize=12)
                    .configure_view(strokeWidth=0), width="stretch")


page = nav(PAGES)

# ---------------------------------------------------------------------------- Overview

if page == "Overview":
    s = protocol.status(conn())
    hs = s["hypotheses"]
    title("Signal Lab",
          f"Test whether a feature predicts next month's stock returns, under a protocol that keeps you honest. "
          f"<b>{s['trials']}</b> backtests so far, so a new result needs t ≥ <b>{s['hurdle_t_now']}</b> to beat "
          f"chance. <b>{sum(h['status'] == 'passed_holdout' for h in hs)}</b> of {len(hs)} registered hypotheses "
          "passed the holdout.", SYNTH)
    tiles([("In-sample", f"{config.IN_SAMPLE[0][:4]}–{config.IN_SAMPLE[1][:4]}", "for research; every run is a trial"),
           ("Holdout", f"{config.HOLDOUT[0][:4]}–{config.HOLDOUT[1][:4]}", "once per registered hypothesis"),
           ("Trials", f"{s['trials']}", f"hurdle now t {s['hurdle_t_now']}"),
           ("Promoted", f"{sum(h['status'] == 'promoted' for h in hs)}", "by a named reviewer")])
    pit, naive = look_ahead()
    section("Why point-in-time matters",
            f"Earnings-call tone, used from the quarter end instead of the day of the call, looks like a "
            f"t {naive['t_stat']} signal earning {naive['annual_return_pct']}% a year. Used from the day it was "
            f"public, it is t {pit['t_stat']}. The lab only builds point-in-time features.")
    cum_chart({"Look-ahead (wrong)": naive["monthly"], "Point-in-time": pit["monthly"]})
    section("The protocol")
    st.markdown(
        f"1. **Backtest in-sample.** Every run counts as a trial; the multiple-testing hurdle rises with each one.\n"
        f"2. **Register before the holdout.** Freeze the signal, the sign you expect and the economic reason.\n"
        f"3. **Test once on the holdout.** Pass means the right sign and |t| ≥ {config.HOLDOUT_T}.\n"
        f"4. **A person promotes.** Only a passed hypothesis can be promoted, by a named reviewer with a rationale.\n"
        f"5. **Notes are checked.** Every figure must be found in the run or hypothesis cited on its line.")

# ---------------------------------------------------------------------------- Backtest

elif page == "Backtest":
    title("Backtest", "Combine up to four features into a signal and test it in-sample. Each run is logged and "
                      "raises the hurdle for every later result.", SYNTH)
    picks = st.multiselect("Features", list(FEATURES), default=["revision_breadth"],
                           max_selections=config.MAX_FEATURES_PER_SIGNAL,
                           help="\n".join(f"{k}: {v}" for k, v in FEATURES.items()))
    cols = st.columns(max(1, len(picks)))
    weights = {f: cols[i].number_input(f"Weight: {f}", value=1.0, step=0.5, key=f"w_{f}") for i, f in enumerate(picks)}
    c1, c2, c3 = st.columns(3)
    neut = c1.checkbox("Neutralise within sectors")
    q = c2.selectbox("Quantiles", [5, 3, 10])
    cost = c3.number_input("Cost, bps one-way", value=config.DEFAULT_COST_BPS, min_value=0.0, max_value=100.0)
    if st.button("Run in-sample backtest", disabled=not picks):
        try:
            r = protocol.run_backtest(conn(), {"features": weights, "neutralize": "sector" if neut else None,
                                               "quantiles": q, "cost_bps": cost}, actor="web app")
            st.session_state.last_run = r["run_id"]
        except ValueError as exc:
            st.error(str(exc))
    if st.session_state.get("last_run"):
        r = protocol.get_run(conn(), st.session_state.last_run, monthly=True)
        clears = abs(r["t_stat"]) >= protocol.hurdle(protocol.trials(conn()))
        tiles([(r["run_id"], f"t {r['t_stat']}", f"{'clears' if clears else 'below'} hurdle "
                                                 f"{protocol.hurdle(protocol.trials(conn()))}"),
               ("Annual return, net", f"{r['annual_return_pct']}%", f"vol {r['annual_vol_pct']}%"),
               ("Sharpe", f"{r['sharpe']}", f"hit rate {r['hit_rate_pct']}%"),
               ("IC", f"{r['ic_mean']}", f"IC t {r['ic_t_stat']}"),
               ("Turnover", f"{r['avg_turnover_pct']}%", f"max drawdown {r['max_drawdown_pct']}%")])
        cum_chart({r["run_id"]: r["monthly"]})
    runs = protocol.list_runs(conn())
    if runs:
        section("All runs")
        st.dataframe(pd.DataFrame(runs), hide_index=True, width="stretch")

# ---------------------------------------------------------------------------- Ask the analyst

elif page == "Ask the analyst":
    chat_page("Claude researches with the same tools as the MCP server and works under the same protocol. It can "
              "register hypotheses and test them once on the holdout, but cannot promote a signal.",
              "Open <i>Show working</i> under an answer to see every backtest. " + SYNTH, SUGGESTIONS, make_client,
              lambda: LabTools(conn()), stream_turn, DEFAULT_MODEL, "Ask a research question…")

# ---------------------------------------------------------------------------- Hypotheses

elif page == "Hypotheses":
    hs = protocol.list_hypotheses(conn())
    title("Hypotheses", f"<b>{len(hs)}</b> registered. Register from the Backtest page's run ids, or let the analyst "
                        "do it. A person decides what is promoted.",
          f"Holdout pass: right sign and |t| ≥ {config.HOLDOUT_T}. " + SYNTH)
    runs = [r["run_id"] for r in protocol.list_runs(conn()) if r["period"] == "in_sample"]
    with st.expander("Register a hypothesis", expanded=not hs):
        c1, c2 = st.columns([1, 2])
        rid = c1.selectbox("In-sample run", runs) if runs else None
        sign = c1.radio("Expected sign", ["+", "-"], horizontal=True)
        name = c2.text_input("Name")
        why = c2.text_area("Economic rationale", height=80)
        if st.button("Register", disabled=not rid):
            try:
                protocol.register_hypothesis(conn(), name or rid, rid, sign, why, actor="web app")
                st.rerun()
            except (ValueError, LookupError) as exc:
                st.error(str(exc))
    for h in hs:
        with st.expander(f"{h['hypothesis_id']} · {h['name']} · {h['status'].replace('_', ' ')}",
                         expanded=h["status"] in ("registered", "passed_holdout")):
            hurdle_note = (f"clears the hurdle t {h['hurdle_t']}" if h["clears_hurdle_in_sample"]
                           else f"**below** the hurdle t {h['hurdle_t']} that applied after "
                                f"{h['trials_at_registration']} trials")
            st.markdown(f"{pill(h['status'])} &nbsp; signal `{h['spec']['features']}`"
                        f"{' sector-neutral' if h['spec']['neutralize'] else ''}, expected sign **{h['expected_sign']}**"
                        f"  \n**Rationale:** {md_safe(h['rationale'])}  \n**In-sample** t {h['in_sample_t']} "
                        f"({h['in_sample_run']}): {hurdle_note}.  \n**Holdout:** "
                        + (f"t {h['holdout_t']} ({h['holdout_run']})" if h["holdout_run"] else "not tested yet"),
                        unsafe_allow_html=True)
            for d in h["decisions"]:
                st.caption(f"{d['decision']} by {d['reviewer']}: {d['rationale']}")
            if h["status"] == "registered" and st.button("Test on holdout (once)", key=f"ho_{h['hypothesis_id']}"):
                protocol.test_holdout(conn(), h["hypothesis_id"], actor="web app")
                st.rerun()
            if h["status"] in ("passed_holdout", "failed_holdout"):
                c1, c2 = st.columns([1, 2])
                who = c1.text_input("Your name", key=f"who_{h['hypothesis_id']}")
                choice = c1.radio("Decision", ["promote", "reject"], key=f"d_{h['hypothesis_id']}", horizontal=True)
                why = c2.text_area("Rationale", key=f"why_{h['hypothesis_id']}", height=90)
                if c2.button("Record decision", key=f"go_{h['hypothesis_id']}"):
                    try:
                        protocol.decide_promotion(conn(), h["hypothesis_id"], who, choice, why)
                        st.rerun()
                    except (ValueError, PermissionError) as exc:
                        st.error(f"Refused: {exc}")

# ---------------------------------------------------------------------------- Notes

elif page == "Notes":
    notes = protocol.list_notes(conn())
    title("Research notes", f"<b>{len(notes)}</b> saved. Every figure must be found in the run or hypothesis "
                            "cited on its line; the check is stored with the note.", SYNTH)
    for n in notes:
        c = n["check_result"]
        with st.expander(f"{n['note_id']} · {n['title']} · check {'passed' if c['passed'] else 'FAILED'}",
                         expanded=n is notes[0]):
            if not c["passed"]:
                st.warning(f"Unsupported figures: {c['unsupported_figures']} · uncited figures: "
                           f"{c['uncited_figures']} · missing sources: {c['missing_sources']}")
            st.markdown(md_safe(n["body"]))
            st.caption(f"By {n['created_by']} at {n['at']}. Sources: {', '.join(c['cited_ids'])}")

# ---------------------------------------------------------------------------- Data catalog

elif page == "Data catalog":
    research = [d for d in govdata.list_datasets() if d["domain"] == "Research"]
    title("Governed data", f"The analyst reads <b>{len(research)}</b> research datasets through the same governed "
                           "catalog as the break explainer: owners, sources, definitions, read-only SQL.", SYNTH)
    st.dataframe(pd.DataFrame(research), hide_index=True, width="stretch")
    pick = st.selectbox("Column definitions", [d["dataset"] for d in research])
    st.dataframe(pd.DataFrame([{"column": k, "definition": v}
                               for k, v in govdata.describe_dataset(pick)["columns"].items()]),
                 hide_index=True, width="stretch")
    section("Metrics")
    st.dataframe(pd.DataFrame([{"metric": k, "name": v["name"], "definition": v["definition"]}
                               for k, v in govdata.METRICS.items() if v["owner"] == "Quant Research"]),
                 hide_index=True, width="stretch")

# ---------------------------------------------------------------------------- Audit trail

elif page == "Audit trail":
    rows = protocol.audit_trail(conn())
    title("Audit trail", f"<b>{len(rows)}</b> recorded steps: every backtest, registration, holdout test, note and "
                         "decision, with who made it.", SYNTH)
    if rows:
        st.dataframe(pd.DataFrame(rows)[["at", "actor_type", "actor", "action", "ref", "detail"]],
                     hide_index=True, width="stretch")
    if st.button("Reset lab"):
        protocol.reset(conn())
        st.session_state.pop("last_run", None)
        st.rerun()
