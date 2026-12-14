"""Ponto de entrada: `pythonw -m meet_notes` (sem janela de console) ou `meet-notes`."""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from meet_notes.config import default_claude_work_dir, default_config_path, load_config_or_default


def setup_logging(log_dir: Path) -> None:
    """Só eventos técnicos; nada do conteúdo das reuniões."""
    log_dir.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(log_dir / "app.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)


def main() -> None:
    config, config_error = load_config_or_default(default_config_path())
    config.output_dir.mkdir(parents=True, exist_ok=True)
    setup_logging(config.output_dir / ".logs")

    # Imports do Windows só aqui, para os testes rodarem em qualquer SO.
    from meet_notes.audio_backend_win import WindowsAudioBackend
    from meet_notes.controller import Controller
    from meet_notes.pipeline import Pipeline
    from meet_notes.recorder import Recorder
    from meet_notes.summarizer import ClaudeCodeSummarizer
    from meet_notes.transcriber import Transcriber
    from meet_notes.windows_ui import ToastNotifier, ask_title, run_tray

    notifier = ToastNotifier()
    if config_error:
        logging.getLogger(__name__).error("config.toml inválido: %s", config_error)
        notifier.error(
            "config.toml inválido",
            "Usando as configurações padrão. Corrija o arquivo (veja o README) e reabra o app.",
        )
    summarizer = ClaudeCodeSummarizer(config.claude_model, default_claude_work_dir())
    transcriber = Transcriber(
        config.whisper_model,
        config.whisper_fallback_model,
        config.language,
        on_fallback=lambda msg: notifier.info("Transcrição na CPU", msg),
    )
    controller = Controller(
        config,
        Recorder(WindowsAudioBackend()),
        Pipeline(config, transcriber, summarizer),
        notifier,
        ask_title=ask_title,
    )

    if not summarizer.is_available():
        notifier.error(
            "Claude Code não encontrado",
            "Instale o Claude Code e faça login (veja o README). A gravação funciona; o resumo fica pendente.",
        )
    pending = controller.pending()
    if pending:
        notifier.info("Reuniões pendentes", f"{len(pending)} reunião(ões) sem resumo. Use o menu da bandeja.")

    logging.getLogger(__name__).info("App iniciado; saída em %s", config.output_dir)
    run_tray(config, controller)


if __name__ == "__main__":
    main()
