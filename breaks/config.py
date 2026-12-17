"""Settings and policy for the break explainer. Policy is written here, in one place, so a reviewer can read
exactly when a break needs a person and when it may clear on its own."""
from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = Path(os.environ.get("BREAKS_DB", PROJECT_ROOT / "data" / "breaks.sqlite"))

# Tolerances: differences inside these are not breaks
QTY_TOLERANCE = 0
PRICE_TOLERANCE = {"Equity": 0.0001, "Bond": 0.0005}  # relative
FX_TOLERANCE = 0.0001  # relative
MV_TOLERANCE_USD = 1_000.0
ACCRUED_TOLERANCE_USD = 50.0
CASH_TOLERANCE_LOCAL = 1.0
CASH_TOLERANCE_USD = 1_000.0

# Causes where our own books need a correction, or where nothing explains the break: always reviewed
CORRECTION_CAUSES = {"MISSING_INTERNAL_TRADE", "BOOKING_ERROR_QUANTITY", "DIVIDEND_NOT_BOOKED", "FEE_NOT_BOOKED",
                     "UNEXPLAINED"}
# Causes on the prime broker's side that clear without action on our books, whatever their size
SELF_CLEARING_CAUSES = {"TIMING_LATE_BOOKING", "CORPORATE_ACTION_NOT_APPLIED", "FX_RATE_DIFFERENCE"}
# Everything else (pricing and accrual differences) is reviewed only when material

# Adjustments to our books at or above this size need two different approvers
FOUR_EYES_USD = 250_000.0

AGENT_ID = "agent:break-explainer"
