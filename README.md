# Governed Investment Agents

Claude agents for investment operations and research, built on one **governed data layer**. Agents read data only through a catalog that gives every dataset an owner, a source system and column definitions. They query it read-only, and every answer can say which datasets its numbers came from.

| Demo | Status | What it shows |
|---|---|---|
| **1. Fund operations break explainer** (`breaks/`) | Ready | Reconciles a fund's books against its prime broker's statement, explains each break with evidence, routes the ones that need a person, and gates NAV sign-off |
| **2. Research assistant** | Next | Turns filings and earnings text into candidate signals with checked citations, on the same data layer |

> **All data is synthetic.** The fund (Northbeam Multi-Strategy Fund LP), its prime broker (Harbor Prime) and every security, price, trade and rate were invented for this demo. They refer to no real company or account.

## Demo 1: Fund operations break explainer

Every morning a fund's operations team compares its own books with the prime broker's statement. Each difference ("break") has to be explained before NAV can be signed off. Most breaks have routine causes: a trade booked after the broker's cut-off, a stock split applied on one side only, a different FX snapshot. A few are real errors. The job is to find those few quickly and prove the rest are harmless.

This demo does that job in three layers:

1. **A deterministic rules engine** (`breaks/explain.py`) tests each known cause against the records and returns the cause, which side is wrong, the evidence with record ids, the next action and its owner. It never guesses. If no rule fits exactly, the break stays `UNEXPLAINED`.
2. **A Claude agent** (`breaks/agent.py`) checks the engine's evidence against the underlying records, looks for one root cause behind several breaks, proposes resolutions, and drafts the NAV commentary. It reads data only through the governed layer.
3. **A human review workflow** (`breaks/cases.py`): the agent proposes, and named people decide. Controls are enforced in code, not in prompts.

| Front end | Use |
|---|---|
| **Streamlit web app** (`app.py`) | Morning summary, Investigate, *Ask the analyst* chat, Review (the human decision step), NAV sign-off, Data catalog and Audit trail |
| **Claude agent** (`python -m breaks.agent`) | A command-line analyst that investigates breaks and proposes resolutions |
| **MCP server** (`python -m breaks.server`) | The same tools in Claude Desktop or Claude Code. Its proposals appear in the web app's Review page |
| **CLI** (`python -m breaks.cli`) | The human steps (decide, sign off) and quick checks |

### Today's breaks

The synthetic data plants 14 breaks, one for each cause the engine knows, plus a few traps.

| Break | Cause | Why it is interesting |
|---|---|---|
| POS-EQ005 | Booking error: 100,000 booked against 10,000 executed on the same order | Largest break value (USD 31.6m), but the NAV error is far smaller because the trade also books a settlement payable |
| POS-EQ001 | Buy booked at 18:42, after the prime broker's 17:00 cut-off | Large but harmless; it clears on tomorrow's statement |
| POS-EQ003 | Prime broker carried yesterday's close | Material pricing difference, so policy sends it to a reviewer |
| POS-EQ004 | Sell on the prime broker's file that we never booked | Needs the desk to confirm, then a booking |
| CASH-EUR | Dividend paid today, still a receivable in our books | Cash break with **no NAV effect**, because receivable REC-311 already holds it |
| POS-EQ026, 028, 030, CASH-JPY | Prime broker used USDJPY 151.20, not the WM/R 4pm 150.35 | Four breaks, one root cause |
| POS-EQ006 | 1,375 shares with no trade, corporate action or transfer | Truly unexplained; it cannot be accepted, only escalated |
| CASH-USD | November stock borrow fee, not booked or accrued | Our NAV is overstated by the fee |
| POS-BD002 | Evaluated bond prices differ by 0.10 | Immaterial source difference |
| POS-BD003 | Prime broker accrued on ACT/360; the bond is 30/360 | Engine recomputes both day counts to prove it |
| POS-EQ002 | 3-for-1 split applied by us, not yet by the prime broker | Quantity and price both differ, but market value agrees |

### Controls

| Control | Where it is enforced |
|---|---|
| The agent has no tool to accept, reject or escalate a resolution, or to sign off NAV | `breaks/tools.py`, `breaks/agent.py`, `breaks/server.py` |
| Decisions refuse the agent's identity and need a named person and a written rationale | `breaks/cases.py` |
| Breaks where our books need a correction, or that nothing explains, always go to a reviewer | `breaks/config.py` (policy), `breaks/explain.py` |
| A proposal that disagrees with the rules engine always goes to a reviewer | `breaks/cases.py` |
| An `UNEXPLAINED` break cannot be accepted, only rejected for more work or escalated | `breaks/cases.py` |
| Adjustments of USD 250,000 or more need **two different approvers** | `breaks/cases.py` |
| NAV cannot be signed off while any break lacks an accepted or policy-cleared resolution | `breaks/cases.py` |
| SQL is read-only: SELECT only, one statement, enforced by an SQLite authorizer, at most 200 rows | `govdata/store.py` |
| Tool inputs are validated against their schemas before any tool runs | `breaks/agent.py` |
| Every proposal, decision and sign-off is written to the audit trail, marked agent or person | `breaks/cases.py` |

