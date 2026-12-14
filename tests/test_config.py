from pathlib import Path

from meet_notes.config import (
    Config,
    default_claude_work_dir,
    default_config_path,
    default_output_dir,
    load_config,
    load_config_or_default,
)


def test_missing_file_uses_defaults(tmp_path):
    cfg = load_config(tmp_path / "nao-existe.toml")
    assert cfg == Config(output_dir=default_output_dir())
    assert cfg.language is None
    assert cfg.claude_model == "opus"
    assert cfg.keep_audio is False


def test_reads_all_keys(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(
        'pasta_saida = "D:/Notas"\n'
        'atalho = "ctrl+shift+m"\n'
        'modelo_whisper = "medium"\n'
        'modelo_whisper_reserva = "base"\n'
        'idioma = "pt"\n'
        'modelo_claude = "claude-sonnet-5-5"\n'
        "manter_audio = true\n",
        encoding="utf-8",
    )
    cfg = load_config(path)
    assert cfg.output_dir == Path("D:/Notas")
    assert cfg.hotkey == "ctrl+shift+m"
    assert cfg.whisper_model == "medium"
    assert cfg.whisper_fallback_model == "base"
    assert cfg.language == "pt"
    assert cfg.claude_model == "claude-sonnet-5-5"
    assert cfg.keep_audio is True


def test_load_config_accepts_utf8_bom(tmp_path):
    path = tmp_path / "config.toml"
    path.write_bytes('\ufeffpasta_saida = "D:/Reuniões"\n'.encode("utf-8"))
    assert load_config(path).output_dir == Path("D:/Reuniões")


def test_load_config_or_default_survives_invalid_file(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('pasta_saida = "D:\\Reuniões"\n', encoding="utf-8")  # barra invertida em aspas duplas
    cfg, error = load_config_or_default(path)
    assert cfg == Config(output_dir=default_output_dir())
    assert error is not None and str(path) in error


def test_load_config_or_default_without_error(tmp_path):
    cfg, error = load_config_or_default(tmp_path / "nao-existe.toml")
    assert error is None and cfg.hotkey == "ctrl+alt+r"


def test_default_config_path_uses_appdata():
    assert default_config_path({"APPDATA": "C:/Users/x/AppData/Roaming"}) == Path(
        "C:/Users/x/AppData/Roaming/meet-notes/config.toml"
    )


def test_default_config_path_without_appdata():
    assert default_config_path({}) == Path.home() / ".config" / "meet-notes" / "config.toml"


def test_default_claude_work_dir():
    assert default_claude_work_dir({"LOCALAPPDATA": "C:/Users/x/AppData/Local"}) == Path(
        "C:/Users/x/AppData/Local/meet-notes/claude-cwd"
    )
    assert default_claude_work_dir({}) == Path.home() / ".cache" / "meet-notes" / "claude-cwd"
