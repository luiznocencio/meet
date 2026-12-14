from datetime import datetime

from meet_notes.models import SPEAKER_ME, SPEAKER_OTHERS, SessionMeta, Utterance
from meet_notes.writer import (
    base_name,
    render_header,
    sanitize_title,
    unique_path,
    write_summary,
    write_transcript,
)

META = SessionMeta(started_at=datetime(2026, 12, 14, 14, 0), ended_at=datetime(2026, 12, 14, 15, 2))


def test_sanitize_removes_invalid_windows_chars():
    assert sanitize_title('Plano: Q1 / "Vendas" <final>?') == "Plano Q1 Vendas final"


def test_sanitize_cuts_to_80_and_strips_trailing_dots():
    assert len(sanitize_title("a" * 200)) == 80
    assert sanitize_title("Revisão...  ") == "Revisão"


def test_sanitize_empty_falls_back():
    assert sanitize_title("") == "Reunião"
    assert sanitize_title(None) == "Reunião"
    assert sanitize_title('???') == "Reunião"


def test_base_name():
    assert base_name(META.started_at, "Kickoff") == "2026-12-14 14h00 - Kickoff"


def test_unique_path(tmp_path):
    p = tmp_path / "a.md"
    assert unique_path(p) == p
    p.write_text("x")
    assert unique_path(p) == tmp_path / "a (2).md"
    (tmp_path / "a (2).md").write_text("x")
    assert unique_path(p) == tmp_path / "a (3).md"


def test_header_has_date_time_and_duration():
    assert render_header("Reunião", "Kickoff", META) == (
        "# Reunião: Kickoff\n**Data:** 14/12/2026 · 14h00–15h02 · **Duração:** 62 min"
    )


def test_header_partial_note():
    meta = SessionMeta(started_at=META.started_at, ended_at=META.ended_at, partial=True)
    assert "Gravação parcial" in render_header("Reunião", "X", meta)


def test_write_transcript(tmp_path):
    utts = [Utterance(1.0, SPEAKER_OTHERS, "Oi"), Utterance(3.0, SPEAKER_ME, "Olá")]
    path = write_transcript(tmp_path, META, "Kickoff", utts)
    assert path.name == "2026-12-14 14h00 - Kickoff - transcrição.md"
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# Transcrição: Kickoff\n")
    assert "[00:01] Outros: Oi\n[00:03] Você: Olá" in text


def test_write_transcript_without_title_or_speech(tmp_path):
    path = write_transcript(tmp_path, META, None, [])
    assert path.name == "2026-12-14 14h00 - Reunião - transcrição.md"
    assert "_Nenhuma fala detectada._" in path.read_text(encoding="utf-8")


def test_summary_pairs_with_its_own_transcript(tmp_path):
    # Um teste sem fala já ocupou "Kickoff - transcrição.md" (sem resumo) no mesmo minuto.
    write_transcript(tmp_path, META, "Kickoff", [])
    transcript = write_transcript(tmp_path, META, "Kickoff", [])
    assert transcript.name == "2026-12-14 14h00 - Kickoff - transcrição (2).md"
    summary = write_summary(tmp_path, META, "Kickoff", "x", transcript)
    assert summary.name == "2026-12-14 14h00 - Kickoff (2).md"


def test_write_summary_links_transcript(tmp_path):
    transcript = tmp_path / "2026-12-14 14h00 - Kickoff - transcrição.md"
    path = write_summary(tmp_path, META, "Kickoff", "## Resumo geral\nTexto.", transcript)
    assert path.name == "2026-12-14 14h00 - Kickoff.md"
    text = path.read_text(encoding="utf-8")
    assert "## Resumo geral\nTexto.\n\n---\n" in text
    assert text.endswith(
        "Transcrição completa: [2026-12-14 14h00 - Kickoff - transcrição.md]"
        "(2026-12-14%2014h00%20-%20Kickoff%20-%20transcri%C3%A7%C3%A3o.md)\n"
    )
