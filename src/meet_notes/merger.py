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
