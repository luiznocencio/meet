# Anotador de reuniões (meet-notes): plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** App para Windows que grava uma reunião (som do PC + microfone em trilhas separadas), transcreve localmente com faster-whisper na GPU, gera um resumo em Markdown com o Claude Code do próprio PC (`claude -p`, usando a assinatura do usuário) e expõe as reuniões salvas a um servidor MCP só de leitura.

**Architecture:** Pacote Python `meet_notes` em `src/`, com um módulo por responsabilidade. A lógica (gravação com backend injetável, junção das trilhas, resumo via subprocesso, pipeline, controlador, leitura das reuniões e servidor MCP) é testável em qualquer SO com dublês. Só três módulos dependem do Windows (`audio_backend_win.py`, `windows_ui.py`, `__main__.py`) e eles são importados apenas na inicialização do app.

**Tech Stack:** Python 3.12, faster-whisper (CTranslate2/CUDA), Claude Code CLI (`claude -p`), SDK MCP para Python (`mcp` 2.x, `MCPServer`), soundcard (WASAPI), soxr, numpy, pystray, keyboard, win11toast, tkinter, pytest.

**Spec:** `docs/superpowers/specs/2026-12-14-roam-meeting-notes-agent-design.md`

## Global Constraints

- Python `>=3.11` (usar 3.12 no Windows). Desenvolvimento e testes unitários rodam em qualquer SO; o app só roda no Windows.
- O áudio nunca sai do PC. Só o texto da transcrição é enviado ao Claude.
- Resumo pelo Claude Code: `claude -p <instrução ASCII> --output-format json --json-schema <SCHEMA> --tools "" --strict-mcp-config --disallowedTools "mcp__*" --no-session-persistence --model <modelo_claude> --system-prompt-file <arquivo>`, transcrição pela entrada padrão, resultado em `structured_output`. Rodar em `%LOCALAPPDATA%\meet-notes\claude-cwd` (pasta vazia). Não usar `--bare` (ele não usa o login da assinatura). Modelo padrão: `opus`.
- Sem chave de API e sem a dependência `anthropic`: o Claude Code usa o login do usuário.
- Servidor MCP `reunioes` (stdio, `mcp>=2.3`, `from mcp.server import MCPServer`): só leitura, 4 ferramentas (`listar_reunioes`, `ler_resumo`, `ler_transcricao`, `buscar`), anotadas com `read_only_hint=True`. Nunca escrever no stdout (log no stderr).
- Whisper: `large-v3-turbo` em `cuda`/`float16`; reserva `small` em `cpu`/`int8`. Filtro VAD ligado.
- Fixar `av>=14,<17`: o `av` 17+ quebra o `faster-whisper` 1.2 (`open() got an unexpected keyword argument 'metadata_errors'`).
- WAV gravado: 16 kHz, mono, 16 bits. Lacunas maiores que 0,5 s viram silêncio para manter a linha do tempo.
- Rótulos de quem falou: exatamente `Você` e `Outros`.
- Remoção de eco: tolerância de ±1,5 s e similaridade ≥ 0,8 (`difflib.SequenceMatcher` sobre texto normalizado).
- Resumo: 1 chamada inicial + até 3 retentativas, esperando 5 s, 20 s e 60 s, para falhas temporárias (`is_error`, código de saída ≠ 0, saída não JSON, timeout de 600 s, `structured_output` fora do schema). Sem `claude` no PATH ou sem `structured_output` (recusa): falha na hora.
- Menos de 60 s de fala detectada: não chama o Claude, grava só a transcrição.
- O áudio só é apagado depois que o resumo foi gravado (ou no caso "sem fala"). `manter_audio = true` move os `.wav` para `Reuniões\audio\`.
- Nomes de arquivo: `AAAA-MM-DD HHhMM - <título>.md` e `... - transcrição.md`; título sem `<>:"/\|?*`, cortado em 80 caracteres; nunca sobrescrever (sufixo ` (2)`).
- Textos da interface e dos resumos em português do Brasil.
- Log em `Reuniões\.logs\app.log`, só eventos técnicos, nunca o conteúdo das reuniões.

## Estrutura de arquivos

| Arquivo | Responsabilidade |
|---|---|
| `pyproject.toml` | Dependências, script `meet-notes`, configuração do pytest |
| `src/meet_notes/models.py` | `Segment`, `Utterance`, `Summary`, `SessionMeta` e as constantes `SPEAKER_ME`/`SPEAKER_OTHERS` |
| `src/meet_notes/config.py` | `Config` e leitura do `config.toml` |
| `src/meet_notes/merger.py` | Junta as trilhas, remove eco, formata a transcrição |
| `src/meet_notes/writer.py` | Nomes de arquivo seguros, cabeçalho, gravação dos `.md` |
| `src/meet_notes/session.py` | Layout de `Reuniões/.em-andamento/<id>/`, pendências, cache da transcrição |
| `src/meet_notes/summarizer.py` | Prompt, schema JSON, chamada ao `claude -p` com retentativas, Markdown das seções |
| `src/meet_notes/transcriber.py` | faster-whisper com reserva na CPU e DLLs do CUDA no Windows |
| `src/meet_notes/pipeline.py` | Transcrever → juntar → resumir → gravar → limpar |
| `src/meet_notes/recorder.py` | Duas trilhas, conversão para 16 kHz, lacunas, troca de dispositivo |
| `src/meet_notes/controller.py` | Iniciar/parar, título, processamento em segundo plano, pendências |
| `src/meet_notes/library.py` | Lista, lê e pesquisa as reuniões salvas (só leitura) |
| `src/meet_notes/mcp_server.py` | Servidor MCP `reunioes` sobre o `library.py` |
| `src/meet_notes/audio_backend_win.py` | Captura WASAPI (loopback + microfone) com a biblioteca soundcard |
| `src/meet_notes/windows_ui.py` | Bandeja, atalho global, notificações, diálogo de título |
| `src/meet_notes/__main__.py` | Monta tudo e inicia o app |
| `tests/test_*.py` | Um arquivo de teste por módulo + `test_integration.py` |
| `README.md`, `config.example.toml` | Instalação, uso e checklist de teste manual |

## Preparação do ambiente (uma vez)

No Windows (PowerShell), na raiz do repositório:

```powershell
py -3.12 -m venv .venv
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned   # uma vez, para o PowerShell aceitar o activate
.venv\Scripts\activate
```

Em Linux/macOS (só para rodar os testes unitários):

```bash
python3 -m venv .venv && . .venv/bin/activate
```

Os comandos `pytest` abaixo assumem o ambiente ativado.

---

### Task 1: Estrutura do projeto, modelos e configuração

**Files:**
- Create: `pyproject.toml`
- Create: `.gitignore`
- Create: `src/meet_notes/__init__.py` (vazio)
- Create: `src/meet_notes/models.py`
- Create: `src/meet_notes/config.py`
- Test: `tests/test_config.py`

**Interfaces:**
- Consumes: nada.
- Produces:
  - `models.SPEAKER_ME = "Você"`, `models.SPEAKER_OTHERS = "Outros"`
  - `models.Segment(start: float, end: float, text: str)` (frozen)
  - `models.Utterance(start: float, speaker: str, text: str)` (frozen)
  - `models.Summary(title: str, markdown: str)` (frozen)
  - `models.SessionMeta(started_at: datetime, ended_at: datetime | None = None, title: str | None = None, partial: bool = False, transcript_file: str | None = None)` com `save(path: Path) -> None` e `SessionMeta.load(path: Path) -> SessionMeta`
  - `config.Config(output_dir: Path, hotkey="ctrl+alt+r", whisper_model="large-v3-turbo", whisper_fallback_model="small", language: str | None = None, claude_model="opus", keep_audio=False)` (frozen)
  - `config.load_config(path: Path) -> Config`, `config.load_config_or_default(path: Path) -> tuple[Config, str | None]` (arquivo inválido → padrões + mensagem de erro), `config.default_config_path(env=os.environ) -> Path`, `config.default_claude_work_dir(env=os.environ) -> Path`, `config.default_output_dir() -> Path`

- [ ] **Step 1: Criar `pyproject.toml`, `.gitignore` e `src/meet_notes/__init__.py` (vazio)**

````toml
[build-system]
requires = ["setuptools>=69"]
build-backend = "setuptools.build_meta"

[project]
name = "meet-notes"
version = "0.1.0"
description = "Grava reuniões no Windows, transcreve localmente e gera resumo com o Claude Code"
requires-python = ">=3.11"
dependencies = [
    "faster-whisper>=1.2",
    "av>=14,<17",  # av 17+ quebra o faster-whisper 1.2 (metadata_errors)
    "numpy>=1.26",
    "soxr>=0.5",
    "Pillow>=10",
    "mcp>=2.3",
    "soundcard>=0.4.6; sys_platform == 'win32'",
    "pystray>=0.19; sys_platform == 'win32'",
    "keyboard>=0.13; sys_platform == 'win32'",
    "win11toast>=0.35; sys_platform == 'win32'",
]

[project.optional-dependencies]
gpu = [
    "nvidia-cublas-cu12; sys_platform == 'win32'",
    "nvidia-cudnn-cu12>=9,<10; sys_platform == 'win32'",
]
dev = ["pytest>=8", "pyttsx3>=2.98; sys_platform == 'win32'"]

[project.scripts]
meet-notes = "meet_notes.__main__:main"
meet-notes-mcp = "meet_notes.mcp_server:main"

[tool.setuptools.packages.find]
where = ["src"]

[tool.pytest.ini_options]
testpaths = ["tests"]
markers = ["integration: testes que rodam o Whisper de verdade (lentos)"]
addopts = "-m 'not integration'"
````

````gitignore
.venv/
__pycache__/
*.egg-info/
.pytest_cache/
````

Depois instale o pacote em modo editável. No Windows: `pip install -e ".[gpu,dev]"`. Em Linux/macOS: `pip install -e ".[dev]"`.

- [ ] **Step 2: Escrever o teste que falha** em `tests/test_config.py`

````python
from pathlib import Path

from meet_notes.config import (
    Config,
    default_claude_work_dir,
    default_config_path,
    default_output_dir,
    load_config,
    load_config_or_default,
)


def test_missing_file_uses_defaults(tmp_path):
    cfg = load_config(tmp_path / "nao-existe.toml")
    assert cfg == Config(output_dir=default_output_dir())
    assert cfg.language is None
    assert cfg.claude_model == "opus"
    assert cfg.keep_audio is False


