"""Generate the synthetic fund data used by the demos.

    python scripts/make_data.py

Everything here is invented: the fund, the prime broker, every security, price, trade and rate. The script is
deterministic (fixed seed), so the CSVs in data/fund are reproducible. It plants a known set of breaks between
the fund's own books and the prime broker's statement and writes the answer key to data/eval/expected_breaks.csv,
which the evaluation uses and the agent never sees."""
from __future__ import annotations

import csv
import random
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FUND = ROOT / "data" / "fund"
EVAL = ROOT / "data" / "eval"

AS_OF = date(2026, 12, 15)
PRIOR = date(2026, 12, 14)
ACCOUNT = "NBMS-01"
PB_CUTOFF = "17:00"

rng = random.Random(20261215)

# Fictional securities: (id, ticker, name, type, currency, country, sector)
EQUITIES = [
    ("EQ001", "HLXB", "Helixbay Therapeutics", "USD", "US", "Health Care"),
    ("EQ002", "VRDN", "Veridian Grid Systems", "USD", "US", "Utilities"),
    ("EQ003", "KSTL", "Kestrel Logistics", "USD", "US", "Industrials"),
    ("EQ004", "ORBT", "Orbitra Space Networks", "USD", "US", "Communication"),
    ("EQ005", "LMNA", "Lumina Semiconductor", "USD", "US", "Technology"),
    ("EQ006", "QRTZ", "Quartzline Materials", "USD", "US", "Materials"),
    ("EQ007", "PNDR", "Pondero Software", "USD", "US", "Technology"),
    ("EQ008", "BRKW", "Brookway Financial", "USD", "US", "Financials"),
    ("EQ009", "CDRX", "Cedarix Health", "USD", "US", "Health Care"),
    ("EQ010", "TRNV", "Tornavia Motors", "USD", "US", "Consumer"),
    ("EQ011", "ALTS", "Altasync Cloud", "USD", "US", "Technology"),
    ("EQ012", "MRGO", "Marigold Foods", "USD", "US", "Consumer Staples"),
    ("EQ013", "FNXR", "Fenix Rail", "USD", "US", "Industrials"),
    ("EQ014", "GLVN", "Galvane Energy", "USD", "US", "Energy"),
    ("EQ015", "SBLE", "Sable Insurance Group", "USD", "US", "Financials"),
    ("EQ016", "NWHL", "Northwhale Media", "USD", "US", "Communication"),
    ("EQ017", "SOLR", "Solaris Werke AG", "EUR", "DE", "Utilities"),
    ("EQ018", "BRNM", "Bernamo Industriale", "EUR", "IT", "Industrials"),
    ("EQ019", "LVRE", "Lavoire Luxe SA", "EUR", "FR", "Consumer"),
    ("EQ020", "DMNT", "Demantis Chemie AG", "EUR", "DE", "Materials"),
    ("EQ021", "ESPR", "Esparra Banco", "EUR", "ES", "Financials"),
    ("EQ022", "THMS", "Thameside Retail plc", "GBP", "GB", "Consumer"),
    ("EQ023", "CRWN", "Crownmoor Mining plc", "GBP", "GB", "Materials"),
    ("EQ024", "WLDN", "Weldon Pharma plc", "GBP", "GB", "Health Care"),
    ("EQ025", "AVLN", "Avalon Utilities plc", "GBP", "GB", "Utilities"),
    ("EQ026", "KZMI", "Kazemi Robotics KK", "JPY", "JP", "Industrials"),
    ("EQ027", "HKRU", "Hikaru Electronics KK", "JPY", "JP", "Technology"),
    ("EQ028", "SKRA", "Sakura Trading KK", "JPY", "JP", "Industrials"),
    ("EQ029", "MTSB", "Matsubara Foods KK", "JPY", "JP", "Consumer Staples"),
    ("EQ030", "TNKA", "Tanaka Precision KK", "JPY", "JP", "Industrials"),
]
# Bonds: (id, ticker, name, currency, coupon %, maturity, last coupon date, day count)
BONDS = [
    ("BD001", "ACME 5.25 2031", "Acmeport Holdings 5.25% 2031", "USD", 5.25, "2031-06-15", "2026-06-15", "30/360"),
    ("BD002", "RVRS 4.10 2029", "Riverstone Capital 4.10% 2029", "USD", 4.10, "2029-09-15", "2026-09-15", "30/360"),
    ("BD003", "HLDN 6.00 2033", "Haldane Energy 6.00% 2033", "USD", 6.00, "2033-06-15", "2026-06-15", "30/360"),
    ("BD004", "EUCR 3.75 2030", "Eurocrest Finance 3.75% 2030", "EUR", 3.75, "2030-06-15", "2026-06-15", "30/360"),
]

