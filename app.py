"""Fund Operations Break Explainer — web app.

    python -m streamlit run app.py

Pages: Morning summary, Investigate (one break), Ask the analyst (Claude chat with the same tools as the MCP
server), Review (the human decision step), NAV sign-off, Data catalog (the governed layer) and Audit trail.
All data is synthetic."""
from __future__ import annotations

import html

import altair as alt
import pandas as pd
import streamlit as st

import govdata
from breaks import cases, config
from breaks.agent import DEFAULT_MODEL, BreakTools, make_client, stream_turn
from breaks.explain import explain
from breaks.recon import find_breaks, fund, get_break, nav_bridge

MAX_QUESTIONS = 30
PAGES = ["Morning summary", "Investigate", "Ask the analyst", "Review", "NAV sign-off", "Data catalog", "Audit trail"]
SUGGESTIONS = [
    "Investigate today's breaks and propose a resolution for each one.",
    "Which breaks share a root cause? Show the evidence.",
    "POS-EQ005 has a USD 31.6m break value. How much of that is a real NAV error?",
    "Is POS-EQ006 really unexplained? Check every record you can.",
    "Draft the NAV commentary for the 9am sign-off meeting.",
]

st.set_page_config(page_title="Break Explainer", page_icon="📒", layout="wide", initial_sidebar_state="collapsed")

FG, MUTED, LINE, PANEL = "#141413", "#6F6D66", "#E6E3DA", "#FFFFFF"
OURS_HIGHER, OURS_LOWER = "#257de0", "#ec4647"  # diverging pair, validated for colour-vision deficiency
STATUS_LABEL = {"open": "Open", "pending_review": "Pending review", "pending_second_approval": "Needs second approver",
                "accepted": "Accepted", "rejected": "Rejected", "escalated": "Escalated",
                "cleared_by_policy": "Cleared by policy", "superseded": "Superseded"}
STATUS_STYLE = {"Accepted": ("#E4EFE1", "#2F5D2B"), "Cleared by policy": ("#E4EFE1", "#2F5D2B"),
                "Pending review": ("#F6ECD5", "#7A5A12"), "Needs second approver": ("#F6ECD5", "#7A5A12"),
                "Open": ("#F0EEE6", "#4A4842"), "Escalated": ("#F6DDD3", "#8A3418"), "Rejected": ("#F6DDD3", "#8A3418")}

st.markdown(f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=Source+Serif+4:opsz,wght@8..60,400&display=swap');
html, body, .stMarkdown, .stDataFrame, button, input, textarea {{ font-family: Inter, system-ui, -apple-system, "Segoe UI", sans-serif; }}
.block-container {{ padding-top: 3.6rem; padding-bottom: 3rem; max-width: 1180px; }}
header[data-testid="stHeader"] {{ background: transparent; }}
[data-testid="stSidebar"], [data-testid="collapsedControl"], [data-testid="stSidebarCollapsedControl"] {{ display: none; }}
.k-title {{ font-family: "Source Serif 4", Georgia, serif; font-weight: 400; font-size: 2.1rem; line-height: 1.15;
           color: {FG}; margin: .6rem 0 .35rem; text-wrap: balance; }}
.k-take {{ font-size: 1.02rem; line-height: 1.6; color: {FG}; max-width: 75ch; margin: 0; }}
.k-take b {{ font-weight: 600; font-variant-numeric: tabular-nums; }}
.k-meta {{ color: {MUTED}; font-size: .8rem; line-height: 1.5; margin: .45rem 0 0; max-width: 95ch; }}
.k-tiles {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; margin: 1.3rem 0 .6rem; }}
.k-tile {{ background: {PANEL}; border: 1px solid {LINE}; border-radius: 10px; padding: 14px 16px;
          display: flex; flex-direction: column; gap: 4px; min-width: 0; }}
.k-tile .lab, .k-tile .sub {{ color: {MUTED}; font-size: .78rem; line-height: 1.4; }}
.k-tile .num {{ font-family: "Source Serif 4", Georgia, serif; font-size: 1.8rem; line-height: 1.1;
               font-variant-numeric: tabular-nums; color: {FG}; }}
