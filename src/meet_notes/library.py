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
