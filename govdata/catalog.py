"""The governed catalog: every dataset an agent may read, with its owner, source, grain, keys and column
definitions, plus the business metrics built on them. Agents read data only through this catalog, so every
answer can say where its numbers came from and what they mean."""
from __future__ import annotations

from pathlib import Path

DATA_ROOT = Path(__file__).resolve().parents[1] / "data"

DATASETS: dict[str, dict] = {
    "fund_info": {
        "file": "fund/fund_info.csv", "domain": "Fund", "owner": "Fund Accounting",
        "source_system": "Fund master", "grain": "one row per fund account", "keys": ["account"],
        "description": "Fund reference data: base currency, as-of date, prime broker, cut-off and materiality.",
        "columns": {"fund": "Legal name of the fund", "account": "Fund account code",
                    "base_currency": "Currency NAV is reported in", "as_of": "Valuation date",
                    "prior_day": "Previous business day", "prime_broker": "Prime broker and custodian",
                    "pb_cutoff": "Time after which the prime broker reports trades on the next statement",
                    "materiality_bps": "NAV difference, in basis points of NAV, at or above which a break is material",
                    "units_outstanding": "Fund units in issue, for NAV per unit"},
    },
    "securities": {
        "file": "fund/securities.csv", "domain": "Reference", "owner": "Reference Data",
        "source_system": "Security master", "grain": "one row per security", "keys": ["security_id"],
        "description": "Security master: identifiers, asset class, currency, and bond terms.",
        "columns": {"security_id": "Internal security id", "ticker": "Ticker", "name": "Issuer name",
                    "asset_class": "Equity or Bond", "currency": "Trading currency", "country": "Country of risk",
                    "sector": "Sector", "coupon_pct": "Bond coupon, % per year", "maturity": "Bond maturity date",
                    "last_coupon_date": "Most recent coupon date", "day_count": "Bond accrual convention"},
    },
    "prices_vendor": {
        "file": "fund/prices_vendor.csv", "domain": "Reference", "owner": "Pricing",
        "source_system": "VendorA end-of-day prices", "grain": "one row per security per date",
        "keys": ["security_id", "price_date"],
        "description": "Official closing prices from the fund's primary pricing vendor, today and the prior day.",
        "columns": {"security_id": "Security", "price_date": "Price date", "close": "Closing price (bonds: per 100 face)",
                    "vendor": "Pricing vendor"},
    },
    "fx_rates": {
        "file": "fund/fx_rates.csv", "domain": "Reference", "owner": "Pricing",
        "source_system": "WM/R 4pm fix and prime broker EOD rates", "grain": "one row per currency per source",
        "keys": ["currency", "source"],
        "description": "FX rates as USD per unit of local currency. WM/R 4pm is the fund's policy rate.",
        "columns": {"rate_date": "Date", "currency": "Currency", "usd_per_unit": "USD per 1 unit of currency",
                    "source": "Rate source"},
    },
    "positions_internal": {
        "file": "fund/positions_internal.csv", "domain": "Fund", "owner": "Fund Accounting",
        "source_system": "Internal books (accounting system)", "grain": "one row per security", "keys": ["security_id"],
        "description": "The fund's own end-of-day positions and valuations: the book of record for NAV.",
        "columns": {"as_of": "Valuation date", "account": "Fund account", "security_id": "Security",
                    "quantity": "Shares, or face amount for bonds; negative is short", "price": "Price used",
                    "price_source": "Where the price came from", "currency": "Local currency",
                    "fx_rate": "USD per unit of local currency used", "mv_local": "Market value in local currency",
                    "mv_base": "Market value in USD", "accrued_base": "Accrued interest in USD (bonds)"},
    },
    "positions_pb": {
        "file": "fund/positions_pb.csv", "domain": "Fund", "owner": "Prime broker (external)",
        "source_system": "Harbor Prime end-of-day statement", "grain": "one row per security", "keys": ["security_id"],
        "description": "The prime broker's end-of-day positions and valuations for the same account.",
        "columns": {"as_of": "Statement date", "account": "Fund account", "security_id": "Security",
                    "quantity": "Shares or face amount", "price": "Price the prime broker used",
                    "price_source": "Price source", "currency": "Local currency", "fx_rate": "USD per unit used",
                    "mv_local": "Market value in local currency", "mv_base": "Market value in USD",
                    "accrued_base": "Accrued interest in USD"},
    },
    "trades_internal": {
        "file": "fund/trades_internal.csv", "domain": "Fund", "owner": "Middle Office",
        "source_system": "Order management system", "grain": "one row per booked trade", "keys": ["trade_id"],
        "description": "Trades booked in the fund's own systems today, with booking time.",
        "columns": {"trade_id": "Internal trade id", "order_id": "Order id shared with the broker",
                    "trade_date": "Trade date", "settle_date": "Settlement date", "security_id": "Security",
                    "side": "BUY or SELL", "price": "Execution price", "broker": "Executing broker",
                    "quantity": "Quantity booked", "booked_at": "Local time the trade was booked"},
    },
    "trades_pb": {
        "file": "fund/trades_pb.csv", "domain": "Fund", "owner": "Prime broker (external)",
        "source_system": "Harbor Prime trade file", "grain": "one row per reported trade", "keys": ["pb_trade_id"],
        "description": "Trades the prime broker received for the account today.",
        "columns": {"pb_trade_id": "Prime broker trade id", "order_id": "Order id", "trade_date": "Trade date",
                    "settle_date": "Settlement date", "security_id": "Security", "side": "BUY or SELL",
                    "price": "Execution price", "broker": "Executing broker", "quantity": "Quantity received",
                    "reported_at": "Time received by the prime broker"},
    },
    "corporate_actions": {
        "file": "fund/corporate_actions.csv", "domain": "Reference", "owner": "Corporate Actions",
        "source_system": "Corporate actions feed", "grain": "one row per event", "keys": ["ca_id"],
        "description": "Splits and dividends affecting held securities.",
        "columns": {"ca_id": "Event id", "security_id": "Security", "ca_type": "SPLIT or CASH_DIVIDEND",
                    "ex_date": "Ex date (splits: effective date)", "pay_date": "Payment date",
                    "ratio": "Split ratio (new shares per old)", "amount_per_share": "Dividend per share",
                    "currency": "Currency", "description": "Event description"},
    },
    "cash_activity_internal": {
        "file": "fund/cash_activity_internal.csv", "domain": "Fund", "owner": "Fund Accounting",
        "source_system": "General ledger", "grain": "one row per cash entry", "keys": ["entry_id"],
        "description": "Today's cash entries in the fund's books.",
        "columns": {"entry_id": "Ledger entry id", "value_date": "Value date", "currency": "Currency",
                    "activity_type": "Entry type", "amount": "Amount in local currency (+ in, - out)",
                    "security_id": "Related security, if any", "description": "Narrative"},
    },
    "cash_activity_pb": {
        "file": "fund/cash_activity_pb.csv", "domain": "Fund", "owner": "Prime broker (external)",
        "source_system": "Harbor Prime cash statement", "grain": "one row per cash movement", "keys": ["pb_entry_id"],
        "description": "Today's cash movements on the prime broker statement.",
        "columns": {"pb_entry_id": "Prime broker entry id", "value_date": "Value date", "currency": "Currency",
                    "activity_type": "Movement type", "amount": "Amount in local currency",
                    "security_id": "Related security, if any", "description": "Narrative"},
    },
    "cash_balances": {
        "file": "fund/cash_balances.csv", "domain": "Fund", "owner": "Fund Accounting",
        "source_system": "General ledger and Harbor Prime statement", "grain": "one row per currency per source",
        "keys": ["currency", "source"],
        "description": "End-of-day cash balances by currency, from our books ('internal') and the prime broker ('pb').",
        "columns": {"as_of": "Date", "account": "Fund account", "currency": "Currency",
                    "source": "internal or pb", "balance_local": "Balance in local currency",
                    "fx_rate": "USD per unit used", "balance_base": "Balance in USD"},
    },
    "receivables_internal": {
        "file": "fund/receivables_internal.csv", "domain": "Fund", "owner": "Fund Accounting",
        "source_system": "General ledger", "grain": "one row per open receivable", "keys": ["receivable_id"],
        "description": "Open receivables in the fund's books (for example dividends recognised on ex-date).",
        "columns": {"receivable_id": "Receivable id", "as_of": "Date", "account": "Fund account",
                    "receivable_type": "Type", "security_id": "Related security", "currency": "Currency",
                    "amount_local": "Amount in local currency", "fx_rate": "USD per unit",
                    "amount_base": "Amount in USD", "recognised_on": "Date recognised",
                    "expected_settlement": "Date cash is expected"},
    },
}

