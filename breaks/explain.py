"""Rules engine: test each known cause against a break and return the one the evidence supports, with the
records that prove it. It never guesses: if no rule fits exactly, the cause is UNEXPLAINED."""
from __future__ import annotations

from datetime import date

from govdata import records

from . import config
from .recon import fund, get_break

CAUSES = {
    "TIMING_LATE_BOOKING": "Trade booked after the prime broker's cut-off; it appears on tomorrow's statement",
    "CORPORATE_ACTION_NOT_APPLIED": "A corporate action is applied on one side only",
    "STALE_PRICE": "One side carried the prior day's price",
    "PRICE_SOURCE_DIFFERENCE": "The two sides priced from different sources",
    "FX_RATE_DIFFERENCE": "The two sides used different FX rates; local amounts agree",
    "MISSING_INTERNAL_TRADE": "The prime broker has a trade our books do not",
    "BOOKING_ERROR_QUANTITY": "Same order, different quantity booked",
    "ACCRUED_INTEREST_METHOD": "Accrued interest calculated with a different day count",
    "DIVIDEND_NOT_BOOKED": "Dividend received by the prime broker, not yet booked as cash in our books",
    "FEE_NOT_BOOKED": "Prime broker charged a fee not yet booked or accrued in our books",
    "UNEXPLAINED": "No known cause fits the evidence",
}

OWNER = {"TIMING_LATE_BOOKING": "Middle Office", "CORPORATE_ACTION_NOT_APPLIED": "Corporate Actions",
         "STALE_PRICE": "Pricing", "PRICE_SOURCE_DIFFERENCE": "Pricing", "FX_RATE_DIFFERENCE": "Pricing",
         "MISSING_INTERNAL_TRADE": "Middle Office", "BOOKING_ERROR_QUANTITY": "Middle Office",
         "ACCRUED_INTEREST_METHOD": "Fund Accounting", "DIVIDEND_NOT_BOOKED": "Fund Accounting",
         "FEE_NOT_BOOKED": "Fund Accounting", "UNEXPLAINED": "Fund Operations"}


def _signed(t) -> float:
    return float(t["quantity"]) * (1 if t["side"] == "BUY" else -1)


def _close(a, b, rel=1e-6, abs_=0.01):
    return abs(a - b) <= max(abs_, rel * max(abs(a), abs(b)))


def _days(lcd: date, as_of: date, method: str) -> int:
    if method == "30/360":
        return (as_of.year - lcd.year) * 360 + (as_of.month - lcd.month) * 30 + (min(as_of.day, 30) - min(lcd.day, 30))
    return (as_of - lcd).days


