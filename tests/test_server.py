import asyncio

from breaks import server


def test_mcp_server_lists_tools_without_decisions():
    names = {t.name for t in asyncio.run(server.mcp.list_tools())}
    assert {"list_breaks", "explain_break", "propose_resolution", "query_data"} <= names
    assert not any("decide" in n or "sign_off" in n for n in names)


def test_lab_mcp_server_has_no_promotion():
    from lab import server as lab_server
    names = {t.name for t in asyncio.run(lab_server.mcp.list_tools())}
    assert {"run_backtest", "register_hypothesis", "test_holdout", "save_note"} <= names
    assert not any("promot" in n or "decide" in n for n in names)
