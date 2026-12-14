"""Gera o resumo chamando o Claude Code instalado no PC (`claude -p`), só com texto."""
from __future__ import annotations

import json
import logging
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from meet_notes.models import Summary

log = logging.getLogger(__name__)

RETRY_DELAYS_S = (5, 20, 60)
CLAUDE_TIMEOUT_S = 600
EMPTY = "Nada registrado"
# Só ASCII: no Windows o argumento pode passar pelo cmd.exe (instalação via npm).
INSTRUCTION = "Summarize the meeting transcript given on stdin, following the system prompt."
PROMPT_FILE = "prompt_sistema.txt"

SYSTEM_PROMPT = """\
Você é um assistente que lê a transcrição de uma reunião e extrai as informações \
importantes para o usuário, que participou como convidado.

A transcrição tem uma fala por linha, no formato "[MM:SS] Quem: texto":
- "Você" é o usuário.
- "Outros" são os demais participantes (não dá para saber qual deles falou).

Regras:
- Registre só o que foi dito. Nunca invente responsável, prazo, valor ou decisão.
- Quando o responsável ou o prazo de uma tarefa não forem ditos, use "não mencionado".
- Em "pediram_a_mim", coloque pedidos feitos ao usuário. Em "me_comprometi", \
coloque o que o usuário ("Você") disse que vai fazer.
- Em cada item com campo "minuto", use o minuto aproximado da fala, no formato MM:SS \
(ou HH:MM:SS), copiado da transcrição.
- Listas sem conteúdo ficam vazias.
- Escreva tudo em português do Brasil, mesmo que haja trechos em outro idioma.
- "titulo_sugerido": até 8 palavras, descrevendo o assunto principal.
- "resumo_geral": 3 a 6 frases sobre os principais assuntos.
- "citados": todos os números, valores, datas, prazos e nomes de pessoas ou empresas \
mencionados, cada um com um contexto curto (ex.: "R$ 50 mil: orçamento do evento")."""

_ITEM = {
    "type": "object",
    "properties": {"texto": {"type": "string"}, "minuto": {"type": "string"}},
    "required": ["texto", "minuto"],
    "additionalProperties": False,
}
_ITEMS = {"type": "array", "items": _ITEM}

SCHEMA = {
    "type": "object",
    "properties": {
        "titulo_sugerido": {"type": "string"},
        "resumo_geral": {"type": "string"},
        "decisoes": _ITEMS,
        "tarefas": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "tarefa": {"type": "string"},
                    "responsavel": {"type": "string"},
                    "prazo": {"type": "string"},
                    "minuto": {"type": "string"},
                },
                "required": ["tarefa", "responsavel", "prazo", "minuto"],
                "additionalProperties": False,
            },
        },
        "pediram_a_mim": _ITEMS,
        "me_comprometi": _ITEMS,
        "pendencias": _ITEMS,
        "citados": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "titulo_sugerido", "resumo_geral", "decisoes", "tarefas",
        "pediram_a_mim", "me_comprometi", "pendencias", "citados",
    ],
    "additionalProperties": False,
}


class SummaryError(Exception):
    """O resumo não pôde ser gerado. A transcrição continua válida."""


class _TemporaryError(Exception):
    """Falha que pode passar sozinha (rede, limite de uso, resposta inválida)."""


def build_user_message(transcript_text: str) -> str:
    return f"<transcricao>\n{transcript_text}\n</transcricao>"


def validate(data: object) -> dict:
    if not isinstance(data, dict):
        raise ValueError("resposta não é um objeto JSON")
    missing = [k for k in SCHEMA["required"] if k not in data]
    if missing:
        raise ValueError(f"campos ausentes: {missing}")
    for key in ("decisoes", "tarefas", "pediram_a_mim", "me_comprometi", "pendencias", "citados"):
        if not isinstance(data[key], list):
            raise ValueError(f"campo {key} não é lista")
    return data


def _cell(text: str) -> str:
    return text.replace("|", "/").replace("\n", " ").strip()


def _items(items: list[dict]) -> list[str]:
    return [f"- {i['texto']} (~{i['minuto']})" for i in items] or [f"- {EMPTY}"]


