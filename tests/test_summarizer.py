import json
import subprocess

import pytest

from meet_notes.summarizer import (
    INSTRUCTION,
    PROMPT_FILE,
    SCHEMA,
    SYSTEM_PROMPT,
    ClaudeCodeSummarizer,
    SummaryError,
    build_command,
    build_user_message,
    render_sections,
    validate,
)

FULL = {
    "titulo_sugerido": "Planejamento do Q1",
    "resumo_geral": "Discutimos metas do Q1.",
    "decisoes": [{"texto": "Lançar em março", "minuto": "05:10"}],
    "tarefas": [
        {"tarefa": "Enviar proposta", "responsavel": "Você", "prazo": "sexta", "minuto": "12:00"},
        {"tarefa": "Revisar | contrato", "responsavel": "não mencionado", "prazo": "não mencionado", "minuto": "20:30"},
    ],
    "pediram_a_mim": [{"texto": "Enviar proposta", "minuto": "12:00"}],
    "me_comprometi": [],
    "pendencias": [{"texto": "Orçamento não aprovado", "minuto": "30:00"}],
    "citados": ["R$ 50 mil", "Ana (financeiro)"],
}
EMPTY = {k: ([] if isinstance(v, list) else "") for k, v in FULL.items()}


def _ok(output=FULL):
    return json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "", "structured_output": output})


def _error(message="Claude usage limit reached"):
    return json.dumps({"type": "result", "subtype": "success", "is_error": True, "result": message})


class FakeRun:
    """Imita subprocess.run devolvendo itens de uma fila: (stdout, returncode) ou uma exceção."""

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def __call__(self, command, **kwargs):
        self.calls.append((command, kwargs))
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        stdout, code = outcome if isinstance(outcome, tuple) else (outcome, 0)
        return subprocess.CompletedProcess(command, code, stdout=stdout, stderr="")


def _summarizer(tmp_path, run, which=lambda name: "C:/bin/claude.exe", sleeps=None):
    return ClaudeCodeSummarizer(
        "opus", tmp_path / "claude-cwd", run=run, which=which,
        sleep=(sleeps.append if sleeps is not None else lambda s: None),
    )


def test_render_full_sections():
    md = render_sections(FULL)
    assert md.startswith("## Resumo geral\nDiscutimos metas do Q1.\n\n## Decisões\n- Lançar em março (~05:10)")
    assert "| Enviar proposta (~12:00) | Você | sexta |" in md
    assert "| Revisar / contrato (~20:30) | não mencionado | não mencionado |" in md
    assert "- **Pediram a mim:**\n  - Enviar proposta (~12:00)" in md
    assert "- **Eu me comprometi a:** Nada registrado" in md
    assert "## Pendências, dúvidas e riscos\n- Orçamento não aprovado (~30:00)" in md
    assert md.endswith("## Números, datas, valores e nomes citados\n- R$ 50 mil\n- Ana (financeiro)")


def test_render_empty_sections():
    assert render_sections(EMPTY).count("Nada registrado") == 7


def test_validate_rejects_missing_keys():
    with pytest.raises(ValueError):
        validate({"titulo_sugerido": "x"})


def test_build_user_message_wraps_transcript():
    assert build_user_message("[00:01] Outros: Oi") == "<transcricao>\n[00:01] Outros: Oi\n</transcricao>"


def test_build_command_disables_tools_and_mcp(tmp_path):
    cmd = build_command("claude.exe", "opus", tmp_path / "p.txt")
    assert cmd[:3] == ["claude.exe", "-p", INSTRUCTION]
    assert INSTRUCTION.isascii()
    assert cmd[cmd.index("--tools") + 1] == ""
    assert cmd[cmd.index("--disallowedTools") + 1] == "mcp__*"
    assert "--strict-mcp-config" in cmd and "--mcp-config" not in cmd
    assert cmd[cmd.index("--model") + 1] == "opus"
    assert json.loads(cmd[cmd.index("--json-schema") + 1]) == SCHEMA
    assert "--no-session-persistence" in cmd
    assert cmd[cmd.index("--system-prompt-file") + 1] == str(tmp_path / "p.txt")


def test_summarize_success(tmp_path):
    run = FakeRun(_ok())
    summary = _summarizer(tmp_path, run).summarize("[00:01] Outros: Oi")
    assert summary.title == "Planejamento do Q1"
    assert "## Decisões" in summary.markdown
    command, kwargs = run.calls[0]
    assert command[0] == "C:/bin/claude.exe"
    assert kwargs["input"] == "<transcricao>\n[00:01] Outros: Oi\n</transcricao>"
    assert kwargs["cwd"] == tmp_path / "claude-cwd"
    assert kwargs["encoding"] == "utf-8"
    assert (tmp_path / "claude-cwd" / PROMPT_FILE).read_text(encoding="utf-8") == SYSTEM_PROMPT


def test_retries_temporary_failures_then_succeeds(tmp_path):
    sleeps = []
    run = FakeRun(_error(), ("não é json", 1), subprocess.TimeoutExpired("claude", 600), _ok())
    summary = _summarizer(tmp_path, run, sleeps=sleeps).summarize("t")
    assert summary.title == "Planejamento do Q1"
    assert sleeps == [5, 20, 60]


def test_gives_up_after_all_retries(tmp_path):
    sleeps = []
    run = FakeRun(*[_error() for _ in range(4)])
    with pytest.raises(SummaryError, match="usage limit"):
        _summarizer(tmp_path, run, sleeps=sleeps).summarize("t")
    assert sleeps == [5, 20, 60]
    assert len(run.calls) == 4


def test_invalid_structured_output_is_retried(tmp_path):
    run = FakeRun(_ok({"titulo_sugerido": "x"}), _ok())
    assert _summarizer(tmp_path, run).summarize("t").title == "Planejamento do Q1"


def test_malformed_items_and_non_object_output_are_retried(tmp_path):
    bad_item = dict(FULL, decisoes=[{"texto": "sem minuto"}])
    run = FakeRun(_ok(bad_item), ("null", 0), _ok())
    assert _summarizer(tmp_path, run).summarize("t").title == "Planejamento do Q1"
    assert len(run.calls) == 3


def test_missing_structured_output_fails_immediately(tmp_path):
    run = FakeRun(json.dumps({"is_error": False, "result": "Não posso ajudar com isso."}))
    with pytest.raises(SummaryError, match="estruturado"):
        _summarizer(tmp_path, run).summarize("t")
    assert len(run.calls) == 1


def test_claude_not_installed(tmp_path):
    run = FakeRun()
    summarizer = _summarizer(tmp_path, run, which=lambda name: None)
    assert summarizer.is_available() is False
    with pytest.raises(SummaryError, match="não encontrado"):
        summarizer.summarize("t")
    assert run.calls == []
