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
