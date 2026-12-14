from meet_notes.merger import (
    format_timestamp,
    is_echo,
    merge,
    normalize,
    to_transcript_text,
    total_speech_seconds,
)
from meet_notes.models import SPEAKER_ME, SPEAKER_OTHERS, Segment, Utterance


def test_normalize_removes_accents_and_punctuation():
    assert normalize("  Olá, Você!  Tudo   bem? ") == "ola voce tudo bem"


def test_merge_orders_by_time_and_labels():
    mine = [Segment(5.0, 7.0, "Posso enviar amanhã.")]
    others = [Segment(1.0, 4.0, "Você manda o relatório?"), Segment(8.0, 9.0, "Ótimo.")]
    assert merge(mine, others) == [
        Utterance(1.0, SPEAKER_OTHERS, "Você manda o relatório?"),
        Utterance(5.0, SPEAKER_ME, "Posso enviar amanhã."),
        Utterance(8.0, SPEAKER_OTHERS, "Ótimo."),
    ]


def test_merge_drops_empty_text():
    assert merge([Segment(0, 1, "   ")], [Segment(2, 3, "")]) == []


def test_merge_tie_puts_others_first():
    result = merge([Segment(3.0, 4.0, "sim")], [Segment(3.0, 4.0, "Combinado então?")])
    assert [u.speaker for u in result] == [SPEAKER_OTHERS, SPEAKER_ME]


def test_echo_same_text_same_time_is_removed():
    others = [Segment(10.0, 14.0, "Vamos fechar o orçamento até sexta-feira.")]
    mine = [Segment(10.4, 14.2, "vamos fechar o orçamento até sexta feira")]
    assert is_echo(mine[0], others)
    assert merge(mine, others) == [
        Utterance(10.0, SPEAKER_OTHERS, "Vamos fechar o orçamento até sexta-feira.")
    ]


def test_long_echo_with_small_differences_is_removed():
    others = [Segment(20.0, 40.0, (
        "Então pessoal, o fornecedor avisou que a entrega do material vai atrasar pelo menos duas semanas, "
        "então a gente combinou de renegociar o prazo com o cliente e apresentar a nova data na reunião "
        "de quinta-feira, junto com o orçamento revisado."
    ))]
    mine = Segment(20.5, 40.3, (
        "entao pessoal o fornecedor avisou que a entrega do material vai atrasar pelo menos aí semanas "
        "entao a gente combinou que renegociar o prazo com o cliente que entao a nova data na reuniao "
        "de quinta feira junto com o orcamento revisado"
    ))
    assert is_echo(mine, others)


def test_same_text_far_in_time_is_not_echo():
    others = [Segment(10.0, 12.0, "Concordo com isso.")]
    mine = Segment(60.0, 62.0, "Concordo com isso.")
    assert not is_echo(mine, others)


def test_different_text_same_time_is_not_echo():
    others = [Segment(10.0, 14.0, "Vamos fechar o orçamento até sexta-feira.")]
    mine = Segment(11.0, 13.0, "Eu preciso de mais uma semana para isso.")
    assert not is_echo(mine, others)


def test_total_speech_seconds():
    assert total_speech_seconds([Segment(0, 2, "a")], [Segment(5, 8.5, "b")]) == 5.5


def test_format_timestamp():
    assert format_timestamp(0) == "00:00"
    assert format_timestamp(754.9) == "12:34"
    assert format_timestamp(3725) == "01:02:05"


def test_to_transcript_text():
    text = to_transcript_text(
        [Utterance(1.0, SPEAKER_OTHERS, "Oi"), Utterance(65.0, SPEAKER_ME, "Olá")]
    )
    assert text == "[00:01] Outros: Oi\n[01:05] Você: Olá"