def test_reads_all_keys(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(
        'pasta_saida = "D:/Notas"\n'
        'atalho = "ctrl+shift+m"\n'
        'modelo_whisper = "medium"\n'
        'modelo_whisper_reserva = "base"\n'
        'idioma = "pt"\n'
        'modelo_claude = "claude-sonnet-5-5"\n'
        "manter_audio = true\n",
        encoding="utf-8",
    )
    cfg = load_config(path)
    assert cfg.output_dir == Path("D:/Notas")
    assert cfg.hotkey == "ctrl+shift+m"
    assert cfg.whisper_model == "medium"
    assert cfg.whisper_fallback_model == "base"
    assert cfg.language == "pt"
    assert cfg.claude_model == "claude-sonnet-5-5"
    assert cfg.keep_audio is True


def test_load_config_accepts_utf8_bom(tmp_path):
    path = tmp_path / "config.toml"
    path.write_bytes('\ufeffpasta_saida = "D:/Reuniões"\n'.encode("utf-8"))
    assert load_config(path).output_dir == Path("D:/Reuniões")


def test_load_config_or_default_survives_invalid_file(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('pasta_saida = "D:\\Reuniões"\n', encoding="utf-8")  # barra invertida em aspas duplas
    cfg, error = load_config_or_default(path)
    assert cfg == Config(output_dir=default_output_dir())
    assert error is not None and str(path) in error


def test_load_config_or_default_without_error(tmp_path):
    cfg, error = load_config_or_default(tmp_path / "nao-existe.toml")
    assert error is None and cfg.hotkey == "ctrl+alt+r"


def test_default_config_path_uses_appdata():
    assert default_config_path({"APPDATA": "C:/Users/x/AppData/Roaming"}) == Path(
        "C:/Users/x/AppData/Roaming/meet-notes/config.toml"
    )


def test_default_config_path_without_appdata():
    assert default_config_path({}) == Path.home() / ".config" / "meet-notes" / "config.toml"


def test_default_claude_work_dir():
    assert default_claude_work_dir({"LOCALAPPDATA": "C:/Users/x/AppData/Local"}) == Path(
        "C:/Users/x/AppData/Local/meet-notes/claude-cwd"
    )
    assert default_claude_work_dir({}) == Path.home() / ".cache" / "meet-notes" / "claude-cwd"
````

- [ ] **Step 3: Rodar o teste e confirmar que falha**

Run: `pytest tests/test_config.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'meet_notes.config'`.

- [ ] **Step 4: Implementar** `src/meet_notes/models.py`

````python
"""Tipos de dados compartilhados entre os módulos."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

SPEAKER_ME = "Você"
SPEAKER_OTHERS = "Outros"


@dataclass(frozen=True)
class Segment:
    """Trecho transcrito de uma trilha. Tempos em segundos desde o início da gravação."""

    start: float
    end: float
    text: str


@dataclass(frozen=True)
class Utterance:
    """Fala já rotulada com quem falou."""

    start: float
    speaker: str
    text: str


@dataclass(frozen=True)
class Summary:
    """Resultado do Claude: título sugerido e Markdown das seis seções."""

    title: str
    markdown: str


@dataclass
class SessionMeta:
    """Conteúdo de sessao.json, dentro da pasta da sessão."""

    started_at: datetime
    ended_at: datetime | None = None
    title: str | None = None
    partial: bool = False
    transcript_file: str | None = None

    def save(self, path: Path) -> None:
        data = {
            "started_at": self.started_at.isoformat(),
            "ended_at": self.ended_at.isoformat() if self.ended_at else None,
            "title": self.title,
            "partial": self.partial,
            "transcript_file": self.transcript_file,
        }
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> SessionMeta:
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            started_at=datetime.fromisoformat(data["started_at"]),
            ended_at=datetime.fromisoformat(data["ended_at"]) if data.get("ended_at") else None,
            title=data.get("title"),
            partial=bool(data.get("partial", False)),
            transcript_file=data.get("transcript_file"),
        )
````

- [ ] **Step 5: Implementar** `src/meet_notes/config.py`

````python
"""Leitura do config.toml. Credenciais do Claude nunca ficam aqui."""
from __future__ import annotations

import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Config:
    output_dir: Path
    hotkey: str = "ctrl+alt+r"
    whisper_model: str = "large-v3-turbo"
    whisper_fallback_model: str = "small"
    language: str | None = None  # None = detecção automática
    claude_model: str = "opus"  # apelido ou nome completo aceito pelo Claude Code
    keep_audio: bool = False


def default_config_path(env: Mapping[str, str] = os.environ) -> Path:
    appdata = env.get("APPDATA")
    base = Path(appdata) if appdata else Path.home() / ".config"
    return base / "meet-notes" / "config.toml"


def default_claude_work_dir(env: Mapping[str, str] = os.environ) -> Path:
    """Pasta vazia onde o `claude -p` roda, longe de CLAUDE.md, hooks e .mcp.json de projetos."""
    local = env.get("LOCALAPPDATA")
    base = Path(local) if local else Path.home() / ".cache"
    return base / "meet-notes" / "claude-cwd"


def default_output_dir() -> Path:
    return Path.home() / "Documents" / "Reuniões"


def load_config(path: Path) -> Config:
    """Lê o arquivo; se não existir, usa os valores padrão."""
    data: dict = {}
    if path.exists():
        # utf-8-sig: aceita o BOM que o Bloco de Notas e o PowerShell 5.1 gravam.
        data = tomllib.loads(path.read_text(encoding="utf-8-sig"))

    idioma = data.get("idioma", "auto")
    return Config(
        output_dir=Path(data["pasta_saida"]).expanduser() if "pasta_saida" in data else default_output_dir(),
        hotkey=data.get("atalho", Config.hotkey),
        whisper_model=data.get("modelo_whisper", Config.whisper_model),
        whisper_fallback_model=data.get("modelo_whisper_reserva", Config.whisper_fallback_model),
        language=None if idioma == "auto" else idioma,
        claude_model=data.get("modelo_claude", Config.claude_model),
        keep_audio=bool(data.get("manter_audio", False)),
    )


def load_config_or_default(path: Path) -> tuple[Config, str | None]:
    """Como load_config, mas um arquivo inválido não derruba o app: usa os padrões e devolve o erro."""
    try:
        return load_config(path), None
    except (ValueError, TypeError) as exc:  # TOMLDecodeError e UnicodeDecodeError são ValueError
        return Config(output_dir=default_output_dir()), f"{path}: {exc}"
````

- [ ] **Step 6: Rodar os testes e confirmar que passam**

Run: `pytest tests/test_config.py -v`
Expected: PASS — 8 passed.

- [ ] **Step 7: Commit**

```bash
git add .gitignore pyproject.toml src/meet_notes/__init__.py src/meet_notes/config.py src/meet_notes/models.py tests/test_config.py
git commit -m "feat: estrutura do projeto, modelos e configuração"
```

---

### Task 2: Junção das trilhas e remoção de eco

**Files:**
- Create: `src/meet_notes/merger.py`
- Test: `tests/test_merger.py`

**Interfaces:**
- Consumes: `models.Segment`, `models.Utterance`, `SPEAKER_ME`, `SPEAKER_OTHERS` (Task 1).
- Produces:
  - `merger.normalize(text: str) -> str`
  - `merger.is_echo(mine: Segment, others: list[Segment]) -> bool`
  - `merger.merge(mine: list[Segment], others: list[Segment]) -> list[Utterance]` (ordenado por início; em empate, "Outros" antes)
  - `merger.total_speech_seconds(*tracks: list[Segment]) -> float`
  - `merger.format_timestamp(seconds: float) -> str` (`MM:SS`, ou `HH:MM:SS` a partir de 1 h)
  - `merger.to_transcript_text(utterances: list[Utterance]) -> str` (linhas `[MM:SS] Quem: texto`)

- [ ] **Step 1: Escrever o teste que falha** em `tests/test_merger.py`

````python
from meet_notes.merger import (
    format_timestamp,
    is_echo,
    merge,
    normalize,
    to_transcript_text,
    total_speech_seconds,
)
from meet_notes.models import SPEAKER_ME, SPEAKER_OTHERS, Segment, Utterance


def test_normalize_removes_accents_and_punctuation():
    assert normalize("  Olá, Você!  Tudo   bem? ") == "ola voce tudo bem"


def test_merge_orders_by_time_and_labels():
    mine = [Segment(5.0, 7.0, "Posso enviar amanhã.")]
    others = [Segment(1.0, 4.0, "Você manda o relatório?"), Segment(8.0, 9.0, "Ótimo.")]
    assert merge(mine, others) == [
        Utterance(1.0, SPEAKER_OTHERS, "Você manda o relatório?"),
        Utterance(5.0, SPEAKER_ME, "Posso enviar amanhã."),
        Utterance(8.0, SPEAKER_OTHERS, "Ótimo."),
    ]


def test_merge_drops_empty_text():
    assert merge([Segment(0, 1, "   ")], [Segment(2, 3, "")]) == []


def test_merge_tie_puts_others_first():
    result = merge([Segment(3.0, 4.0, "sim")], [Segment(3.0, 4.0, "Combinado então?")])
    assert [u.speaker for u in result] == [SPEAKER_OTHERS, SPEAKER_ME]


def test_echo_same_text_same_time_is_removed():
    others = [Segment(10.0, 14.0, "Vamos fechar o orçamento até sexta-feira.")]
    mine = [Segment(10.4, 14.2, "vamos fechar o orçamento até sexta feira")]
    assert is_echo(mine[0], others)
    assert merge(mine, others) == [
        Utterance(10.0, SPEAKER_OTHERS, "Vamos fechar o orçamento até sexta-feira.")
    ]


def test_long_echo_with_small_differences_is_removed():
    others = [Segment(20.0, 40.0, (
        "Então pessoal, o fornecedor avisou que a entrega do material vai atrasar pelo menos duas semanas, "
        "então a gente combinou de renegociar o prazo com o cliente e apresentar a nova data na reunião "
        "de quinta-feira, junto com o orçamento revisado."
    ))]
    mine = Segment(20.5, 40.3, (
        "entao pessoal o fornecedor avisou que a entrega do material vai atrasar pelo menos aí semanas "
        "entao a gente combinou que renegociar o prazo com o cliente que entao a nova data na reuniao "
        "de quinta feira junto com o orcamento revisado"
    ))
    assert is_echo(mine, others)


def test_same_text_far_in_time_is_not_echo():
    others = [Segment(10.0, 12.0, "Concordo com isso.")]
    mine = Segment(60.0, 62.0, "Concordo com isso.")
    assert not is_echo(mine, others)


def test_different_text_same_time_is_not_echo():
    others = [Segment(10.0, 14.0, "Vamos fechar o orçamento até sexta-feira.")]
    mine = Segment(11.0, 13.0, "Eu preciso de mais uma semana para isso.")
    assert not is_echo(mine, others)


def test_total_speech_seconds():
    assert total_speech_seconds([Segment(0, 2, "a")], [Segment(5, 8.5, "b")]) == 5.5


def test_format_timestamp():
    assert format_timestamp(0) == "00:00"
    assert format_timestamp(754.9) == "12:34"
    assert format_timestamp(3725) == "01:02:05"


def test_to_transcript_text():
    text = to_transcript_text(
        [Utterance(1.0, SPEAKER_OTHERS, "Oi"), Utterance(65.0, SPEAKER_ME, "Olá")]
    )
    assert text == "[00:01] Outros: Oi\n[01:05] Você: Olá"
````

- [ ] **Step 2: Rodar o teste e confirmar que falha**

Run: `pytest tests/test_merger.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'meet_notes.merger'`.

- [ ] **Step 3: Implementar** `src/meet_notes/merger.py`

````python
"""Junta as trilhas "Você" e "Outros" numa transcrição única e remove ecos."""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

from meet_notes.models import SPEAKER_ME, SPEAKER_OTHERS, Segment, Utterance

ECHO_TOLERANCE_S = 1.5
ECHO_SIMILARITY = 0.8


def normalize(text: str) -> str:
    """Minúsculas, sem acentos, sem pontuação, espaços simples."""
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"[^\w\s]", " ", text)
    return " ".join(text.split())


def is_echo(mine: Segment, others: list[Segment]) -> bool:
    """True se `mine` repete uma fala de `others` que acontece no mesmo momento."""
    mine_norm = normalize(mine.text)
    if not mine_norm:
        return False
    for other in others:
        overlaps = (
            mine.start <= other.end + ECHO_TOLERANCE_S
            and mine.end >= other.start - ECHO_TOLERANCE_S
        )
        if not overlaps:
            continue
        # autojunk=False: com 200+ caracteres, o autojunk ignora letras comuns e derruba a similaridade.
        ratio = SequenceMatcher(None, mine_norm, normalize(other.text), autojunk=False).ratio()
        if ratio >= ECHO_SIMILARITY:
            return True
    return False


def merge(mine: list[Segment], others: list[Segment]) -> list[Utterance]:
    utterances = [
        Utterance(s.start, SPEAKER_ME, s.text.strip())
        for s in mine
        if s.text.strip() and not is_echo(s, others)
    ]
    utterances += [
        Utterance(s.start, SPEAKER_OTHERS, s.text.strip()) for s in others if s.text.strip()
    ]
    # Em empate de horário, "Outros" vem primeiro (normalmente é uma pergunta sendo respondida).
    return sorted(utterances, key=lambda u: (u.start, u.speaker != SPEAKER_OTHERS))


def total_speech_seconds(*tracks: list[Segment]) -> float:
    return sum(s.end - s.start for track in tracks for s in track)


def format_timestamp(seconds: float) -> str:
    total = int(seconds)
    h, rest = divmod(total, 3600)
    m, s = divmod(rest, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def to_transcript_text(utterances: list[Utterance]) -> str:
    return "\n".join(
        f"[{format_timestamp(u.start)}] {u.speaker}: {u.text}" for u in utterances
    )
````

- [ ] **Step 4: Rodar os testes e confirmar que passam**

Run: `pytest tests/test_merger.py -v`
Expected: PASS — 11 passed.

- [ ] **Step 5: Commit**

```bash
git add src/meet_notes/merger.py tests/test_merger.py
git commit -m "feat: junção das trilhas Você/Outros com remoção de eco"
```

---

### Task 3: Gravação dos arquivos Markdown

**Files:**
- Create: `src/meet_notes/writer.py`
- Test: `tests/test_writer.py`

**Interfaces:**
- Consumes: `models.SessionMeta`, `models.Utterance` (Task 1); `merger.to_transcript_text` (Task 2).
- Produces:
  - `writer.sanitize_title(title: str | None) -> str` (vazio vira `"Reunião"`)
  - `writer.base_name(started_at: datetime, title: str | None) -> str` → `"2026-12-14 14h00 - Título"`
  - `writer.unique_path(path: Path) -> Path`
  - `writer.render_header(kind: str, title: str, meta: SessionMeta) -> str`
  - `writer.write_transcript(out_dir: Path, meta: SessionMeta, title: str | None, utterances: list[Utterance]) -> Path`
  - `writer.write_summary(out_dir: Path, meta: SessionMeta, title: str, sections_markdown: str, transcript_path: Path) -> Path` (nome = o da transcrição sem " - transcrição", mantendo o " (n)": `writer.summary_name_for(transcript_name: str) -> str`)

- [ ] **Step 1: Escrever o teste que falha** em `tests/test_writer.py`

````python
from datetime import datetime

from meet_notes.models import SPEAKER_ME, SPEAKER_OTHERS, SessionMeta, Utterance
from meet_notes.writer import (
    base_name,
    render_header,
    sanitize_title,
    unique_path,
    write_summary,
    write_transcript,
)

META = SessionMeta(started_at=datetime(2026, 12, 14, 14, 0), ended_at=datetime(2026, 12, 14, 15, 2))


def test_sanitize_removes_invalid_windows_chars():
    assert sanitize_title('Plano: Q1 / "Vendas" <final>?') == "Plano Q1 Vendas final"


def test_sanitize_cuts_to_80_and_strips_trailing_dots():
    assert len(sanitize_title("a" * 200)) == 80
    assert sanitize_title("Revisão...  ") == "Revisão"


def test_sanitize_empty_falls_back():
    assert sanitize_title("") == "Reunião"
    assert sanitize_title(None) == "Reunião"
    assert sanitize_title('???') == "Reunião"


def test_base_name():
    assert base_name(META.started_at, "Kickoff") == "2026-12-14 14h00 - Kickoff"


def test_unique_path(tmp_path):
    p = tmp_path / "a.md"
    assert unique_path(p) == p
    p.write_text("x")
    assert unique_path(p) == tmp_path / "a (2).md"
    (tmp_path / "a (2).md").write_text("x")
    assert unique_path(p) == tmp_path / "a (3).md"


def test_header_has_date_time_and_duration():
    assert render_header("Reunião", "Kickoff", META) == (
        "# Reunião: Kickoff\n**Data:** 14/12/2026 · 14h00–15h02 · **Duração:** 62 min"
    )


def test_header_partial_note():
    meta = SessionMeta(started_at=META.started_at, ended_at=META.ended_at, partial=True)
    assert "Gravação parcial" in render_header("Reunião", "X", meta)


def test_write_transcript(tmp_path):
    utts = [Utterance(1.0, SPEAKER_OTHERS, "Oi"), Utterance(3.0, SPEAKER_ME, "Olá")]
    path = write_transcript(tmp_path, META, "Kickoff", utts)
    assert path.name == "2026-12-14 14h00 - Kickoff - transcrição.md"
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# Transcrição: Kickoff\n")
    assert "[00:01] Outros: Oi\n[00:03] Você: Olá" in text


def test_write_transcript_without_title_or_speech(tmp_path):
    path = write_transcript(tmp_path, META, None, [])
    assert path.name == "2026-12-14 14h00 - Reunião - transcrição.md"
    assert "_Nenhuma fala detectada._" in path.read_text(encoding="utf-8")


def test_summary_pairs_with_its_own_transcript(tmp_path):
    # Um teste sem fala já ocupou "Kickoff - transcrição.md" (sem resumo) no mesmo minuto.
    write_transcript(tmp_path, META, "Kickoff", [])
    transcript = write_transcript(tmp_path, META, "Kickoff", [])
    assert transcript.name == "2026-12-14 14h00 - Kickoff - transcrição (2).md"
    summary = write_summary(tmp_path, META, "Kickoff", "x", transcript)
    assert summary.name == "2026-12-14 14h00 - Kickoff (2).md"


def test_write_summary_links_transcript(tmp_path):
    transcript = tmp_path / "2026-12-14 14h00 - Kickoff - transcrição.md"
    path = write_summary(tmp_path, META, "Kickoff", "## Resumo geral\nTexto.", transcript)
    assert path.name == "2026-12-14 14h00 - Kickoff.md"
    text = path.read_text(encoding="utf-8")
    assert "## Resumo geral\nTexto.\n\n---\n" in text
    assert text.endswith(
        "Transcrição completa: [2026-12-14 14h00 - Kickoff - transcrição.md]"
        "(2026-12-14%2014h00%20-%20Kickoff%20-%20transcri%C3%A7%C3%A3o.md)\n"
    )
````

- [ ] **Step 2: Rodar o teste e confirmar que falha**

Run: `pytest tests/test_writer.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'meet_notes.writer'`.

- [ ] **Step 3: Implementar** `src/meet_notes/writer.py`

````python
"""Gera nomes de arquivo seguros e grava o resumo e a transcrição em Markdown."""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from meet_notes.merger import to_transcript_text
from meet_notes.models import SessionMeta, Utterance

MAX_TITLE = 80
DEFAULT_TITLE = "Reunião"
PARTIAL_NOTE = "> ⚠️ Gravação parcial: só uma das trilhas de áudio foi gravada."


def sanitize_title(title: str | None) -> str:
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", title or "")
    title = " ".join(title.split())[:MAX_TITLE].rstrip(" .")
    return title or DEFAULT_TITLE


def base_name(started_at: datetime, title: str | None) -> str:
    return f"{started_at:%Y-%m-%d %Hh%M} - {sanitize_title(title)}"


def unique_path(path: Path) -> Path:
    """Não sobrescreve: acrescenta ' (2)', ' (3)'... antes da extensão."""
    candidate, n = path, 2
    while candidate.exists():
        candidate = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1
    return candidate


def render_header(kind: str, title: str, meta: SessionMeta) -> str:
    ended = meta.ended_at or meta.started_at
    minutes = round((ended - meta.started_at).total_seconds() / 60)
    lines = [
        f"# {kind}: {sanitize_title(title)}",
        f"**Data:** {meta.started_at:%d/%m/%Y} · {meta.started_at:%Hh%M}–{ended:%Hh%M}"
        f" · **Duração:** {minutes} min",
    ]
    if meta.partial:
        lines += ["", PARTIAL_NOTE]
    return "\n".join(lines)


def write_transcript(
    out_dir: Path, meta: SessionMeta, title: str | None, utterances: list[Utterance]
) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = unique_path(out_dir / f"{base_name(meta.started_at, title)} - transcrição.md")
    body = to_transcript_text(utterances) or "_Nenhuma fala detectada._"
    path.write_text(
        f"{render_header('Transcrição', title or DEFAULT_TITLE, meta)}\n\n{body}\n",
        encoding="utf-8",
    )
    return path


def summary_name_for(transcript_name: str) -> str:
    """Mesmo nome-base e mesmo ' (n)' da transcrição: 'X - transcrição (2).md' -> 'X (2).md'.

    Assim o par resumo/transcrição nunca se mistura com o de outra reunião do mesmo minuto.
    """
    return re.sub(r" - transcrição( \(\d+\))?\.md$", r"\1.md", transcript_name)


def write_summary(
    out_dir: Path, meta: SessionMeta, title: str, sections_markdown: str, transcript_path: Path
) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = unique_path(out_dir / summary_name_for(transcript_path.name))
    link = f"[{transcript_path.name}]({quote(transcript_path.name)})"
    path.write_text(
        f"{render_header('Reunião', title, meta)}\n\n{sections_markdown.strip()}\n\n"
        f"---\nTranscrição completa: {link}\n",
        encoding="utf-8",
    )
    return path
````

- [ ] **Step 4: Rodar os testes e confirmar que passam**

Run: `pytest tests/test_writer.py -v`
Expected: PASS — 11 passed.

- [ ] **Step 5: Commit**

```bash
git add src/meet_notes/writer.py tests/test_writer.py
git commit -m "feat: gravação do resumo e da transcrição em Markdown"
```

---

### Task 4: Pasta da sessão, pendências e cache

**Files:**
- Create: `src/meet_notes/session.py`
- Test: `tests/test_session.py`

**Interfaces:**
- Consumes: `models.SessionMeta`, `models.Utterance` (Task 1).
- Produces:
  - Constantes `PENDING_DIR = ".em-andamento"`, `META_FILE = "sessao.json"`, `ME_WAV = "voce.wav"`, `OTHERS_WAV = "outros.wav"`, `CACHE_FILE = "transcricao.json"`
  - `session.new_session_dir(output_dir: Path, now: datetime) -> Path` (cria `Reuniões/.em-andamento/AAAA-MM-DD_HHhMMmSS`, com sufixo `-2` se já existir)
  - `session.pending_sessions(output_dir: Path, exclude: Path | None = None) -> list[Path]`
  - `session.finalize_meta(session_dir: Path) -> SessionMeta` (preenche `ended_at` pela data dos `.wav` se a gravação foi interrompida)
  - `session.save_cache(session_dir: Path, utterances: list[Utterance], speech_seconds: float) -> None`
  - `session.load_cache(session_dir: Path) -> tuple[list[Utterance], float] | None`

- [ ] **Step 1: Escrever o teste que falha** em `tests/test_session.py`

````python
import os
from datetime import datetime

from meet_notes.models import SPEAKER_ME, SessionMeta, Utterance
from meet_notes.session import (
    META_FILE,
    ME_WAV,
    PENDING_DIR,
    finalize_meta,
    load_cache,
    new_session_dir,
    pending_sessions,
    save_cache,
)

NOW = datetime(2026, 12, 14, 14, 0, 5)


def test_new_session_dir_is_unique(tmp_path):
    a = new_session_dir(tmp_path, NOW)
    b = new_session_dir(tmp_path, NOW)
    assert a == tmp_path / PENDING_DIR / "2026-12-14_14h00m05"
    assert b.name == "2026-12-14_14h00m05-2"
    assert a.is_dir() and b.is_dir()


def test_meta_roundtrip(tmp_path):
    meta = SessionMeta(started_at=NOW, ended_at=NOW, title="Kickoff", partial=True, transcript_file="x.md")
    meta.save(tmp_path / META_FILE)
    assert SessionMeta.load(tmp_path / META_FILE) == meta


def test_pending_sessions_lists_only_dirs_with_meta(tmp_path):
    a = new_session_dir(tmp_path, NOW)
    SessionMeta(started_at=NOW).save(a / META_FILE)
    new_session_dir(tmp_path, datetime(2026, 12, 14, 15, 0))  # sem sessao.json
    assert pending_sessions(tmp_path) == [a]
    assert pending_sessions(tmp_path, exclude=a) == []
    assert pending_sessions(tmp_path / "outra") == []


def test_finalize_meta_uses_wav_mtime_when_recording_was_interrupted(tmp_path):
    SessionMeta(started_at=NOW).save(tmp_path / META_FILE)
    wav = tmp_path / ME_WAV
    wav.write_bytes(b"x")
    end = datetime(2026, 12, 14, 14, 30)
    os.utime(wav, (end.timestamp(), end.timestamp()))
    meta = finalize_meta(tmp_path)
    assert meta.ended_at == end
    assert SessionMeta.load(tmp_path / META_FILE).ended_at == end


def test_cache_roundtrip(tmp_path):
    assert load_cache(tmp_path) is None
    utts = [Utterance(1.5, SPEAKER_ME, "olá")]
    save_cache(tmp_path, utts, 42.0)
    assert load_cache(tmp_path) == (utts, 42.0)
````

- [ ] **Step 2: Rodar o teste e confirmar que falha**

Run: `pytest tests/test_session.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'meet_notes.session'`.

- [ ] **Step 3: Implementar** `src/meet_notes/session.py`

````python
"""Layout da pasta de uma sessão em Reuniões/.em-andamento/<id>/."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from meet_notes.models import SessionMeta, Utterance

PENDING_DIR = ".em-andamento"
META_FILE = "sessao.json"
ME_WAV = "voce.wav"
OTHERS_WAV = "outros.wav"
CACHE_FILE = "transcricao.json"


def new_session_dir(output_dir: Path, now: datetime) -> Path:
    base = output_dir / PENDING_DIR / f"{now:%Y-%m-%d_%Hh%Mm%S}"
    path, n = base, 2
    while path.exists():
        path = base.with_name(f"{base.name}-{n}")
        n += 1
    path.mkdir(parents=True)
    return path


def pending_sessions(output_dir: Path, exclude: Path | None = None) -> list[Path]:
    root = output_dir / PENDING_DIR
    if not root.exists():
        return []
    return sorted(
        d for d in root.iterdir() if d.is_dir() and (d / META_FILE).exists() and d != exclude
    )


def finalize_meta(session_dir: Path) -> SessionMeta:
    """Carrega sessao.json; se a gravação foi interrompida, deduz o fim pelos arquivos de áudio."""
    meta = SessionMeta.load(session_dir / META_FILE)
    if meta.ended_at is None:
        mtimes = [p.stat().st_mtime for p in (session_dir / ME_WAV, session_dir / OTHERS_WAV) if p.exists()]
        meta.ended_at = datetime.fromtimestamp(max(mtimes)) if mtimes else meta.started_at
        meta.save(session_dir / META_FILE)
    return meta


def save_cache(session_dir: Path, utterances: list[Utterance], speech_seconds: float) -> None:
    data = {
        "speech_seconds": speech_seconds,
        "utterances": [[u.start, u.speaker, u.text] for u in utterances],
    }
    (session_dir / CACHE_FILE).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def load_cache(session_dir: Path) -> tuple[list[Utterance], float] | None:
    path = session_dir / CACHE_FILE
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return [Utterance(*u) for u in data["utterances"]], float(data["speech_seconds"])
````

- [ ] **Step 4: Rodar os testes e confirmar que passam**

Run: `pytest tests/test_session.py -v`
Expected: PASS — 5 passed.

- [ ] **Step 5: Commit**

```bash
git add src/meet_notes/session.py tests/test_session.py
git commit -m "feat: pasta da sessão, pendências e cache da transcrição"
```

---

### Task 5: Resumo com o Claude Code

**Files:**
- Create: `src/meet_notes/summarizer.py`
- Test: `tests/test_summarizer.py`

**Interfaces:**
- Consumes: `models.Summary` (Task 1). O executável `claude` (Claude Code CLI) no PATH; nos testes, `subprocess.run` e `shutil.which` são substituídos por dublês.
- Produces:
  - `summarizer.SummaryError(Exception)`
  - `summarizer.SCHEMA: dict`, `summarizer.SYSTEM_PROMPT: str`, `summarizer.INSTRUCTION: str` (só ASCII), `summarizer.PROMPT_FILE = "prompt_sistema.txt"`, `summarizer.RETRY_DELAYS_S = (5, 20, 60)`, `summarizer.CLAUDE_TIMEOUT_S = 600`
  - `summarizer.build_user_message(transcript_text: str) -> str`
  - `summarizer.validate(data: object) -> dict` (levanta `ValueError`)
  - `summarizer.render_sections(data: dict) -> str` (Markdown das seis seções, "Nada registrado" quando vazio)
  - `summarizer.build_command(exe: str, model: str, prompt_file: Path) -> list[str]`
  - `summarizer.ClaudeCodeSummarizer(model: str, work_dir: Path, run=subprocess.run, which=shutil.which, sleep=time.sleep, delays=RETRY_DELAYS_S)` com `is_available() -> bool` e `summarize(transcript_text: str) -> Summary` (levanta `SummaryError`)

- [ ] **Step 1: Escrever o teste que falha** em `tests/test_summarizer.py`

````python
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
````

- [ ] **Step 2: Rodar o teste e confirmar que falha**

Run: `pytest tests/test_summarizer.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'meet_notes.summarizer'`.

- [ ] **Step 3: Implementar** `src/meet_notes/summarizer.py`

````python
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
````

- [ ] **Step 4: Rodar os testes e confirmar que passam**

Run: `pytest tests/test_summarizer.py -v`
Expected: PASS — 12 passed.

- [ ] **Step 5: Commit**

```bash
git add src/meet_notes/summarizer.py tests/test_summarizer.py
git commit -m "feat: resumo estruturado com o Claude Code e retentativas"
```

---

### Task 6: Transcrição local com faster-whisper

**Files:**
- Create: `src/meet_notes/transcriber.py`
- Test: `tests/test_transcriber.py`

**Interfaces:**
- Consumes: `models.Segment` (Task 1).
- Produces:
  - `transcriber.add_cuda_dll_dirs() -> None` (no Windows, registra as DLLs dos pacotes `nvidia-cublas-cu12`/`nvidia-cudnn-cu12`)
  - `transcriber.Transcriber(model_name: str, fallback_model_name: str, language: str | None, model_factory=WhisperModel, on_fallback: Callable[[str], None] = ...)` com `transcribe(wav_path: Path) -> list[Segment]` e o atributo `using_cpu: bool`
  - Arquivo inexistente ou WAV só com cabeçalho (≤ 44 bytes) devolve `[]` sem carregar o modelo.

- [ ] **Step 1: Escrever o teste que falha** em `tests/test_transcriber.py`

````python
import wave
from types import SimpleNamespace

import pytest

from meet_notes.models import Segment
from meet_notes.transcriber import Transcriber


def _wav(path, seconds=1.0):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * int(16000 * seconds))
    return path


class FakeModel:
    def __init__(self, device, fail_on_transcribe=False):
        self.device = device
        self.fail = fail_on_transcribe
        self.kwargs = None

    def transcribe(self, path, **kwargs):
        self.kwargs = kwargs

        def gen():
            if self.fail:
                raise RuntimeError("CUDA failed with error out of memory")
            yield SimpleNamespace(start=0.0, end=1.5, text=f" olá ({self.device}) ")

        return gen(), None


class Factory:
    def __init__(self, gpu_load_fails=False, gpu_run_fails=False):
        self.gpu_load_fails = gpu_load_fails
        self.gpu_run_fails = gpu_run_fails
        self.calls = []

    def __call__(self, name, device, compute_type):
        self.calls.append((name, device, compute_type))
        if device == "cuda" and self.gpu_load_fails:
            raise ValueError("no CUDA")
        return FakeModel(device, fail_on_transcribe=device == "cuda" and self.gpu_run_fails)


def test_uses_gpu_model_by_default(tmp_path):
    factory = Factory()
    t = Transcriber("large-v3-turbo", "small", None, model_factory=factory)
    assert t.transcribe(_wav(tmp_path / "a.wav")) == [Segment(0.0, 1.5, "olá (cuda)")]
    assert factory.calls == [("large-v3-turbo", "cuda", "float16")]
    assert t.using_cpu is False


def test_passes_language_options(tmp_path):
    factory = Factory()
    t = Transcriber("m", "s", None, model_factory=factory)
    t.transcribe(_wav(tmp_path / "a.wav"))
    assert t._model.kwargs == {"language": None, "multilingual": True, "vad_filter": True, "beam_size": 5}
    t2 = Transcriber("m", "s", "pt", model_factory=Factory())
    t2.transcribe(_wav(tmp_path / "b.wav"))
    assert t2._model.kwargs["language"] == "pt"
    assert t2._model.kwargs["multilingual"] is False


def test_falls_back_to_cpu_when_gpu_load_fails(tmp_path):
    messages = []
    factory = Factory(gpu_load_fails=True)
    t = Transcriber("large-v3-turbo", "small", None, model_factory=factory, on_fallback=messages.append)
    assert t.transcribe(_wav(tmp_path / "a.wav")) == [Segment(0.0, 1.5, "olá (cpu)")]
    assert factory.calls[-1] == ("small", "cpu", "int8")
    assert t.using_cpu is True
    assert len(messages) == 1


def test_falls_back_to_cpu_when_gpu_fails_mid_transcription(tmp_path):
    factory = Factory(gpu_run_fails=True)
    t = Transcriber("large-v3-turbo", "small", None, model_factory=factory)
    assert t.transcribe(_wav(tmp_path / "a.wav")) == [Segment(0.0, 1.5, "olá (cpu)")]
    assert t.using_cpu is True


def test_cpu_error_is_raised(tmp_path):
    def always_broken(name, device, compute_type):
        return FakeModel(device, fail_on_transcribe=True)

    t = Transcriber("m", "s", None, model_factory=always_broken)
    t._use_cpu()
    with pytest.raises(RuntimeError):
        t.transcribe(_wav(tmp_path / "a.wav"))


def test_missing_or_empty_file_returns_empty(tmp_path):
    factory = Factory()
    t = Transcriber("m", "s", None, model_factory=factory)
    assert t.transcribe(tmp_path / "nao-existe.wav") == []
    assert t.transcribe(_wav(tmp_path / "vazio.wav", seconds=0)) == []
    assert factory.calls == []  # nem carrega o modelo
````

- [ ] **Step 2: Rodar o teste e confirmar que falha**

Run: `pytest tests/test_transcriber.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'meet_notes.transcriber'`.

- [ ] **Step 3: Implementar** `src/meet_notes/transcriber.py`

````python
"""Transcrição local com faster-whisper: GPU primeiro, CPU como reserva."""
from __future__ import annotations

import logging
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from meet_notes.models import Segment

log = logging.getLogger(__name__)

ModelFactory = Callable[..., Any]


def add_cuda_dll_dirs() -> None:
    """No Windows, registra as DLLs do CUDA instaladas pelos pacotes nvidia-* do pip."""
    if sys.platform != "win32":
        return
    try:
        import nvidia  # pacote namespace criado por nvidia-cublas-cu12 / nvidia-cudnn-cu12
    except ImportError:
        return
    for base in nvidia.__path__:
        for bin_dir in Path(base).glob("*/bin"):
            os.add_dll_directory(str(bin_dir))
            os.environ["PATH"] = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"


def _default_factory(*args: Any, **kwargs: Any) -> Any:
    from faster_whisper import WhisperModel

    return WhisperModel(*args, **kwargs)


class Transcriber:
    def __init__(
        self,
        model_name: str,
        fallback_model_name: str,
        language: str | None,
        model_factory: ModelFactory = _default_factory,
        on_fallback: Callable[[str], None] = lambda msg: None,
    ) -> None:
        self._model_name = model_name
        self._fallback_model_name = fallback_model_name
        self._language = language
        self._factory = model_factory
        self._on_fallback = on_fallback
        self._model: Any = None
        self.using_cpu = False

    def _load(self) -> Any:
        if self._model is None:
            add_cuda_dll_dirs()
            try:
                self._model = self._factory(self._model_name, device="cuda", compute_type="float16")
            except Exception as e:  # CUDA ausente, DLL faltando, memória insuficiente...
                log.warning("GPU indisponível (%s); usando CPU", e)
                self._use_cpu()
        return self._model

    def _use_cpu(self) -> None:
        self._on_fallback("GPU indisponível: transcrevendo na CPU, vai demorar mais.")
        self._model = self._factory(self._fallback_model_name, device="cpu", compute_type="int8")
        self.using_cpu = True

    def _run(self, wav_path: Path) -> list[Segment]:
        segments, _info = self._load().transcribe(
            str(wav_path),
            language=self._language,
            multilingual=self._language is None,
            vad_filter=True,
            beam_size=5,
        )
        # `segments` é um gerador: a transcrição acontece de fato aqui.
        return [Segment(s.start, s.end, s.text.strip()) for s in segments]

    def transcribe(self, wav_path: Path) -> list[Segment]:
        if not wav_path.exists() or wav_path.stat().st_size <= 44:  # só o cabeçalho WAV
            return []
        try:
            return self._run(wav_path)
        except RuntimeError as e:  # ex.: "CUDA failed with error out of memory"
            if self.using_cpu:
                raise
            log.warning("Erro na GPU durante a transcrição (%s); repetindo na CPU", e)
            self._use_cpu()
            return self._run(wav_path)
````

- [ ] **Step 4: Rodar os testes e confirmar que passam**

Run: `pytest tests/test_transcriber.py -v`
Expected: PASS — 6 passed.

- [ ] **Step 5: Commit**

```bash
git add src/meet_notes/transcriber.py tests/test_transcriber.py
git commit -m "feat: transcrição local na GPU com reserva na CPU"
```

---

### Task 7: Pipeline de processamento

**Files:**
- Create: `src/meet_notes/pipeline.py`
- Test: `tests/test_pipeline.py`

**Interfaces:**
- Consumes: `Config` (Task 1); `merge`, `to_transcript_text`, `total_speech_seconds` (Task 2); `write_transcript`, `write_summary`, `base_name` (Task 3); `finalize_meta`, `load_cache`, `save_cache`, `META_FILE`, `ME_WAV`, `OTHERS_WAV` (Task 4); `SummaryError` (Task 5). O transcritor e o resumidor entram por protocolo (`transcribe(path) -> list[Segment]`, `summarize(text) -> Summary`).
- Produces:
  - `pipeline.MIN_SPEECH_S = 60.0`
  - `pipeline.STATUS_OK = "ok"`, `STATUS_PENDING = "resumo_pendente"`, `STATUS_NO_SPEECH = "sem_fala"`
  - `pipeline.PipelineResult(status: str, transcript_path: Path, summary_path: Path | None = None, message: str = "")`
  - `pipeline.Pipeline(config: Config, transcriber, summarizer)` com `process(session_dir: Path) -> PipelineResult`

- [ ] **Step 1: Escrever o teste que falha** em `tests/test_pipeline.py`

````python
from datetime import datetime

import pytest

from meet_notes.config import Config
from meet_notes.models import Segment, SessionMeta, Summary
from meet_notes.pipeline import STATUS_NO_SPEECH, STATUS_OK, STATUS_PENDING, Pipeline
from meet_notes.session import META_FILE, ME_WAV, OTHERS_WAV, new_session_dir, pending_sessions
from meet_notes.summarizer import SummaryError

START = datetime(2026, 12, 14, 14, 0)
END = datetime(2026, 12, 14, 15, 2)
LONG_OTHERS = [Segment(0.0, 50.0, "Precisamos fechar o orçamento."), Segment(60.0, 100.0, "Você envia?")]
LONG_MINE = [Segment(101.0, 105.0, "Envio na sexta.")]


class FakeTranscriber:
    def __init__(self, mine, others):
        self.by_name = {ME_WAV: mine, OTHERS_WAV: others}
        self.calls = 0

    def transcribe(self, wav_path):
        self.calls += 1
        return self.by_name[wav_path.name]


class FakeSummarizer:
    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.texts = []

    def summarize(self, text):
        self.texts.append(text)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


@pytest.fixture
def setup(tmp_path):
    def make(title=None, keep_audio=False):
        cfg = Config(output_dir=tmp_path / "Reuniões", keep_audio=keep_audio)
        session = new_session_dir(cfg.output_dir, START)
        SessionMeta(started_at=START, ended_at=END, title=title).save(session / META_FILE)
        (session / ME_WAV).write_bytes(b"wav")
        (session / OTHERS_WAV).write_bytes(b"wav")
        return cfg, session

    return make


def _md_files(cfg):
    return sorted(p.name for p in cfg.output_dir.glob("*.md"))


def test_success_writes_both_files_and_removes_session(setup):
    cfg, session = setup()
    summarizer = FakeSummarizer(Summary("Orçamento", "## Resumo geral\nOk."))
    result = Pipeline(cfg, FakeTranscriber(LONG_MINE, LONG_OTHERS), summarizer).process(session)
    assert result.status == STATUS_OK
    assert _md_files(cfg) == [
        "2026-12-14 14h00 - Orçamento - transcrição.md",
        "2026-12-14 14h00 - Orçamento.md",
    ]
    assert "[01:41] Você: Envio na sexta." in summarizer.texts[0]
    assert not session.exists()
    assert not (cfg.output_dir / "audio").exists()


def test_user_title_wins_over_suggested(setup):
    cfg, session = setup(title="Reunião com cliente")
    summarizer = FakeSummarizer(Summary("Orçamento", "x"))
    result = Pipeline(cfg, FakeTranscriber(LONG_MINE, LONG_OTHERS), summarizer).process(session)
    assert result.summary_path.name == "2026-12-14 14h00 - Reunião com cliente.md"


def test_keep_audio_moves_wavs(setup):
    cfg, session = setup(keep_audio=True)
    Pipeline(cfg, FakeTranscriber(LONG_MINE, LONG_OTHERS), FakeSummarizer(Summary("T", "x"))).process(session)
    assert sorted(p.name for p in (cfg.output_dir / "audio").iterdir()) == [
        "2026-12-14 14h00 - T - outros.wav",
        "2026-12-14 14h00 - T - voce.wav",
    ]


def test_keep_audio_never_overwrites_another_meeting(tmp_path):
    cfg = Config(output_dir=tmp_path / "Reuniões", keep_audio=True)
    for second, content in ((0, b"primeira"), (30, b"segunda")):
        start = START.replace(second=second)
        session = new_session_dir(cfg.output_dir, start)
        SessionMeta(started_at=start, ended_at=END).save(session / META_FILE)
        (session / ME_WAV).write_bytes(content)
        (session / OTHERS_WAV).write_bytes(content)
        Pipeline(cfg, FakeTranscriber(LONG_MINE, LONG_OTHERS), FakeSummarizer(Summary("T", "x"))).process(session)
    audio = cfg.output_dir / "audio"
    assert (audio / "2026-12-14 14h00 - T - voce.wav").read_bytes() == b"primeira"
    assert (audio / "2026-12-14 14h00 - T - voce (2).wav").read_bytes() == b"segunda"


def test_cleanup_failure_does_not_leave_session_pending(setup, monkeypatch):
    cfg, session = setup()

    def locked(path, ignore_errors=False):  # imita um arquivo preso por outro programa no Windows
        if not ignore_errors:
            raise PermissionError("[WinError 32] arquivo em uso")

    monkeypatch.setattr("meet_notes.pipeline.shutil.rmtree", locked)
    result = Pipeline(cfg, FakeTranscriber(LONG_MINE, LONG_OTHERS), FakeSummarizer(Summary("T", "x"))).process(session)
    assert result.status == STATUS_OK
    assert pending_sessions(cfg.output_dir) == []


def test_short_meeting_skips_summary(setup):
    cfg, session = setup()
    summarizer = FakeSummarizer()
    result = Pipeline(cfg, FakeTranscriber([Segment(0, 5, "oi")], []), summarizer).process(session)
    assert result.status == STATUS_NO_SPEECH
    assert summarizer.texts == []
    assert _md_files(cfg) == ["2026-12-14 14h00 - Reunião - transcrição.md"]
    assert not session.exists()


def test_summary_failure_keeps_session_and_reprocess_uses_cache(setup):
    cfg, session = setup()
    transcriber = FakeTranscriber(LONG_MINE, LONG_OTHERS)
    summarizer = FakeSummarizer(SummaryError("sem internet"), Summary("Orçamento", "x"))
    pipeline = Pipeline(cfg, transcriber, summarizer)

    first = pipeline.process(session)
    assert first.status == STATUS_PENDING
    assert first.message == "sem internet"
    assert session.exists() and (session / ME_WAV).exists()
    assert _md_files(cfg) == ["2026-12-14 14h00 - Reunião - transcrição.md"]
    assert SessionMeta.load(session / META_FILE).transcript_file == "2026-12-14 14h00 - Reunião - transcrição.md"

    pending_transcript = cfg.output_dir / "2026-12-14 14h00 - Reunião - transcrição.md"
    seen = []

    class CheckingSummarizer:
        def summarize(self, text):  # durante a nova tentativa, a transcrição pendente continua na pasta
            seen.append(pending_transcript.exists())
            return Summary("Orçamento", "x")

    pipeline = Pipeline(cfg, transcriber, CheckingSummarizer())
    second = pipeline.process(session)
    assert seen == [True]
    assert second.status == STATUS_OK
    assert transcriber.calls == 2  # só na primeira vez (uma por trilha)
    assert _md_files(cfg) == [
        "2026-12-14 14h00 - Orçamento - transcrição.md",
        "2026-12-14 14h00 - Orçamento.md",
    ]


def test_interrupted_session_without_end_time(setup):
    cfg, session = setup()
    SessionMeta(started_at=START).save(session / META_FILE)
    result = Pipeline(cfg, FakeTranscriber(LONG_MINE, LONG_OTHERS), FakeSummarizer(Summary("T", "x"))).process(session)
    assert result.status == STATUS_OK
````

- [ ] **Step 2: Rodar o teste e confirmar que falha**

Run: `pytest tests/test_pipeline.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'meet_notes.pipeline'`.

- [ ] **Step 3: Implementar** `src/meet_notes/pipeline.py`

````python
"""Orquestra: transcrever → juntar → resumir → gravar → limpar."""
from __future__ import annotations

import logging
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from meet_notes.config import Config
from meet_notes.merger import merge, to_transcript_text, total_speech_seconds
from meet_notes.models import Segment, Summary
from meet_notes.session import (
    META_FILE,
    ME_WAV,
    OTHERS_WAV,
    finalize_meta,
    load_cache,
    save_cache,
)
from meet_notes.summarizer import SummaryError
from meet_notes.writer import base_name, unique_path, write_summary, write_transcript

log = logging.getLogger(__name__)

MIN_SPEECH_S = 60.0

STATUS_OK = "ok"
STATUS_PENDING = "resumo_pendente"
STATUS_NO_SPEECH = "sem_fala"


class TranscriberLike(Protocol):
    def transcribe(self, wav_path: Path) -> list[Segment]: ...


class SummarizerLike(Protocol):
    def summarize(self, transcript_text: str) -> Summary: ...


@dataclass(frozen=True)
class PipelineResult:
    status: str
    transcript_path: Path
    summary_path: Path | None = None
    message: str = ""


class Pipeline:
    def __init__(
        self, config: Config, transcriber: TranscriberLike, summarizer: SummarizerLike
    ) -> None:
        self._config = config
        self._transcriber = transcriber
        self._summarizer = summarizer

    def process(self, session_dir: Path) -> PipelineResult:
        out = self._config.output_dir
        meta = finalize_meta(session_dir)

        cached = load_cache(session_dir)
        if cached:
            utterances, speech = cached
        else:
            mine = self._transcriber.transcribe(session_dir / ME_WAV)
            others = self._transcriber.transcribe(session_dir / OTHERS_WAV)
            utterances, speech = merge(mine, others), total_speech_seconds(mine, others)
            save_cache(session_dir, utterances, speech)

        if speech < MIN_SPEECH_S:
            self._drop_previous_transcript(meta)
            path = write_transcript(out, meta, meta.title, utterances)
            self._cleanup(session_dir, base_name(meta.started_at, meta.title))
            return PipelineResult(STATUS_NO_SPEECH, path, message="Nada relevante gravado.")

        try:
            summary = self._summarizer.summarize(to_transcript_text(utterances))
        except SummaryError as e:
            log.warning("Resumo pendente para %s: %s", session_dir.name, e)
            self._drop_previous_transcript(meta)
            path = write_transcript(out, meta, meta.title, utterances)
            meta.transcript_file = path.name
            meta.save(session_dir / META_FILE)
            return PipelineResult(STATUS_PENDING, path, message=str(e))

        title = meta.title or summary.title
        self._drop_previous_transcript(meta)
        transcript = write_transcript(out, meta, title, utterances)
        summary_path = write_summary(out, meta, title, summary.markdown, transcript)
        self._cleanup(session_dir, base_name(meta.started_at, title))
        return PipelineResult(STATUS_OK, transcript, summary_path)

    def _drop_previous_transcript(self, meta) -> None:
        """Apaga a transcrição de uma tentativa anterior sem resumo, logo antes de gravar a nova.

        Fica na pasta durante a chamada ao Claude, para não sumir se o app fechar no meio.
        """
        if meta.transcript_file:
            (self._config.output_dir / meta.transcript_file).unlink(missing_ok=True)

    def _cleanup(self, session_dir: Path, name: str) -> None:
        if self._config.keep_audio:
            audio_dir = self._config.output_dir / "audio"
            audio_dir.mkdir(parents=True, exist_ok=True)
            for wav, label in ((ME_WAV, "voce"), (OTHERS_WAV, "outros")):
                src = session_dir / wav
                if src.exists():
                    shutil.move(str(src), unique_path(audio_dir / f"{name} - {label}.wav"))
        # Sem sessao.json a sessão deixa de ser pendente, mesmo que a pasta não possa ser apagada
        # (no Windows, um antivírus pode estar segurando um arquivo).
        (session_dir / META_FILE).unlink(missing_ok=True)
        shutil.rmtree(session_dir, ignore_errors=True)
        if session_dir.exists():
            log.warning("Não deu para apagar a pasta da sessão %s; apague-a manualmente.", session_dir.name)
````

- [ ] **Step 4: Rodar os testes e confirmar que passam**

Run: `pytest tests/test_pipeline.py -v`
Expected: PASS — 8 passed.

- [ ] **Step 5: Commit**

```bash
git add src/meet_notes/pipeline.py tests/test_pipeline.py
git commit -m "feat: pipeline transcrever, resumir, gravar e limpar"
```

---

### Task 8: Gravação das duas trilhas

**Files:**
- Create: `src/meet_notes/recorder.py`
- Test: `tests/test_recorder.py`

**Interfaces:**
- Consumes: `ME_WAV`, `OTHERS_WAV` (Task 4).
- Produces:
  - Constantes `TARGET_RATE = 16000`, `GAP_PAD_S = 0.5`, `DEVICE_CHECK_S = 2.0`, `KIND_OTHERS = "outros"`, `KIND_ME = "voce"`
  - `recorder.DeviceInfo(id: str, name: str)` (frozen)
  - Protocolos `AudioSource` (`rate: int`, `read() -> np.ndarray` float32 mono, `close()`) e `AudioBackend` (`thread_context()`, `default_device(kind) -> DeviceInfo | None`, `open(kind, device) -> AudioSource`)
  - `recorder.NoAudioDeviceError(Exception)`
  - `recorder.TrackWriter(path)` com `feed(samples, rate, elapsed_end)`, `pad_to(seconds)`, `close(end_seconds)`, `frames_written`
  - `recorder.TrackRecorder(kind, path, backend, clock, t0)` com `open() -> bool`, `step()`, `close()`
  - `recorder.Recorder(backend, clock=time.monotonic, idle_sleep_s=0.02, open_timeout_s=10.0, stop_timeout_s=10.0)` com `start(session_dir) -> list[str]` (trilhas abertas; `NoAudioDeviceError` se nenhuma), `stop()`, `is_recording`

- [ ] **Step 1: Escrever o teste que falha** em `tests/test_recorder.py`

````python
import contextlib
import threading
import time
import wave

import numpy as np
import pytest

from meet_notes.recorder import (
    KIND_ME,
    KIND_OTHERS,
    TARGET_RATE,
    DeviceInfo,
    NoAudioDeviceError,
    Recorder,
    TrackRecorder,
    TrackWriter,
)
from meet_notes.session import ME_WAV, OTHERS_WAV


def _frames(path):
    with wave.open(str(path), "rb") as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, TARGET_RATE)
        return w.getnframes()


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class FakeSource:
    def __init__(self, rate=TARGET_RATE, fail=False):
        self.rate = rate
        self.fail = fail
        self.closed = False

    def read(self):
        if self.fail:
            raise RuntimeError("device gone")
        return np.full(int(self.rate * 0.1), 0.1, dtype=np.float32)  # 100 ms

    def close(self):
        self.closed = True