### The governed data layer

`govdata/` is shared by both demos. It holds:

- **A catalog** of 13 datasets, each with its domain, owner, source system, grain, keys and a definition for every column.
- **Governed metrics** (NAV, NAV per unit, break, break value, materiality), each with a definition, a formula and its source datasets. The agent is told to use these definitions instead of its own.
- **Read-only SQL** over every dataset, with lineage on every result.
- **Quality checks:** unique keys, keys present, and freshness against the valuation date.

### Evaluation

`data/eval/expected_breaks.csv` is the answer key: the planted cause, the side in error, and whether each break needs a reviewer. The agent never sees it.

```bash
python -m breaks.evaluate            # rules engine: 14/14 cause, side and routing
python -m breaks.evaluate --agent    # the agent's latest proposals (run the agent first)
```

The rules engine scores 14 of 14 on the data it was written for, so that score proves only that the engine and the data agree. The agent's score is the meaningful one: it has to reach the same answers from the records, and it is scored the same way.

## Quick start (Windows)

```powershell
.\setup.ps1        # venv, packages, empty workflow database
.\run_app.bat      # opens http://localhost:8501
.\run_agent.bat    # optional: chat with the analyst in the terminal
.\reset_demo.bat   # optional: clear all proposals, decisions and sign-offs
```

macOS or Linux:

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m breaks.cli init
python -m streamlit run app.py
```

**The chat needs Anthropic credentials.** Run `ant auth login`, or put `ANTHROPIC_API_KEY=sk-ant-...` in a `.env` file in this folder (the file is git-ignored). Everything else works without credentials, including the full review workflow (use *Propose resolutions from the rules engine* on the Review page). The agent uses `claude-opus-5-5` with adaptive thinking at `medium` effort, and prompt caching on the system prompt and tools. If a request is declined, server-side fallbacks retry it on another model. Set `BREAKS_AGENT_MODEL` or `BREAKS_AGENT_EFFORT` to change the model or effort.

To use the tools from Claude Desktop, copy `claude_desktop_config.example.json` into your Claude Desktop config and fix the paths.

## A five-minute demo

1. **Morning summary.** 14 breaks, 11 material, 6 needing a person, NAV sign-off blocked. The chart shows where the difference comes from.
2. **Investigate → POS-EQ002.** Quantity and price both differ, but the evidence shows a 3-for-1 split (CA-901) and market values that agree.
3. **Ask the analyst:** *"POS-EQ005 has a USD 31.6m break value. How much of that is a real NAV error?"* Claude uses the governed definition of break value and explains the settlement payable. Open *Show working* to see each tool call.
4. **Ask the analyst:** *"Investigate today's breaks and propose a resolution for each one."* The self-clearing breaks are cleared by policy, and the rest go to Review.
5. **Review.** Accept POS-EQ004's booking as one reviewer, and it moves to *Needs second approver*. Try again under the same name, and it is refused. Then try to accept POS-EQ006 (unexplained), and that is refused too.
6. **NAV sign-off.** Blocked until every break is resolved, then a named person signs off.
7. **Audit trail.** Every step is listed, with who did it and whether that was the agent or a person.

## Design notes

- **Rules engine first, model second.** Routine causes are cheap to prove with deterministic rules, and the proof is repeatable. The model adds what rules can't: it reads across breaks, catches a wrong rule, and writes commentary people can act on. When the two disagree, a person decides.
- **Break value is not NAV error.** The demo keeps the two apart on purpose (see the `break_value` metric). Conflating them is the most common way a reconciliation report misleads.
- **Policy lives in one file.** `breaks/config.py` holds the tolerances, the materiality threshold, the causes that always need a reviewer, and the four-eyes limit.
- **Limits.** One fund account, one prime broker and one day. There are no settlement payables or receivables beyond the one dividend, no transfers, and no multi-day ageing of breaks. Those are the next steps for a real pilot.

## Layout

```
govdata/          catalog, metrics, read-only SQL, quality checks (shared by both demos)
breaks/           recon.py (find breaks, NAV bridge) · explain.py (rules engine) · cases.py (workflow, controls)
                  tools.py · agent.py · server.py · cli.py · evaluate.py · config.py (policy)
app.py            Streamlit web app
data/fund/        synthetic fund data (regenerate with python scripts/make_data.py)
data/eval/        answer key for the evaluation
tests/            pytest suite, with a scripted stand-in for the Claude client
```

```bash
python -m pytest     # 33 tests, no credentials needed
```
