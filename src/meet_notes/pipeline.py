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
