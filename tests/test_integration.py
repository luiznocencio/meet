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
