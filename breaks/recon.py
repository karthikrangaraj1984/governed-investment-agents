"""Reconcile the fund's books with the prime broker: find position and cash breaks, size each one against NAV,
and build the NAV bridge from our NAV to the prime broker's."""
from __future__ import annotations

from functools import lru_cache

import pandas as pd

from govdata import table

from . import config


def fund() -> dict:
    return table("fund_info").iloc[0].to_dict()


def nav_internal() -> float:
    p, c, r = table("positions_internal"), table("cash_balances"), table("receivables_internal")
    return float(p.mv_base.sum() + p.accrued_base.sum() + c[c.source == "internal"].balance_base.sum()
                 + r.amount_base.sum())


def nav_pb() -> float:
    p, c = table("positions_pb"), table("cash_balances")
    return float(p.mv_base.sum() + p.accrued_base.sum() + c[c.source == "pb"].balance_base.sum())


def _rel(a, b):
    if pd.isna(a) or pd.isna(b):
        return None
    if b == 0:
        return 0.0 if a == 0 else float("inf")
    return a / b - 1


@lru_cache(maxsize=1)
def _breaks() -> tuple:
    sec = table("securities").set_index("security_id")
    i = table("positions_internal").set_index("security_id")
    p = table("positions_pb").set_index("security_id")
    nav = nav_internal()
    out = []
    for sid in sorted(set(i.index) | set(p.index)):
        a = i.loc[sid] if sid in i.index else None
        b = p.loc[sid] if sid in p.index else None
        asset = sec.loc[sid, "asset_class"] if sid in sec.index else "Equity"
        fields = []
        qa = float(a.quantity) if a is not None else 0.0
        qb = float(b.quantity) if b is not None else 0.0
        if abs(qa - qb) > config.QTY_TOLERANCE:
            fields.append("quantity")
        price_rel = _rel(a.price, b.price) if a is not None and b is not None else None
        if price_rel is not None and abs(price_rel) > config.PRICE_TOLERANCE[asset]:
            fields.append("price")
        fx_rel = _rel(a.fx_rate, b.fx_rate) if a is not None and b is not None else None
        mv_a = float(a.mv_base) if a is not None else 0.0
        mv_b = float(b.mv_base) if b is not None else 0.0
        acc_a = float(a.accrued_base) if a is not None else 0.0
        acc_b = float(b.accrued_base) if b is not None else 0.0
        if abs(mv_a - mv_b) > config.MV_TOLERANCE_USD:
            if fx_rel is not None and abs(fx_rel) > config.FX_TOLERANCE:
                fields.append("fx_rate")
            if not fields:
                fields.append("market_value")
        if abs(acc_a - acc_b) > config.ACCRUED_TOLERANCE_USD:
            fields.append("accrued")
        if not fields:
            continue
        impact = (mv_a + acc_a) - (mv_b + acc_b)
        out.append({
            "break_id": f"POS-{sid}", "break_key": f"POSITION:{sid}", "kind": "position", "security_id": sid,
            "ticker": sec.loc[sid, "ticker"] if sid in sec.index else None, "asset_class": asset,
            "currency": (a if a is not None else b).currency, "fields": fields,
            "internal": {"quantity": qa, "price": float(a.price) if a is not None else None,
                         "fx_rate": float(a.fx_rate) if a is not None else None, "mv_base": mv_a, "accrued_base": acc_a},
            "pb": {"quantity": qb, "price": float(b.price) if b is not None else None,
                   "fx_rate": float(b.fx_rate) if b is not None else None, "mv_base": mv_b, "accrued_base": acc_b},
            "quantity_diff": qa - qb, "price_diff_pct": None if price_rel is None else round(price_rel * 100, 4),
            "fx_diff_pct": None if fx_rel is None else round(fx_rel * 100, 4),
            "break_value_usd": round(impact, 2), "break_value_bps": round(impact / nav * 1e4, 3),
        })

    cash = table("cash_balances")
    for ccy in sorted(cash.currency.unique()):
        a = cash[(cash.currency == ccy) & (cash.source == "internal")].iloc[0]
        b = cash[(cash.currency == ccy) & (cash.source == "pb")].iloc[0]
        fields = []
        if abs(a.balance_local - b.balance_local) > config.CASH_TOLERANCE_LOCAL:
            fields.append("balance")
        fx_rel = _rel(a.fx_rate, b.fx_rate)
        if abs(a.balance_base - b.balance_base) > config.CASH_TOLERANCE_USD and abs(fx_rel) > config.FX_TOLERANCE:
            fields.append("fx_rate")
        if not fields:
            continue
        impact = float(a.balance_base - b.balance_base)
        out.append({
            "break_id": f"CASH-{ccy}", "break_key": f"CASH:{ccy}", "kind": "cash", "security_id": None,
            "ticker": None, "asset_class": "Cash", "currency": ccy, "fields": fields,
            "internal": {"balance_local": float(a.balance_local), "fx_rate": float(a.fx_rate),
                         "balance_base": float(a.balance_base)},
            "pb": {"balance_local": float(b.balance_local), "fx_rate": float(b.fx_rate),
                   "balance_base": float(b.balance_base)},
            "balance_diff_local": round(float(a.balance_local - b.balance_local), 2),
            "fx_diff_pct": round(fx_rel * 100, 4),
            "break_value_usd": round(impact, 2), "break_value_bps": round(impact / nav * 1e4, 3),
        })
    mat = float(fund()["materiality_bps"])
    for brk in out:
        brk["material"] = abs(brk["break_value_bps"]) >= mat
    return tuple(out)


def find_breaks() -> list[dict]:
    """Every break between our books and the prime broker, largest break value first."""
    return sorted((dict(b) for b in _breaks()), key=lambda b: -abs(b["break_value_usd"]))


def get_break(break_id: str) -> dict:
    for b in _breaks():
        if b["break_id"] == break_id.upper():
            return dict(b)
    raise LookupError(f"No break {break_id!r}. Break ids look like POS-EQ001 or CASH-EUR.")


def nav_bridge() -> dict:
    """Our NAV to the prime broker statement's value: each break's value plus items only in our books (receivables)."""
    nav_i, nav_p = nav_internal(), nav_pb()
    rec = table("receivables_internal")
    steps = [{"item": b["break_id"], "label": f"{b['break_id']} ({', '.join(b['fields'])})",
              "impact_usd": b["break_value_usd"]} for b in find_breaks()]
    for _, r in rec.iterrows():
        steps.append({"item": r.receivable_id, "label": f"{r.receivable_id} receivable (internal only)",
                      "impact_usd": round(float(r.amount_base), 2)})
    within_tolerance = round(nav_i - nav_p - sum(s["impact_usd"] for s in steps), 2)
    f = fund()
    return {"as_of": f["as_of"], "nav_internal": round(nav_i, 2), "nav_pb": round(nav_p, 2),
            "difference": round(nav_i - nav_p, 2), "difference_bps": round((nav_i - nav_p) / nav_i * 1e4, 3),
            "nav_per_unit": round(nav_i / float(f["units_outstanding"]), 4), "steps": steps,
            "within_tolerance": within_tolerance,
            "lineage": ["positions_internal", "positions_pb", "cash_balances", "receivables_internal", "fund_info"]}
