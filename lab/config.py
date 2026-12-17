"""Settings and the research protocol. Kept in one place so a reviewer can read the rules the agent works under."""
from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = Path(os.environ.get("LAB_DB", PROJECT_ROOT / "data" / "lab.sqlite"))

IN_SAMPLE = ("2016-01-31", "2022-12-31")   # formation months for research
HOLDOUT = ("2023-01-31", "2025-11-30")     # formation months kept back; returns run to 2025-12

DEFAULT_COST_BPS = 10.0    # one-way trading cost, per unit of turnover
DEFAULT_QUANTILES = 5
MAX_FEATURES_PER_SIGNAL = 4

# A hypothesis passes the holdout when its holdout t-stat has the registered sign and clears this level
HOLDOUT_T = 1.65
# Promotion needs a named person and a passed holdout; the in-sample hurdle is shown to the reviewer

AGENT_ID = "agent:signal-lab"
