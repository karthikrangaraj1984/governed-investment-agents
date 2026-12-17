import pytest

import govdata
from govdata.catalog import DATA_ROOT


def test_every_dataset_has_a_file_owner_and_column_definitions():
    for name, meta in govdata.DATASETS.items():
        assert (DATA_ROOT / meta["file"]).exists(), name
        df = govdata.table(name)
        assert set(df.columns) == set(meta["columns"]), f"{name}: columns and definitions differ"
        assert meta["owner"] and meta["source_system"]


def test_quality_checks_pass():
    assert all(c["passed"] for c in govdata.quality_checks())


@pytest.mark.parametrize("sql", [
    "DELETE FROM securities", "DROP TABLE securities", "UPDATE securities SET name='x'",
    "SELECT 1; DROP TABLE securities", "PRAGMA table_info(securities)", "ATTACH DATABASE 'x.db' AS x",
    "INSERT INTO securities (security_id) VALUES ('Z')",
])
def test_sql_is_read_only(sql):
    with pytest.raises(ValueError):
        govdata.query(sql)


def test_sql_select_returns_rows_lineage_and_limit():
    res = govdata.query("SELECT p.security_id, s.ticker FROM positions_pb p JOIN securities s USING (security_id)",
                        limit=5)
    assert len(res["rows"]) == 5 and res["truncated"]
    assert res["lineage"] == ["positions_pb", "securities"]


def test_metric_definitions():
    assert "offsetting settlement payable" in govdata.get_metric("break_value")["definition"]
    with pytest.raises(LookupError):
        govdata.get_metric("alpha")
