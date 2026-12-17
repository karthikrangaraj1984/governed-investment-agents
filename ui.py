"""Shared look for both web apps: styles and small layout helpers."""
from __future__ import annotations

import html

import streamlit as st

FG, MUTED, LINE, PANEL = "#141413", "#6F6D66", "#E6E3DA", "#FFFFFF"


_CSS = f"""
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
</style>"""


def apply_style():
    st.markdown(_CSS, unsafe_allow_html=True)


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




def chat_page(intro: str, meta: str, suggestions: list[str], make_client, make_tools, stream_turn, model: str,
              placeholder: str, max_questions: int = 30):
    """The *Ask the analyst* page: a streaming Claude chat that shows every tool call under *Show working*."""
    title("Ask the analyst", intro, meta)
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
        args = ", ".join(f"{k}={v!r}" for k, v in call["input"].items() if k not in ("commentary", "body"))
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
        for i, s in enumerate(suggestions):
            if st.button(s, key=f"sug{i}"):
                question = s
    typed = st.chat_input(placeholder, disabled=asked >= max_questions)
    question = typed or question
    if asked >= max_questions:
        st.caption(f"This session has reached its {max_questions}-question limit. Reload the page to start again.")
    if question:
        st.session_state.transcript.append({"role": "user", "text": question})
        with st.chat_message("user"):
            st.markdown(md_safe(question))
        st.session_state.api_messages.append({"role": "user", "content": question})
        with st.chat_message("assistant"):
            box, text, calls = st.empty(), "", []
            status = st.status("Working…", expanded=False)
            try:
                for ev in stream_turn(client, make_tools(), st.session_state.api_messages, model):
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


def nav(pages: list[str]) -> str:
    st.session_state.setdefault("page", pages[0])
    if hasattr(st, "segmented_control"):
        st.segmented_control("Page", pages, key="page", label_visibility="collapsed")
    else:
        st.radio("Page", pages, key="page", horizontal=True, label_visibility="collapsed")
    page = st.session_state.page or st.session_state.get("last_page", pages[0])
    st.session_state.last_page = page
    return page