METRICS: dict[str, dict] = {
    "nav": {"name": "Net asset value (NAV)", "unit": "USD", "owner": "Fund Accounting",
            "definition": "Market value of all positions plus accrued interest, cash and open receivables, in USD.",
            "formula": "sum(positions.mv_base + positions.accrued_base) + sum(cash_balances.balance_base) "
                       "+ sum(receivables.amount_base)",
            "sources": ["positions_internal", "cash_balances", "receivables_internal"]},
    "nav_per_unit": {"name": "NAV per unit", "unit": "USD", "owner": "Fund Accounting",
                     "definition": "NAV divided by units outstanding.", "formula": "nav / fund_info.units_outstanding",
                     "sources": ["fund_info"]},
    "break": {"name": "Reconciliation break", "unit": "-", "owner": "Fund Operations",
              "definition": "A position or cash line where our books and the prime broker differ by more than "
                            "tolerance: any quantity difference; a price difference over 0.05% (bonds) or 0.01% "
                            "(equities); market value over USD 1,000; accrued interest over USD 50; cash over USD 1.",
              "formula": "internal - prime broker, per security (positions) or per currency (cash)",
              "sources": ["positions_internal", "positions_pb", "cash_balances"]},
    "break_value": {"name": "Break value", "unit": "USD and bps of NAV", "owner": "Fund Operations",
                    "definition": "Our value of the line minus the prime broker's (market value plus accrued, or "
                                  "cash), in USD and in basis points of our NAV. It sizes the break; it is not the "
                                  "NAV error. A buy booked with the wrong quantity, for example, also books an "
                                  "offsetting settlement payable, so the NAV error is much smaller than the break value.",
                    "formula": "(internal.mv_base + internal.accrued_base) - (pb.mv_base + pb.accrued_base)",
                    "sources": ["positions_internal", "positions_pb", "cash_balances"]},
    "materiality": {"name": "Materiality", "unit": "bps of NAV", "owner": "Fund Accounting",
                    "definition": "A break is material when its absolute break value is at or above "
                                  "fund_info.materiality_bps basis points of NAV.",
                    "formula": "abs(break_value) / nav * 10,000 >= materiality_bps", "sources": ["fund_info"]},
}


def list_datasets() -> list[dict]:
    return [{"dataset": k, "domain": v["domain"], "owner": v["owner"], "source_system": v["source_system"],
             "description": v["description"]} for k, v in DATASETS.items()]


def describe_dataset(name: str) -> dict:
    if name not in DATASETS:
        raise LookupError(f"No dataset {name!r}. Known: {', '.join(DATASETS)}")
    d = DATASETS[name]
    return {"dataset": name, **{k: v for k, v in d.items() if k != "file"}}


def get_metric(name: str) -> dict:
    key = name.lower().replace(" ", "_")
    if key not in METRICS:
        raise LookupError(f"No metric {name!r}. Known: {', '.join(METRICS)}")
    return {"metric": key, **METRICS[key]}
