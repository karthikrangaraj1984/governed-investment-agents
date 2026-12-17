"""Point-in-time feature panel. A fundamental is usable from its report date, never from its period end, and the
universe each month is the stocks listed that month, including ones that later delist."""
from __future__ import annotations

from functools import lru_cache

import numpy as np
import pandas as pd

from govdata import table

FUNDAMENTAL = ["accruals", "call_tone", "employee_growth", "patent_count_growth", "board_size", "web_traffic_growth",
               "insider_buy_ratio", "capex_to_sales", "dividend_change", "inventory_turnover_change"]
FEATURES = {
    "revision_breadth": "Analyst revision breadth this month: (up - down) / analysts, standardised",
    "ret_1m": "The stock's total return this month",
    "size": "Log market capitalisation at the start of the month",
    "accruals": "Accruals ((net income - operating cash flow) / assets) from the latest reported quarter",
    "call_tone": "Tone of the latest earnings call, scored on the call transcript",
    "employee_growth": "Year-on-year headcount growth, latest reported quarter",
    "patent_count_growth": "Growth in granted patents, latest reported quarter",
    "board_size": "Board size relative to sector peers, latest reported quarter",
    "web_traffic_growth": "Web traffic growth, latest reported quarter",
    "insider_buy_ratio": "Insider buys / (buys + sells), latest reported quarter",
    "capex_to_sales": "Capital expenditure / sales, latest reported quarter",
    "dividend_change": "Change in dividend per share, latest reported quarter",
    "inventory_turnover_change": "Change in inventory turnover, latest reported quarter",
}
SOURCES = {"revision_breadth": "analyst_revisions", "ret_1m": "monthly_returns", "size": "monthly_returns",
           **{f: "fundamentals" for f in FUNDAMENTAL}}


@lru_cache(maxsize=2)
def panel(point_in_time: bool = True) -> pd.DataFrame:
    """One row per (month_end, security_id) the stock was listed: this month's return, next month's return, sector,
    and every feature as known at the month end. point_in_time=False joins fundamentals on period end instead of
    report date: that is look-ahead bias, offered only to show what it does."""
    r = table("monthly_returns")
    r["month_end"] = pd.to_datetime(r["month_end"])
    r = r.sort_values(["security_id", "month_end"])
    r["fwd_return"] = r.groupby("security_id")["total_return"].shift(-1)
    r["ret_1m"] = r["total_return"]
    r["size"] = np.log(r["market_cap_start_usdm"])
    rv = table("analyst_revisions")
    rv["month_end"] = pd.to_datetime(rv["month_end"])
    p = r.merge(rv, on=["security_id", "month_end"], how="left")
    f = table("fundamentals")
    f["avail"] = pd.to_datetime(f["report_date"] if point_in_time else f["period_end"])
    f = f.sort_values("avail")
    p = pd.merge_asof(p.sort_values("month_end"), f[["security_id", "avail"] + FUNDAMENTAL],
                      left_on="month_end", right_on="avail", by="security_id", direction="backward")
    u = table("universe")[["security_id", "sector"]]
    p = p.merge(u, on="security_id", how="left").drop(columns=["avail"])
    return p.sort_values(["month_end", "security_id"]).reset_index(drop=True)