class FakeBackend:
    def __init__(self, devices=None, rate=TARGET_RATE):
        self.devices = devices if devices is not None else {
            KIND_OTHERS: DeviceInfo("spk1", "Alto-falantes"),
            KIND_ME: DeviceInfo("mic1", "Microfone"),
        }
        self.rate = rate
        self.opened = []

    def thread_context(self):
        return contextlib.nullcontext()

    def default_device(self, kind):
        return self.devices.get(kind)

    def open(self, kind, device):
        self.opened.append((kind, device.id))
        return FakeSource(self.rate)


def test_writer_resamples_48k_to_16k(tmp_path):
    w = TrackWriter(tmp_path / "a.wav")
    for i in range(10):  # 10 blocos de 100 ms a 48 kHz = 1 s
        w.feed(np.zeros(4800, dtype=np.float32), 48000, elapsed_end=(i + 1) * 0.1)
    w.close(end_seconds=1.0)
    assert abs(_frames(tmp_path / "a.wav") - TARGET_RATE) < 200


def test_writer_pads_gaps_but_not_jitter(tmp_path):
    w = TrackWriter(tmp_path / "a.wav")
    w.feed(np.zeros(1600, dtype=np.float32), TARGET_RATE, elapsed_end=0.1)
    w.feed(np.zeros(1600, dtype=np.float32), TARGET_RATE, elapsed_end=0.5)  # atraso de 0,3 s: ignora
    assert w.frames_written == 3200
    w.feed(np.zeros(1600, dtype=np.float32), TARGET_RATE, elapsed_end=3.1)  # lacuna de ~2,8 s: preenche
    assert w.frames_written == int(3.1 * TARGET_RATE)
    w.close(end_seconds=10.0)  # sem dados no fim: completa até o fim da gravação
    assert _frames(tmp_path / "a.wav") == 10 * TARGET_RATE


