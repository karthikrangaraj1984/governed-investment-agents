import asyncio

from breaks import server


def test_mcp_server_lists_tools_without_decisions():
    names = {t.name for t in asyncio.run(server.mcp.list_tools())}
    assert {"list_breaks", "explain_break", "propose_resolution", "query_data"} <= names
    assert not any("decide" in n or "sign_off" in n for n in names)
