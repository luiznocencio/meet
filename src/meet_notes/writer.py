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