def test_track_switches_device_when_default_changes(tmp_path):
    clock, backend = FakeClock(), FakeBackend()
    track = TrackRecorder(KIND_OTHERS, tmp_path / OTHERS_WAV, backend, clock, t0=0.0)
    assert track.open()
    clock.t = 0.1
    track.step()
    backend.devices[KIND_OTHERS] = DeviceInfo("fone", "Fone de ouvido")
    clock.t = 2.5
    track.step()
    assert backend.opened == [(KIND_OTHERS, "spk1"), (KIND_OTHERS, "fone")]
    track.close()


def test_track_reopens_after_read_failure(tmp_path):
    clock, backend = FakeClock(), FakeBackend()
    track = TrackRecorder(KIND_ME, tmp_path / ME_WAV, backend, clock, t0=0.0)
    track.open()
    track._source.fail = True
    clock.t = 0.1
    track.step()  # falha: fecha a fonte
    assert track._source is None
    clock.t = 2.5
    track.step()  # verificação periódica reabre
    assert len(backend.opened) == 2
    clock.t = 10.0
    track.close()
    assert _frames(tmp_path / ME_WAV) == 10 * TARGET_RATE  # lacuna virou silêncio


def test_track_open_fails_without_device(tmp_path):
    track = TrackRecorder(KIND_ME, tmp_path / ME_WAV, FakeBackend(devices={}), FakeClock(), 0.0)
    assert track.open() is False
    track.close()
    assert not (tmp_path / ME_WAV).exists()