FX = {"USD": 1.0, "EUR": 1.0842, "GBP": 1.2671, "JPY": 1 / 150.35}  # USD per 1 unit of local currency
PB_FX = dict(FX, JPY=1 / 151.20)  # planted: prime broker used a different JPY snapshot

expected: list[dict] = []


def plant(kind, key, cause, side, review, note):
    expected.append({"break_key": f"{kind}:{key}", "expected_cause": cause, "expected_side": side,
                     "needs_review": "yes" if review else "no", "note": note})


def r2(x):
    return round(x, 2)


def main():
    FUND.mkdir(parents=True, exist_ok=True)
    EVAL.mkdir(parents=True, exist_ok=True)

    securities, prices = [], []
    pos_int, pos_pb = {}, {}
    for sid, tkr, name, ccy, country, sector in EQUITIES:
        securities.append({"security_id": sid, "ticker": tkr, "name": name, "asset_class": "Equity",
                           "currency": ccy, "country": country, "sector": sector, "coupon_pct": "",
                           "maturity": "", "last_coupon_date": "", "day_count": ""})
        base = {"USD": rng.uniform(20, 380), "EUR": rng.uniform(15, 220), "GBP": rng.uniform(2, 45),
                "JPY": rng.uniform(900, 9000)}[ccy]
        prior = round(base, 2) if ccy != "JPY" else round(base)
        move = rng.uniform(-0.03, 0.03)
        close = round(prior * (1 + move), 2) if ccy != "JPY" else round(prior * (1 + move))
        prices.append({"security_id": sid, "price_date": PRIOR.isoformat(), "close": prior, "vendor": "VendorA"})
        prices.append({"security_id": sid, "price_date": AS_OF.isoformat(), "close": close, "vendor": "VendorA"})
        target_usd = rng.uniform(18e6, 55e6) * (1 if rng.random() > 0.22 else -0.6)  # a few shorts
        qty = int(round(target_usd / (close * FX[ccy]), -2)) or 100
        pos_int[sid] = {"quantity": qty, "price": close}
        pos_pb[sid] = {"quantity": qty, "price": close}

    for sid in ("EQ001", "EQ003", "EQ005", "EQ006", "EQ017"):  # long positions keep the stories simple
        for pos in (pos_int, pos_pb):
            pos[sid]["quantity"] = abs(pos[sid]["quantity"])

    for sid, tkr, name, ccy, cpn, mat, lcd, dc in BONDS:
        securities.append({"security_id": sid, "ticker": tkr, "name": name, "asset_class": "Bond",
                           "currency": ccy, "country": "US" if ccy == "USD" else "LU", "sector": "Credit",
                           "coupon_pct": cpn, "maturity": mat, "last_coupon_date": lcd, "day_count": dc})
        prior = round(rng.uniform(94, 103), 3)
        close = round(prior + rng.uniform(-0.4, 0.4), 3)
        prices.append({"security_id": sid, "price_date": PRIOR.isoformat(), "close": prior, "vendor": "VendorA"})
        prices.append({"security_id": sid, "price_date": AS_OF.isoformat(), "close": close, "vendor": "VendorA"})
        face = int(round(rng.uniform(20e6, 40e6), -5))
        pos_int[sid] = {"quantity": face, "price": close}
        pos_pb[sid] = {"quantity": face, "price": close}

    price_today = {p["security_id"]: p["close"] for p in prices if p["price_date"] == AS_OF.isoformat()}
    price_prior = {p["security_id"]: p["close"] for p in prices if p["price_date"] == PRIOR.isoformat()}

    trades_int, trades_pb = [], []
    tid = [5000]

    def trade(sid, side, qty, px, booked, internal=True, pb=True, pb_qty=None, order=None):
        tid[0] += 1
        order = order or f"ORD-{tid[0] + 3000}"
        row = {"order_id": order, "trade_date": AS_OF.isoformat(), "settle_date": "2026-12-16",
               "security_id": sid, "side": side, "price": px, "broker": "Harbor Prime"}
        if internal:
            trades_int.append({"trade_id": f"T-{tid[0]}", **row, "quantity": qty, "booked_at": booked})
        if pb:
            trades_pb.append({"pb_trade_id": f"HP-{tid[0] + 70000}", **row,
                              "quantity": pb_qty if pb_qty is not None else qty, "reported_at": "16:45"})

    # Ordinary trades that agree on both sides (already in both position files)
    for sid in ("EQ007", "EQ011", "EQ017", "EQ022", "EQ008", "EQ013"):
        q = int(round(rng.uniform(5_000, 40_000), -2))
        trade(sid, rng.choice(["BUY", "SELL"]), q, price_today[sid], f"1{rng.randint(0, 5)}:{rng.randint(10, 59)}")

    # 1. Timing: a buy booked internally after the prime broker's 17:00 cut-off
    q = 50_000
    trade("EQ001", "BUY", q, price_today["EQ001"], "18:42", pb=False)
    pos_int["EQ001"]["quantity"] += q
    plant("POSITION", "EQ001", "TIMING_LATE_BOOKING", "pb", False,
          "Buy of 50,000 booked at 18:42, after the 17:00 prime broker cut-off; clears tomorrow")

    # 2. 3-for-1 split effective today: applied in our books, not yet by the prime broker
    ca = [{"ca_id": "CA-901", "security_id": "EQ002", "ca_type": "SPLIT", "ex_date": AS_OF.isoformat(),
           "pay_date": AS_OF.isoformat(), "ratio": 3, "amount_per_share": "", "currency": "USD",
           "description": "3-for-1 stock split"}]
    pre = pos_int["EQ002"]["quantity"]
    split_px = round(price_prior["EQ002"] / 3, 2)
    for p in prices:
        if p["security_id"] == "EQ002" and p["price_date"] == AS_OF.isoformat():
            p["close"] = split_px
    price_today["EQ002"] = split_px
    pos_int["EQ002"] = {"quantity": pre * 3, "price": split_px}
    pos_pb["EQ002"] = {"quantity": pre, "price": price_prior["EQ002"]}
    plant("POSITION", "EQ002", "CORPORATE_ACTION_NOT_APPLIED", "pb", False,
          "3-for-1 split effective today applied internally but not by the prime broker; market value agrees")

    # 3. Stale price at the prime broker (carried yesterday's close)
    pos_pb["EQ003"]["price"] = price_prior["EQ003"]
    if abs(price_prior["EQ003"] / price_today["EQ003"] - 1) < 0.02:  # make sure it is a visible move
        for p in prices:
            if p["security_id"] == "EQ003" and p["price_date"] == AS_OF.isoformat():
                p["close"] = round(price_prior["EQ003"] * 1.041, 2)
        price_today["EQ003"] = round(price_prior["EQ003"] * 1.041, 2)
        pos_int["EQ003"]["price"] = price_today["EQ003"]
    plant("POSITION", "EQ003", "STALE_PRICE", "pb", True,
          "Prime broker carried yesterday's close; material to NAV")

    # 4. Evaluated bond price differs between sources
    pos_pb["BD002"]["price"] = round(price_today["BD002"] - 0.10, 3)
    plant("POSITION", "BD002", "PRICE_SOURCE_DIFFERENCE", "both", False,
          "Prime broker's evaluated price is 0.10 lower than VendorA; immaterial")

    # 5. JPY rate snapshot (three yen positions break for one reason)
    for sid in ("EQ026", "EQ028", "EQ030"):
        plant("POSITION", sid, "FX_RATE_DIFFERENCE", "pb", False,
              "Prime broker used USDJPY 151.20 vs WM/R 4pm 150.35")
    # the other two yen positions are tiny, so their FX difference stays inside tolerance
    for sid in ("EQ027", "EQ029"):
        pos_int[sid]["quantity"] = pos_pb[sid]["quantity"] = int(round(30_000 / (price_today[sid] * FX["JPY"]), -2))

    # 6. Missing internal trade: the prime broker shows a sell we never booked
    q = 12_000
    trade("EQ004", "SELL", q, price_today["EQ004"], "", internal=False, order="ORD-9917")
    pos_pb["EQ004"]["quantity"] -= q
    plant("POSITION", "EQ004", "MISSING_INTERNAL_TRADE", "internal", True,
          "Sell of 12,000 on the prime broker statement with no internal booking")

    # 7. Quantity booking error: we booked 100,000, the broker executed 10,000
    trade("EQ005", "BUY", 100_000, price_today["EQ005"], "11:02", pb_qty=10_000)
    pos_int["EQ005"]["quantity"] += 100_000
    pos_pb["EQ005"]["quantity"] += 10_000
    plant("POSITION", "EQ005", "BOOKING_ERROR_QUANTITY", "internal", True,
          "Booked 100,000 against an executed 10,000 on the same order (extra zero)")

    # 8. Unexplained quantity difference
    pos_pb["EQ006"]["quantity"] -= 1_375
    plant("POSITION", "EQ006", "UNEXPLAINED", "unknown", True,
          "1,375 share difference with no trade, corporate action or transfer to explain it")

    # 9. Accrued interest method: prime broker used ACT/360 on BD003
    plant("POSITION", "BD003", "ACCRUED_INTEREST_METHOD", "pb", False,
          "Prime broker accrued on ACT/360; the bond is 30/360")

    # Cash
    div_shares = pos_int["EQ017"]["quantity"]
    div_rate = 0.85
    div_amt = r2(div_shares * div_rate * (1 - 0.26375))  # net of German withholding
    ca.append({"ca_id": "CA-902", "security_id": "EQ017", "ca_type": "CASH_DIVIDEND", "ex_date": "2026-12-10",
               "pay_date": AS_OF.isoformat(), "ratio": "", "amount_per_share": div_rate, "currency": "EUR",
               "description": "Final dividend EUR 0.85, 26.375% withholding"})
    ca.append({"ca_id": "CA-903", "security_id": "EQ012", "ca_type": "CASH_DIVIDEND", "ex_date": "2026-12-01",
               "pay_date": "2026-12-12", "ratio": "", "amount_per_share": 0.42, "currency": "USD",
               "description": "Quarterly dividend USD 0.42 (paid and booked)"})
    fee_amt = -r2(rng.uniform(70_000, 90_000))

    cash_open = {"USD": 182_450_120.55, "EUR": 41_220_870.10, "GBP": 18_904_332.75, "JPY": 2_150_400_000}
    cash_int, cash_pb = [], []
    act_id = [100]

    def cash(ccy, typ, amt, desc, sid="", internal=True, pb=True):
        act_id[0] += 1
        row = {"value_date": AS_OF.isoformat(), "currency": ccy, "activity_type": typ, "amount": amt,
               "security_id": sid, "description": desc}
        if internal:
            cash_int.append({"entry_id": f"GL-{act_id[0]}", **row})
        if pb:
            cash_pb.append({"pb_entry_id": f"HPC-{act_id[0] + 9000}", **row})

    cash("USD", "INTEREST", r2(182_450_120.55 * 0.043 / 360), "Credit interest on USD balance")
    cash("GBP", "TRADE_SETTLEMENT", -2_104_550.00, "Settlement of 12-12 purchase")
    cash("EUR", "DIVIDEND", div_amt, "SOLR final dividend, net", "EQ017", internal=False)
    cash("USD", "STOCK_LOAN_FEE", fee_amt, "Stock borrow fees, November", internal=False)
    plant("CASH", "EUR", "DIVIDEND_NOT_BOOKED", "internal", True,
          "SOLR dividend paid today by the prime broker, still a receivable in our books")
    plant("CASH", "USD", "FEE_NOT_BOOKED", "internal", True,
          "November stock borrow fee charged by the prime broker, not yet booked or accrued")
    plant("CASH", "JPY", "FX_RATE_DIFFERENCE", "pb", False,
          "Yen cash valued at the prime broker's USDJPY 151.20; local balance agrees")
    receivables = [{"receivable_id": "REC-311", "as_of": AS_OF.isoformat(), "account": ACCOUNT,
                    "receivable_type": "DIVIDEND", "security_id": "EQ017", "currency": "EUR",
                    "amount_local": div_amt, "fx_rate": round(FX["EUR"], 8), "amount_base": r2(div_amt * FX["EUR"]),
                    "recognised_on": "2026-12-10", "expected_settlement": AS_OF.isoformat()}]

    bal_int = {c: cash_open[c] + sum(e["amount"] for e in cash_int if e["currency"] == c) for c in cash_open}
    bal_pb = {c: cash_open[c] + sum(e["amount"] for e in cash_pb if e["currency"] == c) for c in cash_open}

    # Position files
    def accrued(sid, method):
        b = next(x for x in BONDS if x[0] == sid)
        face, cpn = pos_int[sid]["quantity"], b[4] / 100
        lcd = date.fromisoformat(b[6])
        if method == "30/360":
            days = (AS_OF.year - lcd.year) * 360 + (AS_OF.month - lcd.month) * 30 + (min(AS_OF.day, 30) - min(lcd.day, 30))
        else:
            days = (AS_OF - lcd).days
        return face * cpn * days / 360

    sec_ccy = {s["security_id"]: s["currency"] for s in securities}
    bonds = {b[0] for b in BONDS}

    def rows(pos, fx, src, side):
        out = []
        for sid, p in pos.items():
            ccy = sec_ccy[sid]
            mult = 0.01 if sid in bonds else 1
            mv_local = p["quantity"] * p["price"] * mult
            acc_local = 0.0
            if sid in bonds:
                acc_local = accrued(sid, "ACT/360" if (side == "pb" and sid == "BD003") else "30/360")
            out.append({"as_of": AS_OF.isoformat(), "account": ACCOUNT, "security_id": sid,
                        "quantity": p["quantity"], "price": p["price"], "price_source": src, "currency": ccy,
                        "fx_rate": round(fx[ccy], 8), "mv_local": r2(mv_local), "mv_base": r2(mv_local * fx[ccy]),
                        "accrued_base": r2(acc_local * fx[ccy])})
        return out

    write(FUND / "securities.csv", securities)
    write(FUND / "prices_vendor.csv", prices)
    write(FUND / "fx_rates.csv", [
        {"rate_date": AS_OF.isoformat(), "currency": c, "usd_per_unit": round(FX[c], 8), "source": "WM/R 4pm"}
        for c in FX] + [
        {"rate_date": AS_OF.isoformat(), "currency": c, "usd_per_unit": round(PB_FX[c], 8), "source": "Harbor Prime EOD"}
        for c in PB_FX])
    write(FUND / "positions_internal.csv", rows(pos_int, FX, "VendorA", "internal"))
    write(FUND / "positions_pb.csv", rows(pos_pb, PB_FX, "Harbor Prime", "pb"))
    write(FUND / "trades_internal.csv", trades_int)
    write(FUND / "trades_pb.csv", trades_pb)
    write(FUND / "corporate_actions.csv", ca)
    write(FUND / "cash_activity_internal.csv", cash_int)
    write(FUND / "cash_activity_pb.csv", cash_pb)
    write(FUND / "cash_balances.csv", [
        {"as_of": AS_OF.isoformat(), "account": ACCOUNT, "currency": c, "source": s,
         "balance_local": r2(b[c]), "fx_rate": round((FX if s == "internal" else PB_FX)[c], 8),
         "balance_base": r2(b[c] * (FX if s == "internal" else PB_FX)[c])}
        for s, b in (("internal", bal_int), ("pb", bal_pb)) for c in cash_open])
    write(FUND / "fund_info.csv", [{"fund": "Northbeam Multi-Strategy Fund LP", "account": ACCOUNT,
                                    "base_currency": "USD", "as_of": AS_OF.isoformat(), "prior_day": PRIOR.isoformat(),
                                    "prime_broker": "Harbor Prime", "pb_cutoff": PB_CUTOFF,
                                    "materiality_bps": 0.5, "units_outstanding": 9_850_000}])
    write(FUND / "receivables_internal.csv", receivables)
    write(EVAL / "expected_breaks.csv", expected)
    print(f"Wrote {len(securities)} securities, {len(trades_int)} internal trades, {len(expected)} planted breaks")


def write(path: Path, rows: list[dict]):
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    main()
