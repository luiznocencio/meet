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
