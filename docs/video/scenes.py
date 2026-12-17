"""The demo video, scene by scene: what is on screen and what the voice says.

record.py films each scene; build.py voices each narration with ElevenLabs, fits each clip to its voice, and joins
them into docs/demo.mp4 with subtitles. Edit the narration here and rebuild."""

SCENES = [
    {"id": "01_title", "card": ("Governed Investment Agents",
                                "Claude agents for fund operations and quant research, on one governed data layer"),
     "say": "These are two Claude agents for an investment firm: one for fund operations, one for quant research. "
            "Both read data through one governed layer, and both are built so the agent proposes and a person decides."},
    {"id": "02_breaks_summary", "app": "breaks", "page": "Morning summary", "scroll": [0, 420, 0],
     "say": "First, the break explainer. Every morning, operations compares the fund's books with the prime broker's "
            "statement. Today there are fourteen breaks. A rules engine explains thirteen, six need a person, and NAV "
            "sign-off is blocked until they are resolved. The largest break is thirty-one million dollars, but break "
            "value is not NAV error, and the app says so."},
    {"id": "03_breaks_investigate", "app": "breaks", "page": "Investigate", "select": "POS-EQ002", "scroll": [0, 300],
     "say": "Each explanation names its evidence. Here quantity and price both differ, but corporate action C A "
            "nine-oh-one is a three-for-one split, our books applied it, and market values agree. Nothing to fix on our side."},
    {"id": "04_breaks_catalog", "app": "breaks", "page": "Data catalog", "scroll": [0, 500, 900],
     "say": "The agent never reads raw files. It goes through a governed catalog: every dataset has an owner, a source "
            "system and column definitions, metrics like NAV and materiality have one definition, SQL is read-only, "
            "and every result carries its lineage."},
    {"id": "05_breaks_review", "app": "breaks", "page": "Review", "review": True,
     "say": "Proposals land in review. Controls live in code, not in prompts. The agent has no approval tool. "
            "Adjustments over a quarter of a million dollars need two different approvers, so a second approval under "
            "the same name is refused. And a break nobody can explain cannot be accepted, only escalated."},
    {"id": "06_breaks_signoff", "app": "breaks", "page": "Audit trail", "scroll": [0],
     "say": "Every proposal and decision lands in the audit trail, marked as agent or person, and NAV sign-off stays "
            "blocked until every break has an accepted resolution."},
    {"id": "07_lab_overview", "app": "lab", "page": "Overview", "scroll": [0, 420],
     "say": "The second demo is a signal lab. In quant research, the danger is believing a backtest that is wrong. "
            "Here, earnings-call tone looks like a t-stat of six if you use it from the quarter end. Used from the day "
            "the call happened, it is nothing. The lab only builds point-in-time data, and keeps stocks that later delisted."},
    {"id": "08_lab_backtest", "app": "lab", "page": "Backtest", "backtests": ["revision_breadth", "web_traffic_growth"],
     "say": "Every backtest counts as a trial, and the multiple-testing hurdle rises with each one. Analyst revisions "
            "clear it. Web traffic growth shows a t of one point nine, which looks tempting, but it is below the bar."},
    {"id": "09_lab_hypotheses", "app": "lab", "page": "Hypotheses", "hypotheses": True,
     "say": "Before an idea sees the holdout years, it is registered with its expected sign and an economic reason, "
            "and it is tested once. Revisions pass. Web traffic fails, and trying to promote it is refused. Only a "
            "named reviewer can promote a signal."},
    {"id": "10_lab_ask", "app": "lab", "page": "Ask the analyst", "scroll": [0],
     "say": "Claude works through the same tools, in the app, in a terminal, or in Claude Desktop through an M C P "
            "server. Its research notes are checked: every figure must match the run it cites."},
    {"id": "11_close", "card": ("Synthetic data, known truth",
                                "Both demos plant the right answers, so the agents can be scored against them"),
     "say": "All of the data is synthetic and built from a known model, so each agent can be scored against the "
            "truth. The code, tests and evaluations are on GitHub."},
]
