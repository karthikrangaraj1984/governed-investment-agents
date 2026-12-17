import pytest
from streamlit.testing.v1 import AppTest



@pytest.mark.parametrize("page", ["Morning summary", "Investigate", "Review", "NAV sign-off", "Data catalog",
                                  "Audit trail"])
def test_page_renders(page, conn):
    at = AppTest.from_file("../app.py", default_timeout=60)
    at.session_state["page"] = page
    at.run()
    assert not at.exception


def test_rules_engine_proposals_reach_review(conn):
    at = AppTest.from_file("../app.py", default_timeout=60)
    at.session_state["page"] = "Review"
    at.run()
    at.button[0].click().run()
    assert not at.exception
    assert len(at.expander) == 6


@pytest.mark.parametrize("page", ["Overview", "Backtest", "Hypotheses", "Notes", "Data catalog", "Audit trail"])
def test_lab_page_renders(page, lab_conn):
    at = AppTest.from_file("../lab_app.py", default_timeout=120)
    at.session_state["page"] = page
    at.run()
    assert not at.exception
