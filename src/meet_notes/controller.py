"""Lógica do app (iniciar/parar, processar, pendências), sem nada de interface."""
from __future__ import annotations

import logging
import shutil
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Protocol

from meet_notes.config import Config
from meet_notes.models import SessionMeta
from meet_notes.pipeline import STATUS_NO_SPEECH, STATUS_OK, PipelineResult
from meet_notes.recorder import NoAudioDeviceError
from meet_notes.session import META_FILE, new_session_dir, pending_sessions

log = logging.getLogger(__name__)


class Notifier(Protocol):
    def info(self, title: str, message: str, open_path: Path | None = None) -> None: ...

    def error(self, title: str, message: str) -> None: ...


class RecorderLike(Protocol):
    def start(self, session_dir: Path) -> list[str]: ...

    def stop(self) -> None: ...


class PipelineLike(Protocol):
    def process(self, session_dir: Path) -> PipelineResult: ...


def _run_in_thread(fn: Callable[[], None]) -> None:
    threading.Thread(target=fn, daemon=True).start()


class Controller:
    def __init__(
        self,
        config: Config,
        recorder: RecorderLike,
        pipeline: PipelineLike,
        notifier: Notifier,
        ask_title: Callable[[], str | None],
        now: Callable[[], datetime] = datetime.now,
        run_async: Callable[[Callable[[], None]], None] = _run_in_thread,
    ) -> None:
        self._config = config
        self._recorder = recorder
        self._pipeline = pipeline
        self._notifier = notifier
        self._ask_title = ask_title
        self._now = now
        self._run_async = run_async
        self._session: Path | None = None
        self._partial = False
        self._busy: set[Path] = set()
        self._state_lock = threading.RLock()  # atalho e menu da bandeja chamam de threads diferentes
        self._process_lock = threading.Lock()
        self.on_change: Callable[[], None] = lambda: None

    @property
    def is_recording(self) -> bool:
        return self._session is not None

    @property
    def is_busy(self) -> bool:
        """Alguma reunião está esperando o título ou sendo processada."""
        return bool(self._busy)

    def wait_idle(self, poll_s: float = 0.5) -> None:
        """Espera terminar todo processamento em andamento (usado ao sair do app)."""
        while self.is_busy:
            time.sleep(poll_s)

    def toggle(self) -> None:
        if self.is_recording:
            self.stop()
        else:
            self.start()

    def start(self) -> None:
        with self._state_lock:
            if self.is_recording:
                return
            now = self._now()
            session = new_session_dir(self._config.output_dir, now)
            SessionMeta(started_at=now).save(session / META_FILE)
            self._session = session  # já antes de abrir os dispositivos: não aparece como pendente
            try:
                tracks = self._recorder.start(session)
            except NoAudioDeviceError as e:
                self._session = None
                shutil.rmtree(session, ignore_errors=True)
                self._notifier.error("Não foi possível gravar", str(e))
                return
            self._partial = len(tracks) < 2
            if self._partial:
                self._notifier.error("Gravação parcial", f"Só foi possível gravar: {', '.join(tracks)}.")
            else:
                self._notifier.info("Gravando…", "Aperte o atalho de novo para parar.")
        self.on_change()

    def stop(self) -> None:
        with self._state_lock:
            if not self.is_recording:
                return
            session = self._session
            self._busy.add(session)  # até o fim do processamento, não é "pendente"
            self._session = None
            self._recorder.stop()
            try:
                meta = SessionMeta.load(session / META_FILE)
                meta.ended_at = self._now()
                meta.partial = self._partial
                meta.save(session / META_FILE)
            except Exception:  # o pipeline deduz o fim pelos arquivos de áudio
                log.exception("Falha ao registrar o fim da sessão %s", session.name)
        self.on_change()
        self._run_async(lambda: self._finish(session))

    def _finish(self, session: Path) -> None:
        try:
            title = (self._ask_title() or "").strip()
            if title:
                meta = SessionMeta.load(session / META_FILE)
                meta.title = title
                meta.save(session / META_FILE)
        except Exception:  # segue sem título: o Claude sugere um
            log.exception("Falha ao registrar o título de %s", session.name)
        self._notifier.info("Processando…", "Transcrevendo e resumindo a reunião.")
        self._process(session)  # tira a sessão de _busy ao terminar

    def pending(self) -> list[Path]:
        with self._state_lock:
            return [
                p for p in pending_sessions(self._config.output_dir, exclude=self._session) if p not in self._busy
            ]

    def process_pending(self) -> None:
        with self._state_lock:
            sessions = self.pending()
            self._busy.update(sessions)
        for session in sessions:
            self._run_async(lambda s=session: self._process(s))

    def _process(self, session: Path) -> None:
        self._busy.add(session)
        try:
            with self._process_lock:  # uma reunião por vez (GPU e memória)
                result = self._pipeline.process(session)
        except Exception:
            log.exception("Falha ao processar %s", session.name)
            self._notifier.error(
                "Erro ao processar a reunião",
                "O áudio continua salvo. Use 'Reprocessar reuniões pendentes' no menu.",
            )
            return
        finally:
            self._busy.discard(session)
            self.on_change()
        if result.status == STATUS_OK:
            self._notifier.info("Resumo pronto", result.summary_path.name, open_path=result.summary_path)
        elif result.status == STATUS_NO_SPEECH:
            self._notifier.info("Nada relevante gravado", "Só a transcrição foi salva.", open_path=result.transcript_path)
        else:
            self._notifier.error(
                "Resumo pendente",
                f"{result.message} A transcrição foi salva; use 'Reprocessar reuniões pendentes' depois.",
            )
