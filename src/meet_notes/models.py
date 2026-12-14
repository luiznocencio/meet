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
