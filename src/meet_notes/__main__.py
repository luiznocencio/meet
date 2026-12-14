"""Ponto de entrada: `pythonw -m meet_notes` (sem janela de console) ou `meet-notes`."""
from __future__ import annotations

import ctypes
import dataclasses
import logging
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

from meet_notes.config import (
    default_claude_work_dir,
    default_config_path,
    default_output_dir,
    load_config_or_default,
)

ERROR_ALREADY_EXISTS = 183
_instance_mutex = None  # mantido vivo enquanto o app roda


def setup_logging(log_dir: Path) -> None:
    """Só eventos técnicos; nada do conteúdo das reuniões."""
    log_dir.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(log_dir / "app.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)

    # Sob pythonw não há console: erros não tratados vão para o log, em vez de sumirem.
    def log_uncaught(exc_type, exc, tb) -> None:
        logging.getLogger("meet_notes").critical("Erro não tratado", exc_info=(exc_type, exc, tb))

    sys.excepthook = log_uncaught
    threading.excepthook = lambda args: log_uncaught(args.exc_type, args.exc_value, args.exc_traceback)


def already_running() -> bool:
    """Mutex nomeado do Windows: impede duas instâncias (ex.: inicialização + abertura manual)."""
    global _instance_mutex
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _instance_mutex = kernel32.CreateMutexW(None, False, "Local\\meet-notes")
    return ctypes.get_last_error() == ERROR_ALREADY_EXISTS


def main() -> None:
    config, config_error = load_config_or_default(default_config_path())
    try:
        config.output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:  # ex.: pasta_saida num drive que não existe
        config_error = f"pasta_saida inacessível ({e})"
        config = dataclasses.replace(config, output_dir=default_output_dir())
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
    if already_running():
        notifier.error("O app já está aberto", "Procure o ícone na bandeja do Windows (perto do relógio).")
        return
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
    run_tray(config, controller, notifier)


if __name__ == "__main__":
    main()
