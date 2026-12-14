"""Servidor MCP "reunioes" (stdio): deixa o Claude Desktop ou o Claude Code ler as reuniões salvas.

Só leitura. Rodar com: python -m meet_notes.mcp_server (ou o comando meet-notes-mcp).
Num servidor stdio, nada pode ir para o stdout: o log vai para o stderr.
"""
from __future__ import annotations

import logging
from dataclasses import asdict
from pathlib import Path

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from meet_notes import library
from meet_notes.config import default_config_path, load_config_or_default

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)

INSTRUCTIONS = (
    "Reuniões gravadas pelo Anotador de reuniões do usuário. Cada reunião tem um id no formato "
    "'AAAA-MM-DD HHhMM - Título'. Use listar_reunioes para achar o id, depois ler_resumo ou "
    "ler_transcricao. Na transcrição, 'Você' é o usuário e 'Outros' são os demais participantes. "
    "Use buscar para encontrar um assunto em todas as reuniões."
)


def create_server(out_dir: Path) -> MCPServer:
    mcp = MCPServer("reunioes", instructions=INSTRUCTIONS)

    @mcp.tool(annotations=READ_ONLY)
    def listar_reunioes(limite: int = 20) -> list[dict]:
        """Lista as reuniões salvas, das mais recentes para as mais antigas, com id, data, título e se já têm resumo."""
        return [asdict(m) for m in library.list_meetings(out_dir, limite)]

    @mcp.tool(annotations=READ_ONLY)
    def ler_resumo(reuniao_id: str) -> str:
        """Devolve o resumo (Markdown) de uma reunião, pelo id de listar_reunioes."""
        try:
            return library.read_summary(out_dir, reuniao_id)
        except library.MeetingNotFound as e:
            raise ToolError(str(e)) from e

    @mcp.tool(annotations=READ_ONLY)
    def ler_transcricao(reuniao_id: str) -> str:
        """Devolve a transcrição completa de uma reunião, com horário e quem falou (Você/Outros)."""
        try:
            return library.read_transcript(out_dir, reuniao_id)
        except library.MeetingNotFound as e:
            raise ToolError(str(e)) from e

    @mcp.tool(annotations=READ_ONLY)
    def buscar(termo: str, limite: int = 50) -> list[dict]:
        """Procura um termo em todas as transcrições (sem diferenciar maiúsculas e acentos) e devolve as falas encontradas."""
        return library.search(out_dir, termo, limite)

    return mcp


def main() -> None:
    logging.basicConfig(level=logging.INFO)  # stderr
    config, error = load_config_or_default(default_config_path())
    if error:
        logging.getLogger(__name__).warning("config.toml inválido, usando os padrões: %s", error)
    create_server(config.output_dir).run(transport="stdio")


if __name__ == "__main__":
    main()
