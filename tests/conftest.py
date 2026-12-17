import pytest

from breaks import cases


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(cases.config, "DB_PATH", tmp_path / "breaks.sqlite")
    c = cases.connect()
    yield c
    c.close()


@pytest.fixture
def lab_conn(tmp_path, monkeypatch):
    from lab import protocol
    monkeypatch.setattr(protocol.config, "DB_PATH", tmp_path / "lab.sqlite")
    c = protocol.connect()
    yield c
    c.close()
