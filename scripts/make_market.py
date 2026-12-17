"""Generate the synthetic equity market used by the signal lab (demo 2).

    python scripts/make_market.py

Everything here is invented: 300 fictional stocks, ten years of monthly returns, quarterly fundamentals, analyst
revisions and an earnings-call tone score. Returns are built from a known model, so we know which signals are real:

    real (planted):   revision breadth (+), accruals (-), one-month reversal (-)
    trap:             call tone, which reflects trading *after* the quarter ends; it only looks predictive if you
                      use it before its report date (look-ahead bias)
    noise:            eight more plausible-sounding features with no effect; some look good in-sample by chance

The answer key is written to data/eval/expected_signals.csv. The agent never sees it."""
from __future__ import annotations

import csv
from datetime import date, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "market"
EVAL = ROOT / "data" / "eval"

N_STOCKS = 300
START_YEAR, YEARS = 2016, 10
SECTORS = ["Technology", "Health Care", "Financials", "Industrials", "Consumer", "Energy", "Materials", "Utilities"]
EFFECT = {"revision_breadth": 0.0024, "accruals": -0.0016, "ret_1m": -0.0018}  # monthly return per 1 s.d.
NOISE = ["employee_growth", "patent_count_growth", "board_size", "web_traffic_growth", "insider_buy_ratio",
         "capex_to_sales", "dividend_change", "inventory_turnover_change"]

rng = np.random.default_rng(20161231)


def month_ends() -> list[date]:
    out = []
    for i in range(YEARS * 12):
        y, m = START_YEAR + i // 12, i % 12 + 1
        nxt = date(y + (m == 12), m % 12 + 1, 1)
        out.append(nxt - timedelta(days=1))
    return out