def render_sections(data: dict) -> str:
    lines = ["## Resumo geral", data["resumo_geral"].strip() or EMPTY, "", "## Decisões"]
    lines += _items(data["decisoes"])
    lines += ["", "## Tarefas e próximos passos"]
    if data["tarefas"]:
        lines += ["| Tarefa | Responsável | Prazo |", "|---|---|---|"]
        lines += [
            f"| {_cell(t['tarefa'])} (~{t['minuto']}) | {_cell(t['responsavel'])} | {_cell(t['prazo'])} |"
            for t in data["tarefas"]
        ]
    else:
        lines.append(EMPTY)
    lines += ["", "## O que é comigo"]
    for label, key in (("Pediram a mim", "pediram_a_mim"), ("Eu me comprometi a", "me_comprometi")):
        items = data[key]
        if items:
            lines.append(f"- **{label}:**")
            lines += [f"  - {i['texto']} (~{i['minuto']})" for i in items]
        else:
            lines.append(f"- **{label}:** {EMPTY}")
    lines += ["", "## Pendências, dúvidas e riscos"]
    lines += _items(data["pendencias"])
    lines += ["", "## Números, datas, valores e nomes citados"]
    lines += [f"- {c}" for c in data["citados"]] or [f"- {EMPTY}"]
    return "\n".join(lines)


def build_command(exe: str, model: str, prompt_file: Path) -> list[str]:
    return [
        exe, "-p", INSTRUCTION,
        "--output-format", "json",
        "--json-schema", json.dumps(SCHEMA, separators=(",", ":")),
        "--tools", "",                  # sem ferramentas: só lê o texto e responde
        "--strict-mcp-config",          # não carrega os servidores MCP do usuário (inclusive o de reuniões)
        "--disallowedTools", "mcp__*",  # e, por garantia, bloqueia qualquer ferramenta MCP
        "--no-session-persistence",
        "--model", model,
        "--system-prompt-file", str(prompt_file),
    ]


class ClaudeCodeSummarizer:
    def __init__(
        self,
        model: str,
        work_dir: Path,
        run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
        which: Callable[[str], str | None] = shutil.which,
        sleep: Callable[[float], None] = time.sleep,
        delays: Sequence[float] = RETRY_DELAYS_S,
    ) -> None:
        self._model = model
        self._work_dir = work_dir  # pasta vazia: nada de CLAUDE.md, hooks ou .mcp.json de projetos
        self._run = run
        self._which = which
        self._sleep = sleep
        self._delays = list(delays)

    def is_available(self) -> bool:
        return self._which("claude") is not None

    def summarize(self, transcript_text: str) -> Summary:
        """Uma chamada inicial e até len(delays) retentativas para falhas temporárias."""
        exe = self._which("claude")
        if exe is None:
            raise SummaryError("Claude Code não encontrado. Instale e faça login (veja o README).")
        self._work_dir.mkdir(parents=True, exist_ok=True)
        prompt_file = self._work_dir / PROMPT_FILE
        prompt_file.write_text(SYSTEM_PROMPT, encoding="utf-8")
        command = build_command(exe, self._model, prompt_file)

        last_error: Exception | None = None
        for attempt, delay in enumerate([0, *self._delays]):
            if delay:
                log.info("Retentando resumo em %ss (tentativa %d)", delay, attempt + 1)
                self._sleep(delay)
            try:
                return self._call(command, transcript_text)
            except _TemporaryError as e:
                log.warning("Falha temporária no resumo: %s", e)
                last_error = e
        raise SummaryError(f"Falha ao gerar o resumo após várias tentativas: {last_error}") from last_error

    def _call(self, command: list[str], transcript_text: str) -> Summary:
        try:
            proc = self._run(
                command,
                input=build_user_message(transcript_text),
                capture_output=True,
                text=True,
                encoding="utf-8",
                cwd=self._work_dir,
                timeout=CLAUDE_TIMEOUT_S,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            )
        except subprocess.TimeoutExpired as e:
            raise _TemporaryError("o Claude Code demorou demais para responder") from e
        try:
            data = json.loads(proc.stdout)
        except ValueError as e:
            raise _TemporaryError(f"saída inesperada do Claude Code (código {proc.returncode}): {proc.stderr.strip()[:300]}") from e
        if not isinstance(data, dict):
            raise _TemporaryError(f"saída inesperada do Claude Code (código {proc.returncode})")
        if proc.returncode != 0 or data.get("is_error"):
            raise _TemporaryError(str(data.get("result", "erro desconhecido"))[:300])
        output = data.get("structured_output")
        if output is None:
            raise SummaryError("O Claude não devolveu o resumo estruturado (pode ter recusado).")
        try:
            output = validate(output)
            return Summary(title=str(output["titulo_sugerido"]).strip(), markdown=render_sections(output))
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            raise _TemporaryError(f"resumo fora do formato: {e!r}") from e