def test_recorder_records_both_tracks(tmp_path):
    rec = Recorder(FakeBackend(), idle_sleep_s=0.01)
    assert set(rec.start(tmp_path)) == {KIND_ME, KIND_OTHERS}
    assert rec.is_recording
    time.sleep(0.2)
    rec.stop()
    assert not rec.is_recording
    assert _frames(tmp_path / ME_WAV) > 0
    assert _frames(tmp_path / OTHERS_WAV) > 0


def test_recorder_with_only_microphone(tmp_path):
    rec = Recorder(FakeBackend(devices={KIND_ME: DeviceInfo("mic1", "Mic")}), idle_sleep_s=0.01)
    assert rec.start(tmp_path) == [KIND_ME]
    rec.stop()
    assert (tmp_path / ME_WAV).exists()
    assert not (tmp_path / OTHERS_WAV).exists()


def test_recorder_without_any_device(tmp_path):
    rec = Recorder(FakeBackend(devices={}), idle_sleep_s=0.01)
    with pytest.raises(NoAudioDeviceError):
        rec.start(tmp_path)
    assert not rec.is_recording


def _rec_threads():
    return [t for t in threading.enumerate() if t.name.startswith("rec-") and t.is_alive()]


class BlockingBackend(FakeBackend):
    """A primeira leitura de cada trilha fica presa até `release` (imita um driver travado)."""

    def __init__(self):
        super().__init__()
        self.release = threading.Event()

    def open(self, kind, device):
        source = super().open(kind, device)
        release, read = self.release, source.read
        source.read = lambda: (release.wait(5), read())[1]
        return source


def test_slow_thread_from_previous_session_never_resumes(tmp_path):
    backend = BlockingBackend()
    rec = Recorder(backend, idle_sleep_s=0.01, stop_timeout_s=0.05)
    (tmp_path / "s1").mkdir()
    (tmp_path / "s2").mkdir()
    rec.start(tmp_path / "s1")
    rec.stop()  # as threads da sessão 1 continuam presas na leitura
    old = _rec_threads()
    assert len(old) == 2
    rec.start(tmp_path / "s2")
    backend.release.set()
    for t in old:
        t.join(timeout=2)
    assert not any(t.is_alive() for t in old)
    rec.stop()


def test_track_opened_after_timeout_is_still_stopped(tmp_path):
    class SlowOthers(FakeBackend):
        def open(self, kind, device):
            source = super().open(kind, device)
            if kind == KIND_OTHERS:
                time.sleep(0.3)
                close = source.close
                source.close = lambda: (time.sleep(0.3), close())  # stop() precisa esperar por ela
            return source

    rec = Recorder(SlowOthers(), idle_sleep_s=0.01, open_timeout_s=0.05)
    assert rec.start(tmp_path) == [KIND_ME]
    time.sleep(0.4)  # agora a trilha "outros" também abriu
    rec.stop()
    assert _rec_threads() == []


def test_writer_close_releases_file_even_on_error(tmp_path):
    w = TrackWriter(tmp_path / "a.wav")

    def disk_full(seconds):
        raise OSError("disco cheio")

    w.pad_to = disk_full
    with pytest.raises(OSError):
        w.close(1.0)
    assert w._wav._file is None  # o arquivo foi fechado


def test_track_error_is_logged_and_file_closed(tmp_path, caplog, monkeypatch):
    def broken_feed(self, samples, rate, elapsed_end):
        raise ValueError("falha no soxr")

    monkeypatch.setattr(TrackWriter, "feed", broken_feed)
    rec = Recorder(FakeBackend(devices={KIND_ME: DeviceInfo("mic1", "Mic")}), idle_sleep_s=0.01)
    with caplog.at_level("ERROR"):
        rec.start(tmp_path)
        time.sleep(0.1)
        rec.stop()
    assert "parou de gravar" in caplog.text
    assert _frames(tmp_path / ME_WAV) == 0


def test_track_that_crashes_while_opening_is_logged_without_waiting(tmp_path, caplog):
    class BrokenSpeaker(FakeBackend):
        def default_device(self, kind):
            if kind == KIND_OTHERS:
                raise RuntimeError("Error 0x100000001")
            return super().default_device(kind)

    rec = Recorder(BrokenSpeaker(), idle_sleep_s=0.01)  # open_timeout_s padrão: 10 s
    started_at = time.monotonic()
    with caplog.at_level("ERROR"):
        assert rec.start(tmp_path) == [KIND_ME]
    assert time.monotonic() - started_at < 2
    assert "abrir a trilha outros" in caplog.text
    rec.stop()
````

- [ ] **Step 2: Rodar o teste e confirmar que falha**

Run: `pytest tests/test_recorder.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'meet_notes.recorder'`.

- [ ] **Step 3: Implementar** `src/meet_notes/recorder.py`

````python
"""Grava duas trilhas (Outros = som do PC, Você = microfone) em WAV 16 kHz mono.

A captura em si fica num backend (no Windows, `audio_backend_win.py`). Este módulo
cuida da conversão, das lacunas e da troca de dispositivo, e é testável em qualquer SO.
"""
from __future__ import annotations

import contextlib
import logging
import threading
import time
import wave
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import numpy as np
import soxr

from meet_notes.session import ME_WAV, OTHERS_WAV

log = logging.getLogger(__name__)

TARGET_RATE = 16000
GAP_PAD_S = 0.5  # lacunas maiores que isso viram silêncio, para manter a linha do tempo
DEVICE_CHECK_S = 2.0
KIND_OTHERS = "outros"
KIND_ME = "voce"
TRACK_FILES = {KIND_OTHERS: OTHERS_WAV, KIND_ME: ME_WAV}


@dataclass(frozen=True)
class DeviceInfo:
    id: str
    name: str


class AudioSource(Protocol):
    rate: int

    def read(self) -> np.ndarray:
        """Amostras float32 mono disponíveis agora (pode ser vazio). Falha se o dispositivo sumir."""

    def close(self) -> None: ...


class AudioBackend(Protocol):
    def thread_context(self) -> contextlib.AbstractContextManager: ...

    def default_device(self, kind: str) -> DeviceInfo | None: ...

    def open(self, kind: str, device: DeviceInfo) -> AudioSource: ...


class NoAudioDeviceError(Exception):
    pass


class TrackWriter:
    """Converte para 16 kHz mono int16, grava em disco e preenche lacunas com silêncio."""

    def __init__(self, path: Path) -> None:
        self._wav = wave.open(str(path), "wb")
        self._wav.setnchannels(1)
        self._wav.setsampwidth(2)
        self._wav.setframerate(TARGET_RATE)
        self._rate: int | None = None
        self._resampler: soxr.ResampleStream | None = None
        self.frames_written = 0

    def _write(self, samples: np.ndarray) -> None:
        pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2")
        self._wav.writeframes(pcm.tobytes())
        self.frames_written += len(pcm)

    def pad_to(self, seconds: float) -> None:
        missing = int(seconds * TARGET_RATE) - self.frames_written
        if missing > GAP_PAD_S * TARGET_RATE:
            self._write(np.zeros(missing, dtype=np.float32))

    def _flush_resampler(self) -> None:
        if self._resampler is not None:
            self._write(self._resampler.resample_chunk(np.zeros(0, dtype=np.float32), last=True))
            self._resampler = None

    def feed(self, samples: np.ndarray, rate: int, elapsed_end: float) -> None:
        """`elapsed_end`: segundos desde o início da gravação no fim deste bloco."""
        if len(samples) == 0:
            return
        if rate != self._rate:
            self._flush_resampler()
            self._rate = rate
            if rate != TARGET_RATE:
                self._resampler = soxr.ResampleStream(rate, TARGET_RATE, 1, dtype="float32")
        self.pad_to(elapsed_end - len(samples) / rate)
        samples = samples.astype(np.float32, copy=False)
        self._write(self._resampler.resample_chunk(samples) if self._resampler else samples)

    def close(self, end_seconds: float) -> None:
        try:
            self._flush_resampler()
            self.pad_to(end_seconds)
        finally:
            self._wav.close()  # fecha o arquivo mesmo com erro (ex.: disco cheio)


class TrackRecorder:
    """Uma trilha: abre o dispositivo padrão, lê, grava e troca de dispositivo se ele mudar."""

    def __init__(
        self,
        kind: str,
        path: Path,
        backend: AudioBackend,
        clock: Callable[[], float],
        t0: float,
    ) -> None:
        self.kind = kind
        self._path = path
        self._backend = backend
        self._clock = clock
        self._t0 = t0
        self._device: DeviceInfo | None = None
        self._source: AudioSource | None = None
        self._writer: TrackWriter | None = None
        self._last_check = clock()

    def open(self) -> bool:
        if not self._reopen():
            return False
        self._writer = TrackWriter(self._path)
        return True

    def _reopen(self) -> bool:
        self._close_source()
        device = self._backend.default_device(self.kind)
        if device is None:
            return False
        try:
            self._source = self._backend.open(self.kind, device)
        except Exception as e:
            log.warning("Não foi possível abrir %s (%s): %s", self.kind, device.name, e)
            return False
        if self._device is not None and device.id != self._device.id:
            log.info("Trilha %s trocou de dispositivo: %s -> %s", self.kind, self._device.name, device.name)
        self._device = device
        return True

    def _close_source(self) -> None:
        if self._source is not None:
            with contextlib.suppress(Exception):
                self._source.close()
            self._source = None

    def _check_device(self) -> None:
        device = self._backend.default_device(self.kind)
        if self._source is None or (device is not None and device.id != self._device.id):
            self._reopen()

    def step(self) -> None:
        now = self._clock()
        if now - self._last_check >= DEVICE_CHECK_S:
            self._last_check = now
            self._check_device()
        if self._source is None:
            return
        try:
            samples = self._source.read()
        except Exception as e:
            log.warning("Falha lendo %s: %s; vai reabrir", self.kind, e)
            self._close_source()
            return
        self._writer.feed(samples, self._source.rate, self._clock() - self._t0)

    def close(self) -> None:
        self._close_source()
        if self._writer is not None:
            self._writer.close(self._clock() - self._t0)


class Recorder:
    """Grava as duas trilhas em threads próprias."""

    def __init__(
        self,
        backend: AudioBackend,
        clock: Callable[[], float] = time.monotonic,
        idle_sleep_s: float = 0.02,
        open_timeout_s: float = 10.0,
        stop_timeout_s: float = 10.0,
    ) -> None:
        self._backend = backend
        self._clock = clock
        self._idle_sleep_s = idle_sleep_s
        self._open_timeout_s = open_timeout_s
        self._stop_timeout_s = stop_timeout_s
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []

    @property
    def is_recording(self) -> bool:
        return bool(self._threads)

    def start(self, session_dir: Path) -> list[str]:
        """Começa a gravar. Devolve as trilhas abertas; erro se nenhuma abriu."""
        # Um Event novo por sessão: uma thread antiga que demorou a parar nunca volta a gravar.
        stop = self._stop = threading.Event()
        t0 = self._clock()
        opened: dict[str, bool] = {}
        ready = {kind: threading.Event() for kind in TRACK_FILES}

        def run(kind: str) -> None:
            try:
                with self._backend.thread_context():
                    track = TrackRecorder(kind, session_dir / TRACK_FILES[kind], self._backend, self._clock, t0)
                    try:
                        opened[kind] = track.open()
                    except Exception:
                        log.exception("Não foi possível abrir a trilha %s", kind)
                        opened[kind] = False
                    ready[kind].set()
                    if opened[kind]:
                        self._record(kind, track, stop)
            except Exception:  # ex.: falha ao inicializar o COM da thread
                log.exception("Erro na thread da trilha %s", kind)
            finally:
                ready[kind].set()  # start() nunca fica esperando à toa

        threads = [threading.Thread(target=run, args=(k,), name=f"rec-{k}", daemon=True) for k in TRACK_FILES]
        for t in threads:
            t.start()
        for kind, event in ready.items():
            event.wait(self._open_timeout_s)

        started = [k for k in TRACK_FILES if opened.get(k)]
        # Guarda todas: uma trilha que abriu depois do tempo limite também é parada e esperada.
        self._threads = threads
        if not started:
            self.stop()
            raise NoAudioDeviceError("Nenhum dispositivo de áudio disponível (som do PC nem microfone).")
        return started

    def _record(self, kind: str, track: TrackRecorder, stop: threading.Event) -> None:
        try:
            while not stop.is_set():
                track.step()
                time.sleep(self._idle_sleep_s)
        except Exception:
            log.exception("A trilha %s parou de gravar por um erro", kind)
        finally:
            try:
                track.close()
            except Exception:
                log.exception("Erro ao fechar a trilha %s", kind)

    def stop(self) -> None:
        self._stop.set()
        for t in self._threads:
            t.join(timeout=self._stop_timeout_s)
            if t.is_alive():
                log.warning("A thread %s não terminou a tempo", t.name)
        self._threads = []
````

- [ ] **Step 4: Rodar os testes e confirmar que passam**

Run: `pytest tests/test_recorder.py -v`
Expected: PASS — 13 passed.

- [ ] **Step 5: Commit**

```bash
git add src/meet_notes/recorder.py tests/test_recorder.py
git commit -m "feat: gravação das trilhas com lacunas e troca de dispositivo"
```

---

### Task 9: Controlador do app

**Files:**
- Create: `src/meet_notes/controller.py`
- Test: `tests/test_controller.py`

**Interfaces:**
- Consumes: `Config`, `SessionMeta` (Task 1); `new_session_dir`, `pending_sessions`, `META_FILE` (Task 4); `PipelineResult` e status (Task 7); `NoAudioDeviceError` (Task 8).
- Produces:
  - Protocolo `Notifier`: `info(title, message, open_path: Path | None = None)`, `error(title, message)`
  - `controller.Controller(config, recorder, pipeline, notifier, ask_title: Callable[[], str | None], now=datetime.now, run_async=<thread>)` com `toggle()`, `start()`, `stop()`, `pending() -> list[Path]`, `process_pending()`, `is_recording`, `is_busy`, `wait_idle(poll_s=0.5)`, e o gancho `on_change: Callable[[], None]`

- [ ] **Step 1: Escrever o teste que falha** em `tests/test_controller.py`

````python
import threading
import time
from datetime import datetime
from pathlib import Path

import pytest

from meet_notes.config import Config
from meet_notes.controller import Controller
from meet_notes.models import SessionMeta
from meet_notes.pipeline import STATUS_NO_SPEECH, STATUS_OK, STATUS_PENDING, PipelineResult
from meet_notes.recorder import KIND_ME, KIND_OTHERS, NoAudioDeviceError
from meet_notes.session import META_FILE, PENDING_DIR, new_session_dir


class FakeRecorder:
    def __init__(self, tracks=(KIND_OTHERS, KIND_ME), error=None):
        self.tracks = list(tracks)
        self.error = error
        self.started, self.stopped = [], 0

    def start(self, session_dir):
        if self.error:
            raise self.error
        self.started.append(session_dir)
        return self.tracks

    def stop(self):
        self.stopped += 1


class FakePipeline:
    def __init__(self, status=STATUS_OK, error=None):
        self.status, self.error, self.processed = status, error, []

    def process(self, session_dir):
        self.processed.append(session_dir)
        if self.error:
            raise self.error
        return PipelineResult(self.status, Path("t.md"), Path("r.md"), message="sem internet")


class FakeNotifier:
    def __init__(self):
        self.events = []

    def info(self, title, message, open_path=None):
        self.events.append(("info", title, open_path))

    def error(self, title, message):
        self.events.append(("error", title, None))


