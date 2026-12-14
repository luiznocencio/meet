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
