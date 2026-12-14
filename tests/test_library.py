import pytest

from meet_notes.library import (
    MeetingInfo,
    MeetingNotFound,
    list_meetings,
    read_summary,
    read_transcript,
    search,
)


@pytest.fixture
def out_dir(tmp_path):
    files = {
        "2026-12-14 14h00 - Orçamento.md": "# Reunião: Orçamento\nresumo A",
        "2026-12-14 14h00 - Orçamento - transcrição.md": (
            "# Transcrição: Orçamento\n\n[00:01] Outros: O orçamento é de 50 mil.\n[00:05] Você: Ok."
        ),
        "2026-12-14 14h00 - Orçamento (2).md": "resumo B",
        "2026-12-14 14h00 - Orçamento - transcrição (2).md": "[00:02] Outros: Outro ORCAMENTO aqui.",
        "2026-12-15 09h30 - Reunião - transcrição.md": "[00:03] Outros: Sem resumo ainda.",
        "README.md": "não é reunião",
    }
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    (tmp_path / ".em-andamento").mkdir()
    return tmp_path


def test_list_meetings_newest_first(out_dir):
    assert list_meetings(out_dir) == [
        MeetingInfo("2026-12-15 09h30 - Reunião", "15/12/2026 09h30", "Reunião", has_summary=False),
        MeetingInfo("2026-12-14 14h00 - Orçamento (2)", "14/12/2026 14h00", "Orçamento (2)", has_summary=True),
        MeetingInfo("2026-12-14 14h00 - Orçamento", "14/12/2026 14h00", "Orçamento", has_summary=True),
    ]


def test_list_meetings_limit_and_missing_dir(out_dir, tmp_path):
    assert len(list_meetings(out_dir, limit=1)) == 1
    assert list_meetings(tmp_path / "nao-existe") == []


def test_read_summary_and_transcript(out_dir):
    assert read_summary(out_dir, "2026-12-14 14h00 - Orçamento") == "# Reunião: Orçamento\nresumo A"
    assert read_summary(out_dir, "2026-12-14 14h00 - Orçamento (2)") == "resumo B"
    assert "50 mil" in read_transcript(out_dir, "2026-12-14 14h00 - Orçamento")
    assert "ORCAMENTO" in read_transcript(out_dir, "2026-12-14 14h00 - Orçamento (2)")


def test_read_errors(out_dir):
    with pytest.raises(MeetingNotFound, match="ainda não tem resumo"):
        read_summary(out_dir, "2026-12-15 09h30 - Reunião")
    with pytest.raises(MeetingNotFound, match="não encontrada"):
        read_transcript(out_dir, "../../segredo")


def test_search_ignores_case_and_accents(out_dir):
    assert search(out_dir, "orcamento") == [
        {"reuniao_id": "2026-12-14 14h00 - Orçamento (2)", "fala": "[00:02] Outros: Outro ORCAMENTO aqui."},
        {"reuniao_id": "2026-12-14 14h00 - Orçamento", "fala": "[00:01] Outros: O orçamento é de 50 mil."},
    ]
    assert search(out_dir, "orçamento", limit=1) == [
        {"reuniao_id": "2026-12-14 14h00 - Orçamento (2)", "fala": "[00:02] Outros: Outro ORCAMENTO aqui."}
    ]
    assert search(out_dir, "  ") == []
    assert search(out_dir, "orcamento", limit=0) == []