class Clock:
    def __init__(self):
        self.t = datetime(2026, 12, 14, 14, 0)

    def __call__(self):
        return self.t


@pytest.fixture
def make(tmp_path):
    def _make(recorder=None, pipeline=None, title="Kickoff"):
        clock = Clock()
        ctrl = Controller(
            Config(output_dir=tmp_path),
            recorder or FakeRecorder(),
            pipeline or FakePipeline(),
            FakeNotifier(),
            ask_title=lambda: title,
            now=clock,
            run_async=lambda fn: fn(),  # síncrono nos testes
        )
        return ctrl, clock

    return _make


def test_toggle_starts_and_stops_and_processes(make):
    ctrl, clock = make()
    ctrl.toggle()
    assert ctrl.is_recording
    session = ctrl._recorder.started[0]
    clock.t = datetime(2026, 12, 14, 15, 2)
    ctrl.toggle()
    assert not ctrl.is_recording
    assert ctrl._recorder.stopped == 1
    assert ctrl._pipeline.processed == [session]
    meta = SessionMeta.load(session / META_FILE)
    assert meta.ended_at == datetime(2026, 12, 14, 15, 2)
    assert meta.title == "Kickoff"
    assert meta.partial is False
    assert ctrl._notifier.events[-1] == ("info", "Resumo pronto", Path("r.md"))


def test_blank_title_is_not_saved(make):
    ctrl, _ = make(title="   ")
    ctrl.start()
    session = ctrl._recorder.started[0]
    ctrl.stop()
    assert SessionMeta.load(session / META_FILE).title is None


def test_partial_recording_is_flagged(make):
    ctrl, _ = make(recorder=FakeRecorder(tracks=[KIND_ME]))
    ctrl.start()
    session = ctrl._recorder.started[0]
    assert ctrl._notifier.events[0][:2] == ("error", "Gravação parcial")
    ctrl.stop()
    assert SessionMeta.load(session / META_FILE).partial is True


def test_no_device_cleans_up(make, tmp_path):
    ctrl, _ = make(recorder=FakeRecorder(error=NoAudioDeviceError("nada")))
    ctrl.start()
    assert not ctrl.is_recording
    assert list((tmp_path / PENDING_DIR).iterdir()) == []
    assert ctrl._notifier.events == [("error", "Não foi possível gravar", None)]


def test_pending_summary_notifies_error(make):
    ctrl, _ = make(pipeline=FakePipeline(status=STATUS_PENDING))
    ctrl.start()
    ctrl.stop()
    assert ctrl._notifier.events[-1][:2] == ("error", "Resumo pendente")


def test_no_speech_notifies_info(make):
    ctrl, _ = make(pipeline=FakePipeline(status=STATUS_NO_SPEECH))
    ctrl.start()
    ctrl.stop()
    assert ctrl._notifier.events[-1] == ("info", "Nada relevante gravado", Path("t.md"))


def test_pipeline_crash_is_reported(make):
    ctrl, _ = make(pipeline=FakePipeline(error=RuntimeError("boom")))
    ctrl.start()
    ctrl.stop()
    assert ctrl._notifier.events[-1][:2] == ("error", "Erro ao processar a reunião")


def test_pending_excludes_current_recording_and_processes_others(make, tmp_path):
    ctrl, _ = make()
    old = new_session_dir(tmp_path, datetime(2026, 12, 13, 10, 0))
    SessionMeta(started_at=datetime(2026, 12, 13, 10, 0)).save(old / META_FILE)
    ctrl.start()
    assert ctrl.pending() == [old]
    ctrl.process_pending()
    assert ctrl._pipeline.processed == [old]


def _controller(tmp_path, recorder, pipeline, ask_title=lambda: None, run_async=lambda fn: fn()):
    return Controller(
        Config(output_dir=tmp_path), recorder, pipeline, FakeNotifier(),
        ask_title=ask_title, now=Clock(), run_async=run_async,
    )


def test_just_stopped_session_is_not_pending_while_title_dialog_is_open(tmp_path):
    deferred = []
    recorder, pipeline = FakeRecorder(), FakePipeline()
    ctrl = _controller(tmp_path, recorder, pipeline, run_async=deferred.append)
    ctrl.start()
    ctrl.stop()
    assert ctrl.pending() == []  # diálogo de título ainda aberto
    deferred.pop()()  # o usuário responde; processa
    assert pipeline.processed == recorder.started
    # O FakePipeline não apaga a sessão: depois de processada, ela deixa de estar "ocupada".
    assert ctrl.pending() == recorder.started


def test_new_session_is_not_pending_while_devices_open(tmp_path):
    seen = []

    class SlowRecorder(FakeRecorder):
        def start(self, session_dir):
            seen.append(ctrl.pending())
            return super().start(session_dir)

    ctrl = _controller(tmp_path, SlowRecorder(), FakePipeline())
    ctrl.start()
    assert seen == [[]]


def test_title_dialog_failure_still_processes(tmp_path):
    def broken_dialog():
        raise RuntimeError("tkinter indisponível")

    recorder, pipeline = FakeRecorder(), FakePipeline()
    ctrl = _controller(tmp_path, recorder, pipeline, ask_title=broken_dialog)
    ctrl.start()
    ctrl.stop()
    assert pipeline.processed == recorder.started
    assert ctrl.pending() == recorder.started  # não ficou presa como "ocupada"