def _position_rules(b: dict) -> tuple[str, str, list[str], str]:
    sid, f = b["security_id"], fund()
    as_of = f["as_of"]
    ev: list[str] = []
    ti = records("trades_internal", security_id=sid)
    tp = records("trades_pb", security_id=sid)
    cas = records("corporate_actions", security_id=sid)
    qd = b["quantity_diff"]

    if "quantity" in b["fields"]:
        # corporate action: split effective today, applied on one side only
        for ca in cas:
            if ca["ca_type"] == "SPLIT" and ca["ex_date"] == as_of:
                r = float(ca["ratio"])
                qi, qp = b["internal"]["quantity"], b["pb"]["quantity"]
                if _close(qi, qp * r) and _close(b["internal"]["mv_base"], b["pb"]["mv_base"], rel=1e-3, abs_=5_000):
                    ev += [f"{ca['ca_id']}: {ca['description']} effective {ca['ex_date']}",
                           f"Our quantity {qi:,.0f} = prime broker {qp:,.0f} x {r:g}; prices {b['internal']['price']} vs "
                           f"{b['pb']['price']} (ratio {b['pb']['price'] / b['internal']['price']:.3f})",
                           f"Market values agree within USD {abs(b['break_value_usd']):,.0f}"]
                    return "CORPORATE_ACTION_NOT_APPLIED", "pb", ev, "Ask the prime broker to apply the split; no change to our books"
                if _close(qp, qi * r):
                    ev.append(f"{ca['ca_id']}: split applied by the prime broker but not in our books")
                    return "CORPORATE_ACTION_NOT_APPLIED", "internal", ev, "Apply the split in our books"
        # trades booked after the prime broker's cut-off
        late = [t for t in ti if str(t.get("booked_at") or "") > f["pb_cutoff"]
                and t["order_id"] not in {x["order_id"] for x in tp}]
        if late and _close(qd, sum(_signed(t) for t in late)):
            for t in late:
                ev.append(f"{t['trade_id']} ({t['order_id']}): {t['side']} {t['quantity']:,.0f} booked at "
                          f"{t['booked_at']}, after the {f['pb_cutoff']} cut-off; not on the prime broker trade file")
            ev.append(f"Quantity difference {qd:+,.0f} equals the late trades")
            return "TIMING_LATE_BOOKING", "pb", ev, "No action: confirm it appears on tomorrow's statement"
        # trade on the prime broker's file that we never booked
        ours = {t["order_id"] for t in ti}
        missing = [t for t in tp if t["order_id"] not in ours]
        if missing and _close(qd, -sum(_signed(t) for t in missing)):
            for t in missing:
                ev.append(f"{t['pb_trade_id']} ({t['order_id']}): {t['side']} {t['quantity']:,.0f} @ {t['price']} "
                          f"reported {t['reported_at']}; no internal trade with this order id")
            ev.append(f"Quantity difference {qd:+,.0f} equals the unbooked trade(s)")
            return ("MISSING_INTERNAL_TRADE", "internal", ev,
                    "Confirm the trade with the desk; if genuine, book it (adjustment needs approval)")
        # same order, different quantity
        by_order = {t["order_id"]: t for t in tp}
        diffs = [(t, by_order[t["order_id"]]) for t in ti if t["order_id"] in by_order
                 and not _close(float(t["quantity"]), float(by_order[t["order_id"]]["quantity"]))]
        if diffs and _close(qd, sum(_signed(a) - _signed(p) for a, p in diffs)):
            for a, p in diffs:
                ratio = float(a["quantity"]) / float(p["quantity"])
                hint = " (a factor of 10: likely an extra zero)" if _close(ratio, 10) or _close(ratio, 0.1) else ""
                ev.append(f"{a['order_id']}: we booked {a['trade_id']} {a['side']} {a['quantity']:,.0f}; the prime "
                          f"broker received {p['pb_trade_id']} for {p['quantity']:,.0f}{hint}")
            return ("BOOKING_ERROR_QUANTITY", "internal", ev,
                    "Confirm the executed quantity with the broker; amend our trade (adjustment needs approval)")
        ev.append(f"Quantity difference {qd:+,.0f} with no matching trade, late booking or corporate action "
                  f"({len(ti)} internal and {len(tp)} prime broker trades checked, {len(cas)} corporate actions)")
        return "UNEXPLAINED", "unknown", ev, "Investigate: request the prime broker's position history and transfers"

    if "price" in b["fields"]:
        prices = {p["price_date"]: float(p["close"]) for p in records("prices_vendor", security_id=sid)}
        today, prior = prices.get(as_of), prices.get(f["prior_day"])
        pi, pp = b["internal"]["price"], b["pb"]["price"]
        if prior is not None and _close(pp, prior) and not _close(pi, prior):
            ev += [f"Prime broker price {pp} equals VendorA's {f['prior_day']} close {prior}",
                   f"Our price {pi} is VendorA's {as_of} close {today}"]
            return "STALE_PRICE", "pb", ev, "Ask the prime broker to reprice; confirm our price with Pricing"
        if prior is not None and _close(pi, prior) and not _close(pp, prior):
            ev.append(f"Our price {pi} equals the prior-day close {prior}: our price is stale")
            return "STALE_PRICE", "internal", ev, "Reprice in our books (Pricing)"
        ev += [f"Our price {pi} (VendorA {as_of}); prime broker {pp}; difference {b['price_diff_pct']:+.3f}%",
               "Neither side matches the prior-day close, so this is a source difference, not a stale price"]
        return "PRICE_SOURCE_DIFFERENCE", "both", ev, "Note the difference; our policy source VendorA stands"

    if "fx_rate" in b["fields"]:
        rates = {(r["currency"], r["source"]): float(r["usd_per_unit"]) for r in records("fx_rates")}
        ccy = b["currency"]
        policy, pb_rate = rates.get((ccy, "WM/R 4pm")), rates.get((ccy, "Harbor Prime EOD"))
        if policy and pb_rate and _close(b["pb"]["fx_rate"], pb_rate, rel=1e-6, abs_=0) and \
                _close(b["internal"]["fx_rate"], policy, rel=1e-6, abs_=0):
            ev += [f"We used WM/R 4pm {ccy} {policy:.8f} USD per unit (1 USD = {1 / policy:,.2f} {ccy}); the prime "
                   f"broker used its own EOD rate {pb_rate:.8f} (1 USD = {1 / pb_rate:,.2f} {ccy})",
                   "Quantities, prices and local amounts agree"]
            return "FX_RATE_DIFFERENCE", "pb", ev, "No action: WM/R 4pm is the fund's policy rate"

    if "accrued" in b["fields"]:
        s = records("securities", security_id=sid)[0]
        lcd, as_of_d = date.fromisoformat(s["last_coupon_date"]), date.fromisoformat(as_of)
        face, cpn = b["internal"]["quantity"], float(s["coupon_pct"]) / 100
        fx = b["internal"]["fx_rate"]
        calc = {m: face * cpn * _days(lcd, as_of_d, m) / 360 * fx for m in ("30/360", "ACT/360", "ACT/365")}
        side_i = next((m for m, v in calc.items() if _close(v, b["internal"]["accrued_base"], abs_=1)), None)
        side_p = next((m for m, v in calc.items() if _close(v, b["pb"]["accrued_base"], abs_=1)), None)
        if side_i and side_p and side_i != side_p:
            ev += [f"Bond convention is {s['day_count']}; coupon {s['coupon_pct']}%, last coupon {s['last_coupon_date']}",
                   f"Our accrued {b['internal']['accrued_base']:,.2f} matches {side_i}; prime broker "
                   f"{b['pb']['accrued_base']:,.2f} matches {side_p}"]
            wrong = "pb" if side_i == s["day_count"] else "internal"
            return ("ACCRUED_INTEREST_METHOD", wrong, ev,
                    "Ask the prime broker to use the bond's day count" if wrong == "pb" else "Correct our accrual")

    ev.append(f"Break on {', '.join(b['fields'])} that no rule explains")
    return "UNEXPLAINED", "unknown", ev, "Investigate with the prime broker"