.k-h2 {{ font-size: 1.05rem; font-weight: 600; color: {FG}; margin: 1.4rem 0 .15rem; }}
.k-note {{ color: {MUTED}; font-size: .8rem; line-height: 1.5; margin: 0 0 .5rem; max-width: 80ch; }}
.k-pill {{ display: inline-block; padding: 1px 9px; border-radius: 999px; font-size: .78rem; font-weight: 600; }}
.k-card {{ background: {PANEL}; border: 1px solid {LINE}; border-radius: 10px; padding: 12px 14px; margin: 0 0 8px; }}
.k-card .h {{ font-weight: 600; font-size: .92rem; }}
.k-card ul {{ margin: .3rem 0 0 1rem; padding: 0; font-size: .85rem; color: {FG}; }}
.k-card .m {{ color: {MUTED}; font-size: .8rem; }}
.k-legend {{ font-size: .8rem; color: {MUTED}; margin: 0 0 .3rem; }}
.k-legend i {{ display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin: 0 5px 0 12px; vertical-align: -1px; }}
div[data-testid="stExpander"] details {{ border: 1px solid {LINE}; border-radius: 10px; background: {PANEL}; }}
</style>""", unsafe_allow_html=True)


def esc(x) -> str:
    return html.escape(str(x))


def md_safe(text: str) -> str:
    """Streamlit treats text between two $ signs as LaTeX; escape them."""
    return text.replace("\\$", "$").replace("$", "\\$")


def title(text: str, take: str | None = None, meta: str | None = None):
    st.markdown(f'<div class="k-title">{esc(text)}</div>'
                + (f'<p class="k-take">{take}</p>' if take else "")
                + (f'<p class="k-meta">{meta}</p>' if meta else ""), unsafe_allow_html=True)


def tiles(items: list[tuple]):
    cells = "".join(f'<div class="k-tile"><span class="lab">{esc(a)}</span><span class="num">{b}</span>'
                    f'<span class="sub">{esc(c)}</span></div>' for a, b, c in items)
    st.markdown(f'<div class="k-tiles">{cells}</div>', unsafe_allow_html=True)


def section(heading: str, note: str | None = None):
    st.markdown(f'<div class="k-h2">{esc(heading)}</div>'
                + (f'<p class="k-note">{esc(note)}</p>' if note else ""), unsafe_allow_html=True)


def pill(status: str) -> str:
    label = STATUS_LABEL.get(status, status)
    bg, fg = STATUS_STYLE.get(label, ("#EEE", FG))
    return f'<span class="k-pill" style="background:{bg};color:{fg}">{esc(label)}</span>'


def usd(x: float, short: bool = False) -> str:
    if short and abs(x) >= 1e9:
        return f"{'-' if x < 0 else ''}USD {abs(x) / 1e9:,.3f}bn"
    if short and abs(x) >= 1e6:
        return f"{'-' if x < 0 else ''}USD {abs(x) / 1e6:,.1f}m"
    if short and abs(x) >= 1e3:
        return f"{'-' if x < 0 else ''}USD {abs(x) / 1e3:,.0f}k"
    return f"{'-' if x < 0 else ''}USD {abs(x):,.0f}"


F = fund()
SYNTH = (f"{F['fund']}, its prime broker {F['prime_broker']} and every security, price and trade are synthetic, "
         f"invented for this demo. Valuation date {F['as_of']}.")


def conn():
    if "conn" not in st.session_state:
        st.session_state.conn = cases.connect()
    return st.session_state.conn


@st.cache_data(show_spinner=False)
def explanations() -> dict[str, dict]:
    return {b["break_id"]: explain(b["break_id"]) for b in find_breaks()}


def break_table() -> pd.DataFrame:
    ex = explanations()
    rows = []
    for b in find_breaks():
        r = cases.latest(conn(), b["break_id"])
        x = ex[b["break_id"]]
        rows.append({"Break": b["break_id"], "Line": b["ticker"] or f"{b['currency']} cash",
                     "Differs on": ", ".join(b["fields"]), "Break value (USD)": b["break_value_usd"],
                     "bps of NAV": b["break_value_bps"], "Material": "Yes" if b["material"] else "",
                     "Rules engine cause": x["cause"], "Reviewer needed": "Yes" if x["needs_review"] else "",
                     "Status": STATUS_LABEL[r["status"]] if r else "Open"})
    return pd.DataFrame(rows)


def break_chart(df: pd.DataFrame):
    d = df.copy()
    d["side"] = d["Break value (USD)"].map(lambda v: "Our books higher" if v >= 0 else "Our books lower")
    d["label"] = d["Break value (USD)"].map(lambda v: usd(v, short=True))
    d["row"] = d["Break"] + "  " + d["Rules engine cause"].str.replace("_", " ").str.lower()
    lim = float(d["Break value (USD)"].abs().max()) * 1.35
    st.markdown(f'<div class="k-legend">Break value, our books minus the prime broker. Linear scale, so small breaks '
                f'are thin: hover or use the table below.<i style="background:{OURS_HIGHER}"></i>Our books higher'
                f'<i style="background:{OURS_LOWER}"></i>Our books lower</div>', unsafe_allow_html=True)
    base = alt.Chart(d).encode(
        y=alt.Y("row:N", sort=None, title=None, axis=alt.Axis(domain=False, ticks=False, labelLimit=420)),
        x=alt.X("Break value (USD):Q", axis=None, scale=alt.Scale(domain=[-lim * 0.12, lim])),
        tooltip=[alt.Tooltip("Break:N"), alt.Tooltip("Line:N"), alt.Tooltip("Differs on:N"),
                 alt.Tooltip("Break value (USD):Q", format=",.0f"), alt.Tooltip("bps of NAV:Q", format=".2f"),
                 alt.Tooltip("Rules engine cause:N"), alt.Tooltip("Status:N")])
    bars = base.mark_bar(cornerRadiusEnd=4, height=14).encode(
        color=alt.Color("side:N", scale=alt.Scale(domain=["Our books higher", "Our books lower"],
                                                  range=[OURS_HIGHER, OURS_LOWER]), legend=None))
    pos = base.transform_filter("datum['Break value (USD)'] >= 0").mark_text(
        align="left", dx=6, fontSize=12, color=FG).encode(text="label:N")
    neg = base.transform_filter("datum['Break value (USD)'] < 0").mark_text(
        align="right", dx=-6, fontSize=12, color=FG).encode(text="label:N")
    st.altair_chart((bars + pos + neg).properties(height=max(120, 26 * len(d))).configure(font="Inter")
                    .configure_axis(labelColor=FG, labelFontSize=12, grid=False).configure_view(strokeWidth=0),
                    width="stretch")


# ---------------------------------------------------------------------------- page switch

st.session_state.setdefault("page", PAGES[0])
if hasattr(st, "segmented_control"):
    st.segmented_control("Page", PAGES, key="page", label_visibility="collapsed")
else:
    st.radio("Page", PAGES, key="page", horizontal=True, label_visibility="collapsed")
page = st.session_state.page or st.session_state.get("last_page", PAGES[0])
st.session_state.last_page = page

# ---------------------------------------------------------------------------- Morning summary

if page == "Morning summary":
    nb, df = nav_bridge(), break_table()
    review = int((df["Reviewer needed"] == "Yes").sum())
    gate = cases.signoff_status(conn())
    title("Morning reconciliation",
          f"Our books and {esc(F['prime_broker'])}'s statement differ on <b>{len(df)}</b> lines. The rules engine "
          f"explains <b>{int((df['Rules engine cause'] != 'UNEXPLAINED').sum())}</b> of them; <b>{review}</b> need a "
          f"person before NAV can be signed off.", SYNTH)
    tiles([("NAV (our books)", usd(nb["nav_internal"], True), f"USD {nb['nav_per_unit']:,.4f} per unit"),
           ("Prime broker statement", usd(nb["nav_pb"], True), f"difference {nb['difference_bps']:,.1f} bp"),
           ("Breaks", f"{len(df)}", f"{int((df['Material'] == 'Yes').sum())} material (≥ {F['materiality_bps']} bp)"),
           ("Need a reviewer", f"{review}", "by policy, see Review"),
           ("NAV sign-off", "Signed" if gate["signed_off"] else "Blocked" if gate["blockers"] else "Ready",
            f"{len(gate['blockers'])} break(s) still open")])
    section("Where the difference comes from",
            "Break value sizes a break; it is not the NAV error. A buy booked with the wrong quantity also books an "
            "offsetting settlement payable, so its NAV effect is far smaller than its break value.")
    break_chart(df)
    section("All breaks")
    st.dataframe(df, hide_index=True, width="stretch",
                 column_config={"Break value (USD)": st.column_config.NumberColumn(format="accounting"),
                                "bps of NAV": st.column_config.NumberColumn(format="%.2f")})
    rec = [s for s in nb["steps"] if s["item"].startswith("REC")]
    if rec:
        st.caption(f"Also in the bridge: {', '.join(s['label'] for s in rec)}, {usd(rec[0]['impact_usd'])}. "
                   f"Residual inside tolerance: {usd(nb['within_tolerance'])}.")

# ---------------------------------------------------------------------------- Investigate

elif page == "Investigate":
    ids = [b["break_id"] for b in find_breaks()]
    pick = st.selectbox("Break", ids, index=ids.index(st.session_state.get("pick", ids[0])),
                        format_func=lambda i: f"{i} · {explanations()[i]['cause'].replace('_', ' ').lower()}")
    st.session_state.pick = pick
    b, x = get_break(pick), explanations()[pick]
    title(f"{pick}: {x['cause_description']}",
          f"Break value <b>{usd(b['break_value_usd'])}</b> ({b['break_value_bps']:.2f} bp of NAV), differing on "
          f"{esc(', '.join(b['fields']))}. Side in error: <b>{esc(x['side_in_error'])}</b>. Owner: {esc(x['owner'])}.",
          SYNTH)
    section("Both sides")
    sides = pd.DataFrame({"Our books": b["internal"], "Prime broker": b["pb"]})
    sides["Difference"] = [(a - c) if isinstance(a, (int, float)) and isinstance(c, (int, float)) else None
                           for a, c in zip(sides["Our books"], sides["Prime broker"])]
    st.dataframe(sides, width="stretch",
                 column_config={c: st.column_config.NumberColumn(format="localized") for c in sides.columns})
    section("Rules engine", "Every line of evidence names the record it comes from.")
    st.markdown(f'<div class="k-card"><div class="h">{esc(x["cause"])}</div><ul>'
                + "".join(f"<li>{esc(e)}</li>" for e in x["evidence"])
                + f'</ul><p class="m" style="margin:.5rem 0 0">Suggested action: {esc(x["suggested_action"])}. '
                + ("Policy: needs a reviewer (" + esc("; ".join(x["review_reasons"])) + ")."
                   if x["needs_review"] else "Policy: clears without a reviewer.") + "</p></div>",
                unsafe_allow_html=True)
    r = cases.latest(conn(), pick)
    if r:
        st.markdown(f"Latest resolution **{r['resolution_id']}** {pill(r['status'])} by {esc(r['created_by'])}: "
                    f"{esc(r['commentary'])}", unsafe_allow_html=True)

    def _go_analyst(break_id: str):
        st.session_state.pending_question = (f"Investigate {break_id}. Check the rules engine's evidence against the "
                                             "records and propose a resolution.")
        st.session_state.page = "Ask the analyst"

    st.button("Ask the analyst to investigate this break", on_click=_go_analyst, args=(pick,))

# ---------------------------------------------------------------------------- Ask the analyst

elif page == "Ask the analyst":
    title("Ask the analyst", "Claude investigates breaks with the same tools as the MCP server, reading data only "
                             "through the governed catalog. It can propose resolutions but cannot accept them or "
                             "sign off NAV.",
          "Open <i>Show working</i> under an answer to see every tool call. " + SYNTH)
    try:
        client = make_client()
    except Exception as exc:  # no SDK or no credentials
        st.warning("Chat needs Anthropic credentials. Run `ant auth login`, or put `ANTHROPIC_API_KEY=sk-ant-...` in a "
                   f"`.env` file in this folder, then refresh this page. ({type(exc).__name__})")
        st.stop()

    st.session_state.setdefault("api_messages", [])
    st.session_state.setdefault("transcript", [])

    def render_tool(call: dict):
        r = call["result"]
        args = ", ".join(f"{k}={v!r}" for k, v in call["input"].items() if k != "commentary")
        st.markdown(f"`{call['name']}({args})`")
        if isinstance(r, dict) and "error" in r:
            st.caption(f"Returned an error: {r['error']}")
            return
        st.json(r, expanded=False)

    for msg in st.session_state.transcript:
        with st.chat_message(msg["role"]):
            st.markdown(md_safe(msg["text"]))
            if msg.get("tools"):
                with st.expander(f"Show working ({len(msg['tools'])} tool call{'s' if len(msg['tools']) != 1 else ''})"):
                    for call in msg["tools"]:
                        render_tool(call)

    asked = sum(1 for m in st.session_state.transcript if m["role"] == "user")
    question = st.session_state.pop("pending_question", None)
    if not st.session_state.transcript and not question:
        section("Try one of these")
        for i, s in enumerate(SUGGESTIONS):
            if st.button(s, key=f"sug{i}"):
                question = s
    typed = st.chat_input("Ask about today's breaks…", disabled=asked >= MAX_QUESTIONS)
    question = typed or question
    if asked >= MAX_QUESTIONS:
        st.caption(f"This session has reached its {MAX_QUESTIONS}-question limit. Reload the page to start again.")

    if question:
        st.session_state.transcript.append({"role": "user", "text": question})
        with st.chat_message("user"):
            st.markdown(md_safe(question))
        st.session_state.api_messages.append({"role": "user", "content": question})
        with st.chat_message("assistant"):
            box, text, calls = st.empty(), "", []
            status = st.status("Working…", expanded=False)
            try:
                for ev in stream_turn(client, BreakTools(conn()), st.session_state.api_messages, DEFAULT_MODEL):
                    if ev["type"] == "text":
                        text += ev["text"]
                        box.markdown(md_safe(text))
                    elif ev["type"] == "tool":
                        calls.append(ev)
                        status.update(label=f"Working… {ev['name']} ({len(calls)} tool calls)")
                    elif ev["type"] == "stopped":
                        text += ("\n\n" if text else "") + ev["text"]
                        box.markdown(md_safe(text))
            except Exception as exc:  # API errors: show, don't crash the page
                text += f"\n\nThe request failed: {type(exc).__name__}: {exc}"
                box.markdown(md_safe(text))
            status.update(label=f"Done: {len(calls)} tool call{'s' if len(calls) != 1 else ''}", state="complete")
        st.session_state.transcript.append({"role": "assistant", "text": text, "tools": calls})
        st.rerun()

# ---------------------------------------------------------------------------- Review

elif page == "Review":
    pending = [r for r in cases.list_resolutions(conn()) if r["status"] in cases.OPEN]
    title("Review", f"<b>{len(pending)}</b> proposed resolution{'s' if len(pending) != 1 else ''} waiting for a person. "
                    "The agent proposes; a named reviewer decides, with a written rationale.",
          f"Adjustments of USD {config.FOUR_EYES_USD:,.0f} or more need two different approvers. An UNEXPLAINED break "
          "cannot be accepted, only rejected for more work or escalated. " + SYNTH)
    if st.button("Propose resolutions from the rules engine", help="Without Claude: one proposal per open break, "
                 "using the rules engine's cause and action. Useful to try the workflow without credentials."):
        for b in find_breaks():
            if cases.latest(conn(), b["break_id"]) is None:
                x = explanations()[b["break_id"]]
                adj = None
                if x["cause"] in config.CORRECTION_CAUSES and x["cause"] != "UNEXPLAINED":
                    adj = b["break_value_usd"]
                cases.propose_resolution(conn(), b["break_id"], x["cause"], " ".join(x["evidence"]),
                                         f"{x['suggested_action']} (owner: {x['owner']})", adj, actor="rules-engine")
        st.rerun()
    for r in pending:
        b = get_break(r["break_id"])
        with st.expander(f"{r['resolution_id']} · {r['cause']} · {usd(b['break_value_usd'])} · "
                         f"{STATUS_LABEL[r['status']]}", expanded=len(pending) <= 3):
            agree = ("agrees with" if r["agrees_with_rules"] else f"differs from ({r['rules_cause']})")
            st.markdown(f"**Proposed by** {esc(r['created_by'])}; {agree} the rules engine.  \n"
                        f"**Commentary:** {md_safe(r['commentary'])}  \n**Action:** {md_safe(r['proposed_action'])}  \n"
                        f"**Why a reviewer:** {'; '.join(r['review_reasons'])}"
                        + (f"  \n**Adjustment to our books:** {usd(r['adjustment_usd'])}" if r["adjustment_usd"] else ""))
            for d in cases.get_resolution(conn(), r["resolution_id"])["decisions"]:
                st.caption(f"{d['decision']} by {d['reviewer']}: {d['rationale']}")
            c1, c2 = st.columns([1, 2])
            who = c1.text_input("Your name", key=f"who_{r['resolution_id']}")
            choice = c1.radio("Decision", ["accept", "reject", "escalate"], key=f"dec_{r['resolution_id']}",
                              horizontal=True)
            why = c2.text_area("Rationale", key=f"why_{r['resolution_id']}", height=110)
            if c2.button("Record decision", key=f"go_{r['resolution_id']}"):
                try:
                    out = cases.record_decision(conn(), r["resolution_id"], who, choice, why)
                    st.success(f"{out['resolution_id']} is now {STATUS_LABEL[out['status']]}.")
                    st.rerun()
                except (ValueError, PermissionError, LookupError) as exc:
                    st.error(f"Refused: {exc}")
    done = [r for r in cases.list_resolutions(conn()) if r["status"] not in cases.OPEN + ("superseded",)]
    if done:
        section("Decided or cleared")
        st.dataframe(pd.DataFrame([{"Resolution": r["resolution_id"], "Cause": r["cause"],
                                    "Status": STATUS_LABEL[r["status"]], "By": r["created_by"]} for r in done]),
                     hide_index=True, width="stretch")

# ---------------------------------------------------------------------------- NAV sign-off

elif page == "NAV sign-off":
    gate, nb = cases.signoff_status(conn()), nav_bridge()
    if gate["signed_off"]:
        title("NAV signed off", f"NAV for {esc(gate['as_of'])} of <b>{usd(gate['signed_off']['nav'])}</b> was signed "
                                f"off by <b>{esc(gate['signed_off']['signed_by'])}</b> at {esc(gate['signed_off']['at'])}.",
              SYNTH)
    else:
        title("NAV sign-off",
              ("Every break has an accepted or policy-cleared resolution. NAV can be signed off."
               if gate["ready"] else f"<b>{len(gate['blockers'])}</b> of {gate['breaks']} breaks still block sign-off."),
              "Only a named person can sign off, and only when every break is resolved. " + SYNTH)
        if gate["blockers"]:
            st.dataframe(pd.DataFrame(gate["blockers"]), hide_index=True, width="stretch")
        who = st.text_input("Your name")
        note = st.text_input("Note (optional)")
        if st.button("Sign off NAV", disabled=not gate["ready"]):
            try:
                cases.sign_off_nav(conn(), who, note)
                st.rerun()
            except (ValueError, PermissionError) as exc:
                st.error(f"Refused: {exc}")
    tiles([("NAV (our books)", usd(nb["nav_internal"], True), f"as of {nb['as_of']}"),
           ("NAV per unit", f"{nb['nav_per_unit']:,.4f}", f"{float(F['units_outstanding']):,.0f} units")])

# ---------------------------------------------------------------------------- Data catalog

elif page == "Data catalog":
    q = govdata.quality_checks()
    title("Governed data", f"The agent reads <b>{len(govdata.DATASETS)}</b> datasets, each with an owner, source "
                           f"system and column definitions, and <b>{len(govdata.METRICS)}</b> governed metrics. "
                           f"<b>{sum(c['passed'] for c in q)}</b> of {len(q)} quality checks pass.",
          "Every tool result names the datasets it came from, so answers can cite their sources. " + SYNTH)
    section("Datasets")
    st.dataframe(pd.DataFrame(govdata.list_datasets()), hide_index=True, width="stretch")
    pick = st.selectbox("Column definitions", list(govdata.DATASETS))
    d = govdata.describe_dataset(pick)
    st.dataframe(pd.DataFrame([{"column": k, "definition": v} for k, v in d["columns"].items()]),
                 hide_index=True, width="stretch")
    section("Metrics")
    st.dataframe(pd.DataFrame([{"metric": k, "name": v["name"], "definition": v["definition"], "owner": v["owner"]}
                               for k, v in govdata.METRICS.items()]), hide_index=True, width="stretch")
    section("Read-only SQL", "The same query tool the agent uses: SELECT only, at most 200 rows.")
    sql = st.text_area("SQL", "SELECT security_id, quantity, price, mv_base FROM positions_pb ORDER BY mv_base DESC",
                       height=80)
    if st.button("Run"):
        try:
            res = govdata.query(sql)
            st.dataframe(pd.DataFrame(res["rows"]), hide_index=True, width="stretch")
            st.caption(f"Lineage: {', '.join(res['lineage'])}" + (" · truncated" if res["truncated"] else ""))
        except ValueError as exc:
            st.error(str(exc))
    section("Quality checks")
    st.dataframe(pd.DataFrame(q), hide_index=True, width="stretch")

# ---------------------------------------------------------------------------- Audit trail

elif page == "Audit trail":
    rows = cases.audit_trail(conn())
    title("Audit trail", f"<b>{len(rows)}</b> recorded steps: every proposal, decision and sign-off, with who made "
                         "it and whether that was the agent or a person.", SYNTH)
    if rows:
        st.dataframe(pd.DataFrame(rows)[["at", "actor_type", "actor", "action", "ref", "detail"]],
                     hide_index=True, width="stretch")
    c1, c2 = st.columns([1, 4])
    if c1.button("Reset demo"):
        cases.reset(conn())
        st.rerun()
