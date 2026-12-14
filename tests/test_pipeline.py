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