def test_concurrent_start_creates_one_session(tmp_path):
    class SlowRecorder(FakeRecorder):
        def start(self, session_dir):
            time.sleep(0.1)
            return super().start(session_dir)

    recorder = SlowRecorder()
    ctrl = _controller(tmp_path, recorder, FakePipeline())
    threads = [threading.Thread(target=ctrl.start) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(recorder.started) == 1


def test_is_busy_until_processing_ends(tmp_path):
    deferred = []
    ctrl = _controller(tmp_path, FakeRecorder(), FakePipeline(), run_async=deferred.append)
    assert not ctrl.is_busy
    ctrl.start()
    ctrl.stop()
    assert ctrl.is_busy
    waiter = threading.Thread(target=ctrl.wait_idle, kwargs={"poll_s": 0.01})
    waiter.start()
    deferred.pop()()
    waiter.join(timeout=2)
    assert not waiter.is_alive() and not ctrl.is_busy
````

- [ ] **Step 2: Rodar o teste e confirmar que falha**

Run: `pytest tests/test_controller.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'meet_notes.controller'`.

- [ ] **Step 3: Implementar** `src/meet_notes/controller.py`

````python
"""Lógica do app (iniciar/parar, processar, pendências), sem nada de interface."""
from __future__ import annotations

import logging
import shutil
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Protocol

from meet_notes.config import Config
from meet_notes.models import SessionMeta
from meet_notes.pipeline import STATUS_NO_SPEECH, STATUS_OK, PipelineResult
from meet_notes.recorder import NoAudioDeviceError
from meet_notes.session import META_FILE, new_session_dir, pending_sessions

log = logging.getLogger(__name__)


class Notifier(Protocol):
    def info(self, title: str, message: str, open_path: Path | None = None) -> None: ...

    def error(self, title: str, message: str) -> None: ...


class RecorderLike(Protocol):
    def start(self, session_dir: Path) -> list[str]: ...

    def stop(self) -> None: ...


class PipelineLike(Protocol):
    def process(self, session_dir: Path) -> PipelineResult: ...


def _run_in_thread(fn: Callable[[], None]) -> None:
    threading.Thread(target=fn, daemon=True).start()


class Controller:
    def __init__(
        self,
        config: Config,
        recorder: RecorderLike,
        pipeline: PipelineLike,
        notifier: Notifier,
        ask_title: Callable[[], str | None],
        now: Callable[[], datetime] = datetime.now,
        run_async: Callable[[Callable[[], None]], None] = _run_in_thread,
    ) -> None:
        self._config = config
        self._recorder = recorder
        self._pipeline = pipeline
        self._notifier = notifier
        self._ask_title = ask_title
        self._now = now
        self._run_async = run_async
        self._session: Path | None = None
        self._partial = False
        self._busy: set[Path] = set()
        self._state_lock = threading.RLock()  # atalho e menu da bandeja chamam de threads diferentes
        self._process_lock = threading.Lock()
        self.on_change: Callable[[], None] = lambda: None

    @property
    def is_recording(self) -> bool:
        return self._session is not None

    @property
    def is_busy(self) -> bool:
        """Alguma reunião está esperando o título ou sendo processada."""
        return bool(self._busy)

    def wait_idle(self, poll_s: float = 0.5) -> None:
        """Espera terminar todo processamento em andamento (usado ao sair do app)."""
        while self.is_busy:
            time.sleep(poll_s)

    def toggle(self) -> None:
        if self.is_recording:
            self.stop()
        else:
            self.start()

    def start(self) -> None:
        with self._state_lock:
            if self.is_recording:
                return
            now = self._now()
            session = new_session_dir(self._config.output_dir, now)
            SessionMeta(started_at=now).save(session / META_FILE)
            self._session = session  # já antes de abrir os dispositivos: não aparece como pendente
            try:
                tracks = self._recorder.start(session)
            except NoAudioDeviceError as e:
                self._session = None
                shutil.rmtree(session, ignore_errors=True)
                self._notifier.error("Não foi possível gravar", str(e))
                return
            self._partial = len(tracks) < 2
            if self._partial:
                self._notifier.error("Gravação parcial", f"Só foi possível gravar: {', '.join(tracks)}.")
            else:
                self._notifier.info("Gravando…", "Aperte o atalho de novo para parar.")
        self.on_change()

    def stop(self) -> None:
        with self._state_lock:
            if not self.is_recording:
                return
            session = self._session
            self._busy.add(session)  # até o fim do processamento, não é "pendente"
            self._session = None
            self._recorder.stop()
            try:
                meta = SessionMeta.load(session / META_FILE)
                meta.ended_at = self._now()
                meta.partial = self._partial
                meta.save(session / META_FILE)
            except Exception:  # o pipeline deduz o fim pelos arquivos de áudio
                log.exception("Falha ao registrar o fim da sessão %s", session.name)
        self.on_change()
        self._run_async(lambda: self._finish(session))

    def _finish(self, session: Path) -> None:
        try:
            title = (self._ask_title() or "").strip()
            if title:
                meta = SessionMeta.load(session / META_FILE)
                meta.title = title
                meta.save(session / META_FILE)
        except Exception:  # segue sem título: o Claude sugere um
            log.exception("Falha ao registrar o título de %s", session.name)
        self._notifier.info("Processando…", "Transcrevendo e resumindo a reunião.")
        self._process(session)  # tira a sessão de _busy ao terminar

    def pending(self) -> list[Path]:
        with self._state_lock:
            return [
                p for p in pending_sessions(self._config.output_dir, exclude=self._session) if p not in self._busy
            ]

    def process_pending(self) -> None:
        with self._state_lock:
            sessions = self.pending()
            self._busy.update(sessions)
        for session in sessions:
            self._run_async(lambda s=session: self._process(s))

    def _process(self, session: Path) -> None:
        self._busy.add(session)
        try:
            with self._process_lock:  # uma reunião por vez (GPU e memória)
                result = self._pipeline.process(session)
        except Exception:
            log.exception("Falha ao processar %s", session.name)
            self._notifier.error(
                "Erro ao processar a reunião",
                "O áudio continua salvo. Use 'Reprocessar reuniões pendentes' no menu.",
            )
            return
        finally:
            self._busy.discard(session)
            self.on_change()
        if result.status == STATUS_OK:
            self._notifier.info("Resumo pronto", result.summary_path.name, open_path=result.summary_path)
        elif result.status == STATUS_NO_SPEECH:
            self._notifier.info("Nada relevante gravado", "Só a transcrição foi salva.", open_path=result.transcript_path)
        else:
            self._notifier.error(
                "Resumo pendente",
                f"{result.message} A transcrição foi salva; use 'Reprocessar reuniões pendentes' depois.",
            )
````

- [ ] **Step 4: Rodar os testes e confirmar que passam**

Run: `pytest tests/test_controller.py -v`
Expected: PASS — 13 passed.

- [ ] **Step 5: Commit**

```bash
git add src/meet_notes/controller.py tests/test_controller.py
git commit -m "feat: controlador de gravação, título e pendências"
```

---

### Task 10: Leitura das reuniões salvas

**Files:**
- Create: `src/meet_notes/library.py`
- Test: `tests/test_library.py`

**Interfaces:**
- Consumes: `merger.normalize` (Task 2). Os nomes de arquivo gerados pelo `writer` (Task 3): resumo `<id>.md`, transcrição `<base> - transcrição.md` (e `<base> - transcrição (2).md` quando duplicado).
- Produces:
  - `library.MeetingNotFound(Exception)`
  - `library.MeetingInfo(id: str, date: str, title: str, has_summary: bool)` (frozen); `id` é `"AAAA-MM-DD HHhMM - Título"`
  - `library.list_meetings(out_dir: Path, limit: int = 20) -> list[MeetingInfo]` (mais recentes primeiro)
  - `library.read_summary(out_dir: Path, meeting_id: str) -> str` e `library.read_transcript(out_dir: Path, meeting_id: str) -> str` (levantam `MeetingNotFound`; só aceitam ids que existem no índice, o que impede ler fora da pasta)
  - `library.search(out_dir: Path, term: str, limit: int = 50) -> list[dict[str, str]]` com chaves `reuniao_id` e `fala`

- [ ] **Step 1: Escrever o teste que falha** em `tests/test_library.py`

````python
import pytest

from meet_notes.library import (
    MeetingInfo,
    MeetingNotFound,
    list_meetings,
    read_summary,
    read_transcript,
    search,
)


@pytest.fixture
def out_dir(tmp_path):
    files = {
        "2026-12-14 14h00 - Orçamento.md": "# Reunião: Orçamento\nresumo A",
        "2026-12-14 14h00 - Orçamento - transcrição.md": (
            "# Transcrição: Orçamento\n\n[00:01] Outros: O orçamento é de 50 mil.\n[00:05] Você: Ok."
        ),
        "2026-12-14 14h00 - Orçamento (2).md": "resumo B",
        "2026-12-14 14h00 - Orçamento - transcrição (2).md": "[00:02] Outros: Outro ORCAMENTO aqui.",
        "2026-12-15 09h30 - Reunião - transcrição.md": "[00:03] Outros: Sem resumo ainda.",
        "README.md": "não é reunião",
    }
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    (tmp_path / ".em-andamento").mkdir()
    return tmp_path


def test_list_meetings_newest_first(out_dir):
    assert list_meetings(out_dir) == [
        MeetingInfo("2026-12-15 09h30 - Reunião", "15/12/2026 09h30", "Reunião", has_summary=False),
        MeetingInfo("2026-12-14 14h00 - Orçamento (2)", "14/12/2026 14h00", "Orçamento (2)", has_summary=True),
        MeetingInfo("2026-12-14 14h00 - Orçamento", "14/12/2026 14h00", "Orçamento", has_summary=True),
    ]


def test_list_meetings_limit_and_missing_dir(out_dir, tmp_path):
    assert len(list_meetings(out_dir, limit=1)) == 1
    assert list_meetings(tmp_path / "nao-existe") == []


def test_read_summary_and_transcript(out_dir):
    assert read_summary(out_dir, "2026-12-14 14h00 - Orçamento") == "# Reunião: Orçamento\nresumo A"
    assert read_summary(out_dir, "2026-12-14 14h00 - Orçamento (2)") == "resumo B"
    assert "50 mil" in read_transcript(out_dir, "2026-12-14 14h00 - Orçamento")
    assert "ORCAMENTO" in read_transcript(out_dir, "2026-12-14 14h00 - Orçamento (2)")


def test_read_errors(out_dir):
    with pytest.raises(MeetingNotFound, match="ainda não tem resumo"):
        read_summary(out_dir, "2026-12-15 09h30 - Reunião")
    with pytest.raises(MeetingNotFound, match="não encontrada"):
        read_transcript(out_dir, "../../segredo")


def test_search_ignores_case_and_accents(out_dir):
    assert search(out_dir, "orcamento") == [
        {"reuniao_id": "2026-12-14 14h00 - Orçamento (2)", "fala": "[00:02] Outros: Outro ORCAMENTO aqui."},
        {"reuniao_id": "2026-12-14 14h00 - Orçamento", "fala": "[00:01] Outros: O orçamento é de 50 mil."},
    ]
    assert search(out_dir, "orçamento", limit=1) == [
        {"reuniao_id": "2026-12-14 14h00 - Orçamento (2)", "fala": "[00:02] Outros: Outro ORCAMENTO aqui."}
    ]
    assert search(out_dir, "  ") == []
    assert search(out_dir, "orcamento", limit=0) == []
````

- [ ] **Step 2: Rodar o teste e confirmar que falha**

Run: `pytest tests/test_library.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'meet_notes.library'`.

- [ ] **Step 3: Implementar** `src/meet_notes/library.py`

````python
"""Leitura das reuniões já salvas na pasta de saída (usado pelo servidor MCP). Só leitura."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from meet_notes.merger import normalize

# "2026-12-14 14h00 - Título - transcrição (2).md" -> id "2026-12-14 14h00 - Título (2)"
_TRANSCRIPT = re.compile(r"^(?P<base>.+) - transcrição(?P<dup> \(\d+\))?\.md$")
_ID = re.compile(r"^(?P<y>\d{4})-(?P<m>\d{2})-(?P<d>\d{2}) (?P<hh>\d{2})h(?P<mm>\d{2}) - (?P<title>.+)$")


class MeetingNotFound(Exception):
    pass


@dataclass(frozen=True)
class MeetingInfo:
    id: str
    date: str  # "14/12/2026 14h00"
    title: str
    has_summary: bool


@dataclass
class _Files:
    summary: Path | None = None
    transcript: Path | None = None


def _index(out_dir: Path) -> dict[str, _Files]:
    index: dict[str, _Files] = {}
    if not out_dir.is_dir():
        return index
    for path in out_dir.glob("*.md"):
        match = _TRANSCRIPT.match(path.name)
        if match:
            meeting_id = match["base"] + (match["dup"] or "")
            index.setdefault(meeting_id, _Files()).transcript = path
        elif _ID.match(path.stem):
            index.setdefault(path.stem, _Files()).summary = path
    return {k: v for k, v in index.items() if _ID.match(k)}


def list_meetings(out_dir: Path, limit: int = 20) -> list[MeetingInfo]:
    """Mais recentes primeiro."""
    result = []
    for meeting_id, files in sorted(_index(out_dir).items(), reverse=True)[: max(limit, 0)]:
        m = _ID.match(meeting_id)
        result.append(
            MeetingInfo(
                id=meeting_id,
                date=f"{m['d']}/{m['m']}/{m['y']} {m['hh']}h{m['mm']}",
                title=m["title"],
                has_summary=files.summary is not None,
            )
        )
    return result


def _files(out_dir: Path, meeting_id: str) -> _Files:
    files = _index(out_dir).get(meeting_id)
    if files is None:
        raise MeetingNotFound(f"Reunião não encontrada: {meeting_id!r}. Use listar_reunioes para ver os ids.")
    return files


def read_summary(out_dir: Path, meeting_id: str) -> str:
    files = _files(out_dir, meeting_id)
    if files.summary is None:
        raise MeetingNotFound(f"A reunião {meeting_id!r} ainda não tem resumo; leia a transcrição.")
    return files.summary.read_text(encoding="utf-8")


def read_transcript(out_dir: Path, meeting_id: str) -> str:
    files = _files(out_dir, meeting_id)
    if files.transcript is None:
        raise MeetingNotFound(f"A reunião {meeting_id!r} não tem transcrição salva.")
    return files.transcript.read_text(encoding="utf-8")


def search(out_dir: Path, term: str, limit: int = 50) -> list[dict[str, str]]:
    """Falas das transcrições que contêm o termo (sem diferenciar maiúsculas e acentos)."""
    needle = normalize(term)
    if not needle or limit <= 0:
        return []
    hits: list[dict[str, str]] = []
    for meeting_id, files in sorted(_index(out_dir).items(), reverse=True):
        if files.transcript is None:
            continue
        for line in files.transcript.read_text(encoding="utf-8").splitlines():
            if line.startswith("[") and needle in normalize(line):
                hits.append({"reuniao_id": meeting_id, "fala": line})
                if len(hits) >= limit:
                    return hits
    return hits
````

- [ ] **Step 4: Rodar os testes e confirmar que passam**

Run: `pytest tests/test_library.py -v`
Expected: PASS — 5 passed.

- [ ] **Step 5: Commit**

```bash
git add src/meet_notes/library.py tests/test_library.py
git commit -m "feat: leitura e busca das reuniões salvas"
```

---

### Task 11: Servidor MCP "reunioes"

**Files:**
- Create: `src/meet_notes/mcp_server.py`
- Test: `tests/test_mcp_server.py`

**Interfaces:**
- Consumes: `library` (Task 10); `default_config_path`, `load_config` (Task 1). SDK MCP 2.x: `from mcp.server import MCPServer`, `from mcp.server.mcpserver.exceptions import ToolError`, `from mcp.types import ToolAnnotations` (campos em snake_case: `read_only_hint`...). Em processo, `await server.call_tool(...)` devolve `CallToolResult` (com `.content` e `.structured_content`) e propaga `ToolError`; pelo stdio, o erro chega ao cliente como resultado com `is_error=True`.
- Produces:
  - `mcp_server.create_server(out_dir: Path) -> MCPServer` com as ferramentas `listar_reunioes(limite=20)`, `ler_resumo(reuniao_id)`, `ler_transcricao(reuniao_id)`, `buscar(termo, limite=50)`
  - `mcp_server.main()` (comando `meet-notes-mcp`, ou `python -m meet_notes.mcp_server`), transporte stdio

- [ ] **Step 1: Escrever o teste que falha** em `tests/test_mcp_server.py`

````python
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
````

- [ ] **Step 2: Rodar o teste e confirmar que falha**

Run: `pytest tests/test_mcp_server.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'meet_notes.mcp_server'`.

- [ ] **Step 3: Implementar** `src/meet_notes/mcp_server.py`

````python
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
````

- [ ] **Step 4: Rodar os testes e confirmar que passam**

Run: `pytest tests/test_mcp_server.py -v`
Expected: PASS — 5 passed.

- [ ] **Step 5: Commit**

```bash
git add src/meet_notes/mcp_server.py tests/test_mcp_server.py
git commit -m "feat: servidor MCP somente leitura para as reuniões"
```

---

### Task 12: Integração com o Windows, ponto de entrada e documentação

Estes módulos dependem de bibliotecas que só existem no Windows (WASAPI, bandeja, notificações). Não há teste unitário para eles; a verificação é o teste de integração e o checklist manual no notebook.

**Files:**
- Create: `src/meet_notes/audio_backend_win.py`
- Create: `src/meet_notes/windows_ui.py`
- Create: `src/meet_notes/__main__.py`
- Create: `tests/test_integration.py`
- Create: `README.md`
- Create: `config.example.toml`

**Interfaces:**
- Consumes: tudo das Tasks 1–11. Em especial `recorder.DeviceInfo`, `KIND_OTHERS` (Task 8), `Controller` (Task 9), `ClaudeCodeSummarizer` (Task 5), `default_claude_work_dir` (Task 1), `Transcriber` (Task 6), `Pipeline` (Task 7).
- Produces:
  - `audio_backend_win.WindowsAudioBackend` (implementa `AudioBackend`; "Outros" = loopback do alto-falante padrão, "Você" = microfone padrão; captura a 48 kHz e mistura os canais)
  - `windows_ui.ToastNotifier` (implementa `Notifier`), `windows_ui.ask_title(timeout_s=60) -> str | None`, `windows_ui.run_tray(config, controller, notifier) -> None`
  - `__main__.main()` (também exposto como o comando `meet-notes`)

- [ ] **Step 1: Escrever o teste de integração** em `tests/test_integration.py`

Ele gera duas falas com o sintetizador de voz do Windows (`pyttsx3`) e passa tudo pelo pipeline com o Whisper `tiny` de verdade e um resumidor simulado. Em outros sistemas, ou sem `pyttsx3`, é pulado.

````python
"""Pipeline completo com o Whisper de verdade (modelo tiny) e resumo simulado.

Roda com: pytest -m integration
Gera as vozes com o sintetizador do Windows (pyttsx3); em outros sistemas é pulado.
"""
from datetime import datetime

import pytest

from meet_notes import pipeline as pipeline_module
from meet_notes.config import Config
from meet_notes.models import SessionMeta, Summary
from meet_notes.pipeline import STATUS_OK, Pipeline
from meet_notes.session import META_FILE, ME_WAV, OTHERS_WAV, new_session_dir
from meet_notes.transcriber import Transcriber

pytestmark = pytest.mark.integration
pyttsx3 = pytest.importorskip("pyttsx3")
pytest.importorskip("faster_whisper")

START = datetime(2026, 12, 14, 14, 0)
END = datetime(2026, 12, 14, 14, 1)


def _speak(text, path):
    engine = pyttsx3.init()
    engine.save_to_file(text, str(path))
    engine.runAndWait()


class FakeSummarizer:
    def __init__(self):
        self.text = None

    def summarize(self, text):
        self.text = text
        return Summary("Relatório semanal", "## Resumo geral\nTeste.")


def test_end_to_end_with_real_whisper(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline_module, "MIN_SPEECH_S", 0.0)
    cfg = Config(output_dir=tmp_path / "Reuniões")
    session = new_session_dir(cfg.output_dir, START)
    SessionMeta(started_at=START, ended_at=END).save(session / META_FILE)
    _speak("Good morning. Can you send the weekly report by Friday?", session / OTHERS_WAV)
    _speak("Sure, I will send the report on Friday.", session / ME_WAV)

    summarizer = FakeSummarizer()
    result = Pipeline(cfg, Transcriber("tiny", "tiny", None), summarizer).process(session)

    assert result.status == STATUS_OK
    assert "Outros:" in summarizer.text and "Você:" in summarizer.text
    assert "report" in summarizer.text.lower()
    assert result.summary_path.exists() and result.transcript_path.exists()
````

- [ ] **Step 2: Implementar** `src/meet_notes/audio_backend_win.py`

A biblioteca `soundcard` (0.4.6+) devolve zeros quando o loopback fica em silêncio, então a leitura nunca trava. Cada thread de gravação inicializa o COM por conta própria.

````python
"""Captura de áudio no Windows (WASAPI, via biblioteca soundcard). Só funciona no Windows."""
from __future__ import annotations

import contextlib
import ctypes
import logging
from collections.abc import Iterator

import numpy as np

# Importar aqui, na thread principal, ANTES de qualquer CoInitializeEx: ao ser importada, a
# soundcard inicializa o COM e trata S_FALSE ("já inicializado") como erro. Importada dentro
# de uma thread de gravação (que já chamou CoInitializeEx), ela falharia sempre.
import soundcard as sc

from meet_notes.recorder import KIND_OTHERS, DeviceInfo

log = logging.getLogger(__name__)

CAPTURE_RATE = 48000
BUFFER_FRAMES = CAPTURE_RATE // 2  # 0,5 s de folga no buffer do WASAPI
READ_FRAMES = CAPTURE_RATE // 10  # cada leitura espera 100 ms de áudio (ritmo real)
COINIT_MULTITHREADED = 0x0


@contextlib.contextmanager
def _com_initialized() -> Iterator[None]:
    """Cada thread que usa áudio do Windows precisa inicializar o COM."""
    ole32 = ctypes.windll.ole32
    hr = ole32.CoInitializeEx(None, COINIT_MULTITHREADED)
    try:
        yield
    finally:
        if hr in (0, 1):  # S_OK, S_FALSE
            ole32.CoUninitialize()


class SoundcardSource:
    rate = CAPTURE_RATE

    def __init__(self, microphone) -> None:
        self._recorder = microphone.recorder(samplerate=CAPTURE_RATE, blocksize=BUFFER_FRAMES)
        self._recorder.__enter__()

    def read(self) -> np.ndarray:
        # Bloco fixo: a leitura espera 100 ms de áudio, sem deixar o buffer transbordar.
        # Em silêncio total (loopback sem som), a soundcard devolve zeros.
        data = self._recorder.record(numframes=READ_FRAMES)
        if data.size == 0:
            return np.zeros(0, dtype=np.float32)
        return data.mean(axis=1).astype(np.float32)

    def close(self) -> None:
        self._recorder.__exit__(None, None, None)


class WindowsAudioBackend:
    def thread_context(self) -> contextlib.AbstractContextManager:
        return _com_initialized()

    def default_device(self, kind: str) -> DeviceInfo | None:
        try:
            device = sc.default_speaker() if kind == KIND_OTHERS else sc.default_microphone()
            return DeviceInfo(id=device.id, name=device.name)
        except Exception as e:  # nenhum dispositivo padrão
            log.info("Sem dispositivo padrão para %s: %s", kind, e)
            return None

    def open(self, kind: str, device: DeviceInfo) -> SoundcardSource:
        # Para "Outros", o "microfone" é o loopback do alto-falante padrão (o que você ouve).
        microphone = sc.get_microphone(device.id, include_loopback=(kind == KIND_OTHERS))
        return SoundcardSource(microphone)
````

- [ ] **Step 3: Implementar** `src/meet_notes/windows_ui.py`

````python
"""Interface no Windows: ícone na bandeja, atalho global, notificações e diálogo de título."""
from __future__ import annotations

import ctypes
import logging
import os
import threading
import tkinter as tk
from collections.abc import Callable
from pathlib import Path

import keyboard
import pystray
from PIL import Image, ImageDraw
from win11toast import notify

from meet_notes.config import Config
from meet_notes.controller import Controller

log = logging.getLogger(__name__)

APP_NAME = "Anotador de reuniões"
TITLE_TIMEOUT_S = 60


class ToastNotifier:
    def info(self, title: str, message: str, open_path: Path | None = None) -> None:
        self._show(title, message, open_path)

    def error(self, title: str, message: str) -> None:
        self._show(f"⚠️ {title}", message, None)

    def _show(self, title: str, message: str, open_path: Path | None) -> None:
        log.info("Notificação: %s", title)
        try:
            if open_path:
                notify(title, message, on_click=open_path.resolve().as_uri())
            else:
                notify(title, message)
        except Exception:
            log.exception("Falha ao mostrar notificação")


def ask_title(timeout_s: int = TITLE_TIMEOUT_S) -> str | None:
    """Janela pequena pedindo o título. Fecha sozinha depois de `timeout_s` segundos."""
    result: dict[str, str | None] = {"title": None}
    root = tk.Tk()
    root.title(APP_NAME)
    root.attributes("-topmost", True)
    root.resizable(False, False)
    tk.Label(root, text="Título da reunião (opcional):").pack(padx=12, pady=(12, 4), anchor="w")
    value = tk.StringVar()
    entry = tk.Entry(root, textvariable=value, width=50)
    entry.pack(padx=12)
    entry.focus_force()

    def ok(*_args: object) -> None:
        result["title"] = value.get()
        root.destroy()

    buttons = tk.Frame(root)
    buttons.pack(pady=12)
    tk.Button(buttons, text="OK", width=10, command=ok).pack(side="left", padx=4)
    tk.Button(buttons, text="Pular", width=10, command=root.destroy).pack(side="left", padx=4)
    root.bind("<Return>", ok)
    root.bind("<Escape>", lambda _e: root.destroy())
    root.after(timeout_s * 1000, root.destroy)
    root.mainloop()
    return result["title"]


def _icon_image(recording: bool) -> Image.Image:
    image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    color = (220, 38, 38, 255) if recording else (120, 120, 120, 255)
    ImageDraw.Draw(image).ellipse((8, 8, 56, 56), fill=color)
    return image


DEFAULT_HOTKEY = "ctrl+alt+r"
WM_REFRESH = 0x0400 + 20  # WM_USER + 20 (o pystray usa +10 e +11)


class _TrayIcon(pystray.Icon):
    """Ícone cuja atualização sempre roda na thread da bandeja.

    No Windows, o pystray recria o menu (DestroyMenu) sem trava; chamado de outra thread
    enquanto o menu está aberto, o menu pode quebrar. Por isso as outras threads só postam
    uma mensagem para a janela da bandeja, e a atualização acontece no laço de mensagens dela.
    """

    def __init__(self, *args, on_refresh, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._on_refresh = on_refresh
        handlers = getattr(self, "_message_handlers", None)  # interno do pystray (backend win32)
        self._can_post = isinstance(handlers, dict)
        if self._can_post:
            handlers[WM_REFRESH] = lambda _wparam, _lparam: self._on_refresh()

    def request_refresh(self) -> None:
        hwnd = getattr(self, "_hwnd", None)
        if self._can_post and hwnd:
            ctypes.windll.user32.PostMessageW(hwnd, WM_REFRESH, 0, 0)
        else:  # ícone ainda não está rodando (ou outro backend do pystray)
            self._on_refresh()


def _in_background(fn: Callable[[], None]) -> Callable[[], None]:
    """Ação do menu fora da thread da bandeja: iniciar/parar pode levar alguns segundos."""
    return lambda: threading.Thread(target=fn, daemon=True).start()


def run_tray(config: Config, controller: Controller, notifier: ToastNotifier) -> None:
    """Bloqueia até o usuário escolher 'Sair'."""
    hotkey = _register_hotkey(config.hotkey, controller, notifier)

    def toggle_label(_item: pystray.MenuItem) -> str:
        return "Parar gravação" if controller.is_recording else f"Iniciar gravação ({hotkey})"

    def pending_label(_item: pystray.MenuItem) -> str:
        return f"Reprocessar reuniões pendentes ({len(controller.pending())})"

    def has_pending(_item: pystray.MenuItem) -> bool:
        return bool(controller.pending())

    def open_folder() -> None:
        os.startfile(config.output_dir)

    def quit_app(icon: pystray.Icon) -> None:
        def finish() -> None:
            if controller.is_recording:
                controller.stop()
            if controller.is_busy:  # não interromper um resumo no meio (geraria arquivos duplicados)
                notifier.info("Fechando…", "O app fecha assim que terminar de processar a reunião.")
                controller.wait_idle()
            keyboard.unhook_all()
            icon.stop()

        threading.Thread(target=finish, daemon=True).start()

    def refresh() -> None:  # sempre na thread da bandeja (ver _TrayIcon)
        icon.icon = _icon_image(controller.is_recording)
        icon.title = f"{APP_NAME} — gravando" if controller.is_recording else APP_NAME
        icon.update_menu()

    icon = _TrayIcon(
        "meet-notes",
        _icon_image(False),
        APP_NAME,
        menu=pystray.Menu(
            pystray.MenuItem(toggle_label, _in_background(controller.toggle), default=True),
            pystray.MenuItem("Abrir pasta de reuniões", open_folder),
            pystray.MenuItem(pending_label, _in_background(controller.process_pending), visible=has_pending),
            pystray.MenuItem("Sair", quit_app),
        ),
        on_refresh=refresh,
    )

    controller.on_change = icon.request_refresh
    icon.run()


def _register_hotkey(hotkey: str, controller: Controller, notifier: ToastNotifier) -> str:
    """Registra o atalho; se o do config.toml for inválido, avisa e usa o padrão."""
    try:
        keyboard.add_hotkey(hotkey, controller.toggle)
        return hotkey
    except Exception:
        log.exception("Atalho inválido: %r", hotkey)
        notifier.error("Atalho inválido", f"'{hotkey}' não funcionou; usando {DEFAULT_HOTKEY}.")
        keyboard.add_hotkey(DEFAULT_HOTKEY, controller.toggle)
        return DEFAULT_HOTKEY
````

- [ ] **Step 4: Implementar** `src/meet_notes/__main__.py`

````python
"""Ponto de entrada: `pythonw -m meet_notes` (sem janela de console) ou `meet-notes`."""
from __future__ import annotations

import ctypes
import dataclasses
import logging
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

from meet_notes.config import (
    default_claude_work_dir,
    default_config_path,
    default_output_dir,
    load_config_or_default,
)

ERROR_ALREADY_EXISTS = 183
_instance_mutex = None  # mantido vivo enquanto o app roda


def setup_logging(log_dir: Path) -> None:
    """Só eventos técnicos; nada do conteúdo das reuniões."""
    log_dir.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(log_dir / "app.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)

    # Sob pythonw não há console: erros não tratados vão para o log, em vez de sumirem.
    def log_uncaught(exc_type, exc, tb) -> None:
        logging.getLogger("meet_notes").critical("Erro não tratado", exc_info=(exc_type, exc, tb))

    sys.excepthook = log_uncaught
    threading.excepthook = lambda args: log_uncaught(args.exc_type, args.exc_value, args.exc_traceback)


def already_running() -> bool:
    """Mutex nomeado do Windows: impede duas instâncias (ex.: inicialização + abertura manual)."""
    global _instance_mutex
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _instance_mutex = kernel32.CreateMutexW(None, False, "Local\\meet-notes")
    return ctypes.get_last_error() == ERROR_ALREADY_EXISTS


def main() -> None:
    config, config_error = load_config_or_default(default_config_path())
    try:
        config.output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:  # ex.: pasta_saida num drive que não existe
        config_error = f"pasta_saida inacessível ({e})"
        config = dataclasses.replace(config, output_dir=default_output_dir())
        config.output_dir.mkdir(parents=True, exist_ok=True)
    setup_logging(config.output_dir / ".logs")

    # Imports do Windows só aqui, para os testes rodarem em qualquer SO.
    from meet_notes.audio_backend_win import WindowsAudioBackend
    from meet_notes.controller import Controller
    from meet_notes.pipeline import Pipeline
    from meet_notes.recorder import Recorder
    from meet_notes.summarizer import ClaudeCodeSummarizer
    from meet_notes.transcriber import Transcriber
    from meet_notes.windows_ui import ToastNotifier, ask_title, run_tray

    notifier = ToastNotifier()
    if already_running():
        notifier.error("O app já está aberto", "Procure o ícone na bandeja do Windows (perto do relógio).")
        return
    if config_error:
        logging.getLogger(__name__).error("config.toml inválido: %s", config_error)
        notifier.error(
            "config.toml inválido",
            "Usando as configurações padrão. Corrija o arquivo (veja o README) e reabra o app.",
        )
    summarizer = ClaudeCodeSummarizer(config.claude_model, default_claude_work_dir())
    transcriber = Transcriber(
        config.whisper_model,
        config.whisper_fallback_model,
        config.language,
        on_fallback=lambda msg: notifier.info("Transcrição na CPU", msg),
    )
    controller = Controller(
        config,
        Recorder(WindowsAudioBackend()),
        Pipeline(config, transcriber, summarizer),
        notifier,
        ask_title=ask_title,
    )

    if not summarizer.is_available():
        notifier.error(
            "Claude Code não encontrado",
            "Instale o Claude Code e faça login (veja o README). A gravação funciona; o resumo fica pendente.",
        )
    pending = controller.pending()
    if pending:
        notifier.info("Reuniões pendentes", f"{len(pending)} reunião(ões) sem resumo. Use o menu da bandeja.")

    logging.getLogger(__name__).info("App iniciado; saída em %s", config.output_dir)
    run_tray(config, controller, notifier)


if __name__ == "__main__":
    main()
````

- [ ] **Step 5: Escrever** `config.example.toml`

````toml
# Copie para %APPDATA%\meet-notes\config.toml e ajuste o que quiser.
# Todas as chaves são opcionais: sem o arquivo, valem os valores abaixo.

# Onde salvar resumos e transcrições (padrão: Documentos\Reuniões)
# Use barras normais (ou aspas simples) e evite pastas sincronizadas pelo OneDrive.
# pasta_saida = "C:/Users/SEU_USUARIO/Documents/Reuniões"

# Atalho global para iniciar/parar a gravação
atalho = "ctrl+alt+r"

# Modelo do Whisper na GPU e modelo de reserva na CPU
modelo_whisper = "large-v3-turbo"
modelo_whisper_reserva = "small"

# "auto" detecta o idioma; use "pt" para forçar português
idioma = "auto"

# Modelo do Claude Code usado no resumo (apelido como "opus" ou "sonnet", ou nome completo)
modelo_claude = "opus"

# true = guarda os .wav em Reuniões\audio depois do resumo
manter_audio = false
````

- [ ] **Step 6: Escrever** `README.md`

````markdown
# Anotador de reuniões (meet-notes)

App para Windows que grava o áudio de uma reunião (por exemplo, no Roam pelo navegador),
transcreve no próprio PC com o Whisper e gera um resumo com o Claude Code instalado no PC,
usando a sua assinatura do Claude (sem chave de API). O áudio nunca sai do computador:
só o texto da transcrição vai para o Claude.

Um servidor MCP ("reunioes") deixa o Claude Desktop e o Claude Code lerem e pesquisarem
as reuniões salvas, para você perguntar coisas como "o que ficou decidido sobre o orçamento?".

## Aviso aos participantes

Avise no início da reunião que um assistente está tomando notas. A LGPD pede transparência
no tratamento de dados pessoais, e a gravação envolve a voz de outras pessoas.

## Requisitos

- Windows 10 ou 11
- Python 3.12 (python.org, marque "Add python.exe to PATH")
- Git for Windows (git-scm.com): para baixar o projeto; o Claude Code também usa
- Placa NVIDIA com driver atualizado (opcional; sem ela, a transcrição roda na CPU, mais devagar)
- Claude Code instalado e com login feito (precisa de uma assinatura do Claude que inclua o Claude Code)
- **Fone de ouvido** durante a reunião. Com caixas de som, o microfone capta a voz dos outros
  e o app precisa descartar o eco.

## Instalação

```powershell
git clone https://github.com/luiznocencio/meet.git
cd meet
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -e ".[gpu]"
```

Os comandos chamam o Python do `.venv` direto, sem "ativar" o ambiente (o PowerShell
costuma bloquear o script de ativação).

## Claude Code (para os resumos)

1. Instale o Claude Code (instruções em code.claude.com/docs). No PowerShell:

   ```powershell
   irm https://claude.ai/install.ps1 | iex
   ```

2. Rode `claude` uma vez no terminal e faça login com a sua conta do Claude.
3. Confira com `claude --version`. Se aparecer "não é reconhecido", feche e abra o
   PowerShell de novo; se continuar, acrescente `%USERPROFILE%\.local\bin` ao PATH
   (Configurações → Sistema → Sobre → Configurações avançadas do sistema → Variáveis de
   ambiente) e reabra o app.

O app chama `claude -p` sem ferramentas e sem MCP, numa pasta vazia
(`%LOCALAPPDATA%\meet-notes\claude-cwd`). Os resumos contam no limite de uso da sua
assinatura. Sem o Claude Code, o app grava e transcreve normalmente, e o resumo fica
pendente.

## Servidor MCP "reunioes" (para conversar sobre as reuniões)

Ele só lê a pasta `Reuniões`; não grava nem apaga nada. Ferramentas: `listar_reunioes`,
`ler_resumo`, `ler_transcricao` e `buscar`.

**Claude Desktop:** no Claude Desktop, abra Configurações → Desenvolvedor → "Editar configuração".
Isso abre o `claude_desktop_config.json`. Acrescente o trecho abaixo, trocando o caminho pelo
da sua pasta, salve e reinicie o Claude Desktop. Se o arquivo já tiver uma chave
`"mcpServers"`, acrescente só o bloco `"reunioes": {...}` dentro dela.

```json
{
  "mcpServers": {
    "reunioes": {
      "command": "C:\\Users\\SEU_USUARIO\\meet\\.venv\\Scripts\\python.exe",
      "args": ["-m", "meet_notes.mcp_server"]
    }
  }
}
```

**Claude Code:**

```powershell
claude mcp add --scope user reunioes -- C:\Users\SEU_USUARIO\meet\.venv\Scripts\python.exe -m meet_notes.mcp_server
```

Depois é só pedir, por exemplo: "liste minhas últimas reuniões" ou "busque nas reuniões o
que foi falado sobre o contrato".

## Uso

```powershell
.venv\Scripts\pythonw -m meet_notes
```

1. Um ícone cinza aparece na bandeja do Windows.
2. Na reunião, aperte `Ctrl+Alt+R` (ou clique no ícone → Iniciar gravação). O ícone fica vermelho.
3. No fim, aperte `Ctrl+Alt+R` de novo. Uma janelinha pede um título (opcional; fecha sozinha em 60 s).
4. Alguns minutos depois, a notificação "Resumo pronto" abre o arquivo.

Os arquivos ficam em `Documentos\Reuniões`:
- `AAAA-MM-DD HHhMM - <título>.md`: o resumo
- `AAAA-MM-DD HHhMM - <título> - transcrição.md`: a transcrição completa

Para iniciar com o Windows: aperte `Win+R`, digite `shell:startup` e, na pasta que abrir,
crie um atalho com o destino abaixo (trocando pelo caminho da sua pasta):

```
C:\Users\SEU_USUARIO\meet\.venv\Scripts\pythonw.exe -m meet_notes
```

Se o app já estiver aberto, uma segunda abertura só avisa e fecha. Para sair, use o menu do
ícone → Sair: se uma reunião estiver sendo processada, o app espera terminar antes de fechar.

## Configuração

Copie `config.example.toml` para `%APPDATA%\meet-notes\config.toml` e ajuste. No PowerShell,
na pasta do projeto:

```powershell
New-Item -ItemType Directory -Force "$env:APPDATA\meet-notes"
Copy-Item config.example.toml "$env:APPDATA\meet-notes\config.toml"
notepad "$env:APPDATA\meet-notes\config.toml"
```

- Caminhos do Windows: use barras normais (`"D:/Reuniões"`) ou aspas simples (`'D:\Reuniões'`).
  Com aspas duplas, a barra invertida torna o arquivo inválido; nesse caso o app avisa e usa os
  valores padrão.
- Não aponte `pasta_saida` para uma pasta sincronizada pelo OneDrive (ou similar): o áudio da
  reunião em andamento fica em `.em-andamento\` e subiria para a nuvem.

## Quando algo dá errado

- **Resumo pendente** (sem internet, Claude Code sem login ou limite de uso atingido): a
  transcrição já está salva. Clique no ícone → "Reprocessar reuniões pendentes".
- **App fechou no meio da reunião**: o áudio até aquele ponto fica guardado. Ao abrir o app de
  novo, ele avisa e oferece o reprocessamento.
- **Log técnico**: `Documentos\Reuniões\.logs\app.log` (não contém o conteúdo das reuniões).

## Desenvolvimento

```powershell
.venv\Scripts\python -m pip install -e ".[gpu,dev]"
.venv\Scripts\python -m pytest                    # testes rápidos (rodam em qualquer SO)
.venv\Scripts\python -m pytest -m integration     # Whisper de verdade + vozes sintetizadas (Windows)
```

## Checklist de teste manual (no notebook)

- [ ] Chamada de teste no Roam **com fone**: resumo com falas de "Você" e "Outros" separadas.
- [ ] Chamada **sem fone** (caixas de som): falas dos outros não aparecem duplicadas como "Você".
      (Alguns ecos podem escapar quando o Whisper corta a frase de jeitos diferentes nas duas
      trilhas; por isso o fone é o recomendado.)
- [ ] Desconectar o fone no meio: a gravação continua e a transcrição não tem buraco de tempo.
- [ ] Desligar o Wi-Fi antes de parar: notificação "Resumo pendente"; religar e usar "Reprocessar".
- [ ] Fechar o app à força (Gerenciador de Tarefas) durante a gravação: ao reabrir, aviso de
      reunião pendente; o reprocessamento gera o resumo.
- [ ] Reunião de menos de 1 minuto de fala: só a transcrição, aviso "Nada relevante gravado".
- [ ] Claude Desktop com o MCP configurado: "liste minhas reuniões" mostra a reunião de teste e
      "busque 'orçamento' nas reuniões" encontra a fala.
````

- [ ] **Step 7: Rodar a suíte completa e a verificação estática**

Run: `pytest -v`
Expected: PASS — 97 passed, e `tests/test_integration.py` aparece como skipped/deselected.

Run: `python -m py_compile src/meet_notes/audio_backend_win.py src/meet_notes/windows_ui.py src/meet_notes/__main__.py`
Expected: sem saída (os três arquivos compilam).

- [ ] **Step 8 (no Windows): Rodar o teste de integração**

Run: `pytest -m integration -v`
Expected: PASS — 1 passed. Na primeira vez ele baixa o modelo `tiny` do Whisper (~75 MB).

- [ ] **Step 9 (no Windows): Smoke test do app**

Antes: instalar o Claude Code e fazer login (seção "Claude Code" do README). Conferir que o resumo funciona fora do app:

Run: `echo "[00:01] Outros: Você manda o relatório na sexta?" | claude -p "Resuma em uma frase." --tools ""`
Expected: uma frase de resumo, sem erro de login.

Run: `.venv\Scripts\python -m meet_notes`
Expected: ícone cinza na bandeja. `Ctrl+Alt+R` deixa o ícone vermelho e mostra "Gravando…"; tocar um vídeo com fala por 2 minutos e apertar `Ctrl+Alt+R` de novo; a janela de título aparece; alguns minutos depois, a notificação "Resumo pronto" abre o `.md` em `Documentos\Reuniões`.

- [ ] **Step 10: Commit**

```bash
git add src/meet_notes/audio_backend_win.py src/meet_notes/windows_ui.py src/meet_notes/__main__.py tests/test_integration.py README.md config.example.toml
git commit -m "feat: integração com o Windows, ponto de entrada e README"
```

- [ ] **Step 11 (no Windows): Checklist manual**

Executar o checklist da seção "Checklist de teste manual" do `README.md` e anotar o resultado de cada item no PR.
