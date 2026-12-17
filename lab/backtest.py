"""Long-short backtest of a signal on the point-in-time panel."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from . import config
from .features import FEATURES, panel


def validate_spec(spec: dict) -> dict:
    """Normalise and check a signal spec: {"features": {name: weight}, "neutralize": "sector"|None,
    "quantiles": 5, "cost_bps": 10}."""
    feats = spec.get("features") or {}
    if not isinstance(feats, dict) or not feats:
        raise ValueError('Give features as {"feature_name": weight}, e.g. {"revision_breadth": 1}')
    unknown = [f for f in feats if f not in FEATURES]
    if unknown:
        raise ValueError(f"Unknown features {unknown}. Known: {', '.join(FEATURES)}")
    if len(feats) > config.MAX_FEATURES_PER_SIGNAL:
        raise ValueError(f"At most {config.MAX_FEATURES_PER_SIGNAL} features in one signal.")
    w = {f: float(v) for f, v in feats.items()}
    if not any(w.values()):
        raise ValueError("At least one weight must be non-zero.")
    neut = spec.get("neutralize") or None
    if neut not in (None, "sector"):
        raise ValueError('neutralize must be "sector" or omitted')
    q = int(spec.get("quantiles", config.DEFAULT_QUANTILES))
    if q not in (3, 5, 10):
        raise ValueError("quantiles must be 3, 5 or 10")
    cost = float(spec.get("cost_bps", config.DEFAULT_COST_BPS))
    if not 0 <= cost <= 100:
        raise ValueError("cost_bps must be between 0 and 100")
    return {"features": dict(sorted(w.items())), "neutralize": neut, "quantiles": q, "cost_bps": cost}


def _z(s: pd.Series) -> pd.Series:
    sd = s.std()
    return (s - s.mean()) / sd if sd and not math.isnan(sd) else s * 0


def score(df: pd.DataFrame, spec: dict) -> pd.Series:
    keys = ["month_end", "sector"] if spec["neutralize"] == "sector" else ["month_end"]
    total = pd.Series(0.0, index=df.index)
    for f, w in spec["features"].items():
        total = total + w * df.groupby(keys)[f].transform(_z).fillna(0.0)
    return total


def run(spec: dict, period: str = "in_sample", point_in_time: bool = True) -> dict:
    spec = validate_spec(spec)
    lo, hi = config.IN_SAMPLE if period == "in_sample" else config.HOLDOUT if period == "holdout" else (None, None)
    if lo is None:
        raise ValueError("period must be in_sample or holdout")
    p = panel(point_in_time)
    p = p[(p.month_end >= lo) & (p.month_end <= hi) & p.fwd_return.notna()].copy()
    needed = list(spec["features"])
    p = p.dropna(subset=needed, how="all")
    p["score"] = score(p, spec)
    q = spec["quantiles"]
    p["bucket"] = p.groupby("month_end")["score"].transform(
        lambda s: pd.qcut(s.rank(method="first"), q, labels=False) if len(s) >= q * 5 else np.nan)
    p = p.dropna(subset=["bucket"])
    top, bot = q - 1, 0
    months, ls, ics, turn = [], [], [], []
    prev_long, prev_short = set(), set()
    for m, g in p.groupby("month_end"):
        L, S = g[g.bucket == top], g[g.bucket == bot]
        longs, shorts = set(L.security_id), set(S.security_id)
        t = (1 - len(longs & prev_long) / max(len(longs), 1) + 1 - len(shorts & prev_short) / max(len(shorts), 1)) / 2 \
            if prev_long else 1.0
        prev_long, prev_short = longs, shorts
        gross = L.fwd_return.mean() - S.fwd_return.mean()
        net = gross - 2 * t * spec["cost_bps"] / 1e4
        months.append(m)
        ls.append(net)
        turn.append(t)
        ics.append(g["score"].rank().corr(g["fwd_return"].rank()))
    r = np.array(ls)
    n = len(r)
    mean, sd = float(r.mean()), float(r.std(ddof=1))
    t_stat = mean / (sd / math.sqrt(n)) if sd else 0.0
    ic = np.array(ics)
    cum = np.cumprod(1 + r)
    dd = float((cum / np.maximum.accumulate(cum) - 1).min())
    by_year = pd.Series(r, index=pd.to_datetime(months)).groupby(lambda d: d.year).apply(
        lambda x: float(np.prod(1 + x) - 1))
    return {
        "spec": spec, "period": period, "point_in_time": point_in_time,
        "first_month": str(pd.Timestamp(months[0]).date()), "last_month": str(pd.Timestamp(months[-1]).date()),
        "months": n, "avg_stocks_per_side": round(len(p) / n / q, 1),
        "mean_monthly_return_pct": round(mean * 100, 3), "annual_return_pct": round(mean * 1200, 2),
        "annual_vol_pct": round(sd * math.sqrt(12) * 100, 2),
        "sharpe": round(mean / sd * math.sqrt(12), 2) if sd else 0.0, "t_stat": round(t_stat, 2),
        "ic_mean": round(float(np.nanmean(ic)), 4),
        "ic_t_stat": round(float(np.nanmean(ic) / (np.nanstd(ic, ddof=1) / math.sqrt(n))), 2),
        "hit_rate_pct": round(float((r > 0).mean() * 100), 1), "max_drawdown_pct": round(dd * 100, 2),
        "avg_turnover_pct": round(float(np.mean(turn[1:])) * 100, 1) if n > 1 else None,
        "by_year_pct": {int(k): round(v * 100, 2) for k, v in by_year.items()},
        "monthly": [{"month": str(pd.Timestamp(m).date()), "return_pct": round(x * 100, 3)} for m, x in zip(months, r)],
        "lineage": sorted({"monthly_returns", "universe"} | {__import__("lab.features", fromlist=["SOURCES"]).SOURCES[f]
                                                             for f in spec["features"]}),
    }