def zs(x):
    x = np.asarray(x, dtype=float)
    return (x - np.nanmean(x)) / (np.nanstd(x) or 1.0)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    EVAL.mkdir(parents=True, exist_ok=True)
    months = month_ends()
    T = len(months)

    # Universe, with listings and delistings so survivorship matters
    sector = rng.integers(0, len(SECTORS), N_STOCKS)
    list_m = np.where(rng.random(N_STOCKS) < 0.15, rng.integers(6, 60, N_STOCKS), 0)
    delist_m = np.where(rng.random(N_STOCKS) < 0.12, rng.integers(30, T, N_STOCKS), T)
    delist_m = np.maximum(delist_m, list_m + 18)
    letters = "ABCDEFGHJKLMNPRSTVWXZ"
    tickers = set()
    while len(tickers) < N_STOCKS:
        tickers.add("".join(rng.choice(list(letters), 4)))
    tickers = sorted(tickers)

    # Persistent characteristics (AR(1) monthly), each roughly N(0,1) in the cross-section
    def ar1(rho, n=N_STOCKS):
        x = np.zeros((T, n))
        x[0] = rng.standard_normal(n)
        for t in range(1, T):
            x[t] = rho * x[t - 1] + np.sqrt(1 - rho ** 2) * rng.standard_normal(n)
        return x

    rev = ar1(0.6)          # analyst revision breadth (monthly)
    acc_q = ar1(0.75)       # accruals, a quarterly fundamental (sampled at quarter ends)
    noise_feats = {k: ar1(rng.uniform(0.5, 0.9)) for k in NOISE}

    mkt = rng.normal(0.007, 0.042, T)
    sect_f = rng.normal(0, 0.025, (T, len(SECTORS)))
    beta = rng.uniform(0.7, 1.4, N_STOCKS)
    idio = rng.uniform(0.06, 0.10, N_STOCKS)

    # Fundamentals: period ends at calendar quarter ends; reported 30-75 days later
    q_idx = [t for t, d in enumerate(months) if d.month in (3, 6, 9, 12)]
    report_lag = rng.integers(30, 76, (len(q_idx), N_STOCKS))
    # accruals known to the market only from the month its report lands
    acc_avail = np.full((T, N_STOCKS), np.nan)
    for qi, t in enumerate(q_idx):
        for i in range(N_STOCKS):
            rd = months[t] + timedelta(days=int(report_lag[qi, i]))
            ta = next((k for k in range(t, T) if months[k] >= rd), None)
            if ta is not None:
                acc_avail[ta:, i] = acc_q[t, i]

    rets = np.full((T, N_STOCKS), np.nan)
    for t in range(T):
        mu = np.zeros(N_STOCKS)
        if t > 0:
            mu += EFFECT["revision_breadth"] * rev[t - 1]
            a = acc_avail[t - 1]
            mu += EFFECT["accruals"] * np.nan_to_num(zs(a) if np.isfinite(a).sum() > 10 else 0 * a)
            prev = np.nan_to_num(rets[t - 1])
            mu += EFFECT["ret_1m"] * zs(prev)
        r = beta * mkt[t] + sect_f[t, sector] + mu + idio * rng.standard_normal(N_STOCKS)
        live = (t >= list_m) & (t < delist_m)
        rets[t] = np.where(live, r, np.nan)
    # delisted names lose 30% in their last month (the survivorship trap)
    for i in range(N_STOCKS):
        if delist_m[i] < T:
            rets[delist_m[i] - 1, i] = rets[delist_m[i] - 1, i] - 0.30

    # Call tone: measured on the report date, it reflects trading since the quarter ended (the look-ahead trap)
    tone = np.full((len(q_idx), N_STOCKS), np.nan)
    for qi, t in enumerate(q_idx):
        after = np.nansum(rets[t + 1:t + 3], axis=0) if t + 1 < T else np.zeros(N_STOCKS)
        tone[qi] = 0.1 * zs(after) + 0.995 * rng.standard_normal(N_STOCKS)

    cap = np.exp(rng.normal(9.5, 1.2, N_STOCKS))  # USD m at start
    caps = np.zeros((T, N_STOCKS))
    caps[0] = cap
    for t in range(1, T):
        caps[t] = caps[t - 1] * (1 + np.nan_to_num(rets[t - 1]))

    def write(name, header, rows):
        with (OUT / name).open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(header)
            w.writerows(rows)

    write("universe.csv", ["security_id", "ticker", "name", "sector", "listed", "delisted"],
          [[f"S{i:03d}", tickers[i], f"{tickers[i].title()} Holdings", SECTORS[sector[i]], months[list_m[i]].isoformat(),
            months[delist_m[i] - 1].isoformat() if delist_m[i] < T else ""] for i in range(N_STOCKS)])
    write("monthly_returns.csv", ["security_id", "month_end", "total_return", "market_cap_start_usdm"],
          [[f"S{i:03d}", months[t].isoformat(), round(float(rets[t, i]), 6), round(float(caps[t, i]), 1)]
           for t in range(T) for i in range(N_STOCKS) if np.isfinite(rets[t, i])])
    write("analyst_revisions.csv", ["security_id", "month_end", "revision_breadth"],
          [[f"S{i:03d}", months[t].isoformat(), round(float(rev[t, i]), 4)]
           for t in range(T) for i in range(N_STOCKS) if list_m[i] <= t < delist_m[i]])
    fund_rows = []
    for qi, t in enumerate(q_idx):
        for i in range(N_STOCKS):
            if not (list_m[i] <= t < delist_m[i]):
                continue
            rd = months[t] + timedelta(days=int(report_lag[qi, i]))
            ta = max(0.0, rng.normal(2000, 600))
            fund_rows.append([f"S{i:03d}", months[t].isoformat(), rd.isoformat(), round(float(acc_q[t, i]), 4),
                              round(float(tone[qi, i]), 4)] +
                             [round(float(noise_feats[k][t, i]), 4) for k in NOISE] + [round(ta, 1)])
    write("fundamentals.csv", ["security_id", "period_end", "report_date", "accruals", "call_tone"] + NOISE
          + ["total_assets_usdm"], fund_rows)

    with (EVAL / "expected_signals.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["feature", "truth", "expected_sign", "note"])
        w.writerow(["revision_breadth", "real", "+", "Planted: +0.24% a month per s.d."])
        w.writerow(["accruals", "real", "-", "Planted: -0.16% a month per s.d., from the report date"])
        w.writerow(["ret_1m", "real", "-", "Planted one-month reversal: -0.18% a month per s.d."])
        w.writerow(["call_tone", "trap", "", "No effect once used from its report date; looks strong with look-ahead"])
        for k in NOISE:
            w.writerow([k, "noise", "", "No effect"])
        w.writerow(["size", "noise", "", "No effect"])
    print(f"Wrote {N_STOCKS} stocks x {T} months; {len(fund_rows)} fundamental rows")


if __name__ == "__main__":
    main()
