"""Read access to the governed datasets: typed tables, read-only SQL with a row limit, and data quality checks.
Every result carries its lineage (the datasets it was built from), so an agent can cite its sources."""
from __future__ import annotations

import re
import sqlite3
from functools import lru_cache

import pandas as pd

from .catalog import DATA_ROOT, DATASETS

MAX_ROWS = 200


@lru_cache(maxsize=None)
def _load(name: str) -> pd.DataFrame:
    if name not in DATASETS:
        raise LookupError(f"No dataset {name!r}. Known: {', '.join(DATASETS)}")
    df = pd.read_csv(DATA_ROOT / DATASETS[name]["file"], keep_default_na=False, na_values=[""])
    return df


def table(name: str) -> pd.DataFrame:
    """A copy of a governed dataset as a DataFrame."""
    return _load(name).copy()


def records(name: str, **filters) -> list[dict]:
    """Rows of a dataset matching simple equality filters, as JSON-ready dicts (NaN becomes None)."""
    df = _load(name)
    for col, val in filters.items():
        if val is not None:
            df = df[df[col] == val]
    return _clean(df)


def _clean(df: pd.DataFrame) -> list[dict]:
    return [{k: (None if pd.isna(v) else (v.item() if hasattr(v, "item") else v)) for k, v in row.items()}
            for row in df.to_dict(orient="records")]


def reload() -> None:
    _load.cache_clear()
    _sql_db.cache_clear()


# ---- read-only SQL -------------------------------------------------------------------------------------------

_READ_OK = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION}


def _authorizer(action, *_):
    return sqlite3.SQLITE_OK if action in _READ_OK else sqlite3.SQLITE_DENY


@lru_cache(maxsize=1)
def _sql_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    for name in DATASETS:
        _load(name).to_sql(name, conn, index=False)
    conn.set_authorizer(_authorizer)
    return conn


def query(sql: str, limit: int = MAX_ROWS) -> dict:
    """Run one read-only SELECT over the governed datasets (table names are the dataset names).
    Writes, schema changes, attachments and multiple statements are refused; at most `limit` rows return."""
    text = sql.strip().rstrip(";")
    if ";" in text:
        raise ValueError("One statement at a time.")
    if not re.match(r"(?is)^\s*(select|with)\b", text):
        raise ValueError("Only SELECT queries are allowed.")
    limit = max(1, min(int(limit), MAX_ROWS))
    try:
        cur = _sql_db().execute(text)
    except sqlite3.DatabaseError as exc:
        raise ValueError(f"Query refused or invalid: {exc}") from exc
    cols = [c[0] for c in cur.description]
    rows = cur.fetchmany(limit + 1)
    used = sorted(n for n in DATASETS if re.search(rf"\b{n}\b", text))
    return {"columns": cols, "rows": [dict(zip(cols, r)) for r in rows[:limit]],
            "truncated": len(rows) > limit, "lineage": used}


# ---- data quality ---------------------------------------------------------------------------------------------

def quality_checks() -> list[dict]:
    """Key uniqueness, required keys present, and freshness (as-of dates match the fund's valuation date)."""
    as_of = str(_load("fund_info").iloc[0]["as_of"])
    out = []
    for name, meta in DATASETS.items():
        df = _load(name)
        keys = meta["keys"]
        dupes = int(df.duplicated(subset=keys).sum())
        nulls = int(df[keys].isna().any(axis=1).sum())
        out.append({"dataset": name, "check": "unique keys", "passed": dupes == 0,
                    "detail": f"{dupes} duplicate keys on {keys}"})
        out.append({"dataset": name, "check": "keys present", "passed": nulls == 0,
                    "detail": f"{nulls} rows missing a key"})
        date_col = next((c for c in ("as_of", "value_date", "trade_date", "rate_date") if c in df.columns), None)
        if date_col:
            stale = int((df[date_col].astype(str) != as_of).sum())
            out.append({"dataset": name, "check": f"fresh ({date_col} = {as_of})", "passed": stale == 0,
                        "detail": f"{stale} rows not dated {as_of}"})
    return out