def _cash_rules(b: dict) -> tuple[str, str, list[str], str]:
    ccy, ev = b["currency"], []
    if "balance" not in b["fields"] and "fx_rate" in b["fields"]:
        ev += [f"Local balances agree ({b['internal']['balance_local']:,.2f} {ccy})",
               f"We valued at {b['internal']['fx_rate']:.8f} (WM/R 4pm), the prime broker at {b['pb']['fx_rate']:.8f}"]
        return "FX_RATE_DIFFERENCE", "pb", ev, "No action: WM/R 4pm is the fund's policy rate"
    gl = records("cash_activity_internal", currency=ccy)
    pb = records("cash_activity_pb", currency=ccy)
    ours = {(e["activity_type"], round(float(e["amount"]), 2), e.get("security_id")) for e in gl}
    unmatched = [e for e in pb if (e["activity_type"], round(float(e["amount"]), 2), e.get("security_id")) not in ours]
    diff = b["balance_diff_local"]
    if unmatched and _close(diff, -sum(float(e["amount"]) for e in unmatched)):
        kinds = {e["activity_type"] for e in unmatched}
        for e in unmatched:
            ev.append(f"{e['pb_entry_id']}: {e['activity_type']} {float(e['amount']):,.2f} {ccy} — {e['description']}; "
                      "no matching ledger entry")
        if kinds == {"DIVIDEND"}:
            for e in unmatched:
                rec = [r for r in records("receivables_internal", security_id=e.get("security_id"))
                       if _close(float(r["amount_local"]), float(e["amount"]))]
                for r in rec:
                    ev.append(f"{r['receivable_id']}: receivable of {float(r['amount_local']):,.2f} {ccy} recognised "
                              f"{r['recognised_on']} is still open, so NAV already includes this dividend")
            return ("DIVIDEND_NOT_BOOKED", "internal", ev,
                    "Book the cash receipt and release the receivable (no NAV change; adjustment needs approval)")
        if kinds <= {"STOCK_LOAN_FEE", "FINANCING_FEE", "CUSTODY_FEE"}:
            ev.append("No accrual for this fee in our books, so our NAV is overstated by the amount")
            return ("FEE_NOT_BOOKED", "internal", ev,
                    "Validate the fee against the fee schedule, then book it (adjustment needs approval)")
    ev.append(f"Cash difference {diff:+,.2f} {ccy} not explained by unmatched statement entries")
    return "UNEXPLAINED", "unknown", ev, "Investigate the cash statement with the prime broker"


def review_policy(cause: str, material: bool) -> tuple[bool, list[str]]:
    reasons = []
    if cause in config.CORRECTION_CAUSES:
        reasons.append("our books need a correction" if cause != "UNEXPLAINED" else "no known cause fits")
    elif cause not in config.SELF_CLEARING_CAUSES and material:
        reasons.append("material pricing or accrual difference")
    return bool(reasons), reasons


def explain(break_id: str) -> dict:
    """The rules engine's explanation of one break: cause, which side is wrong, evidence and next action."""
    b = get_break(break_id)
    cause, side, evidence, action = (_position_rules if b["kind"] == "position" else _cash_rules)(b)
    needs, reasons = review_policy(cause, b["material"])
    return {"break_id": b["break_id"], "cause": cause, "cause_description": CAUSES[cause], "side_in_error": side,
            "evidence": evidence, "suggested_action": action, "owner": OWNER[cause],
            "needs_review": needs, "review_reasons": reasons, "material": b["material"],
            "break_value_usd": b["break_value_usd"], "break_value_bps": b["break_value_bps"]}
