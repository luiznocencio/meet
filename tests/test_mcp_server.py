import asyncio

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from meet_notes.mcp_server import create_server

ID = "2026-12-14 14h00 - Orçamento"


@pytest.fixture
def server(tmp_path):
    (tmp_path / f"{ID}.md").write_text("# Reunião: Orçamento\nresumo", encoding="utf-8")
    (tmp_path / f"{ID} - transcrição.md").write_text("[00:01] Outros: O orçamento é 50 mil.", encoding="utf-8")
    return create_server(tmp_path)


def _call(server, name, args):
    return asyncio.run(server.call_tool(name, args))


def test_exposes_four_read_only_tools(server):
    tools = asyncio.run(server.list_tools())
    assert sorted(t.name for t in tools) == ["buscar", "ler_resumo", "ler_transcricao", "listar_reunioes"]
    assert all(t.annotations.read_only_hint for t in tools)


def test_listar_reunioes(server):
    result = _call(server, "listar_reunioes", {})
    assert result.structured_content == {
        "result": [{"id": ID, "date": "14/12/2026 14h00", "title": "Orçamento", "has_summary": True}]
    }


def test_ler_resumo_e_transcricao(server):
    assert _call(server, "ler_resumo", {"reuniao_id": ID}).content[0].text == "# Reunião: Orçamento\nresumo"
    assert "50 mil" in _call(server, "ler_transcricao", {"reuniao_id": ID}).content[0].text


def test_unknown_meeting_is_a_tool_error(server):
    with pytest.raises(ToolError, match="não encontrada"):
        _call(server, "ler_resumo", {"reuniao_id": "x"})


def test_buscar(server):
    result = _call(server, "buscar", {"termo": "ORCAMENTO"})
    assert result.structured_content == {
        "result": [{"reuniao_id": ID, "fala": "[00:01] Outros: O orçamento é 50 mil."}]
    }
