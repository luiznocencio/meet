"""Transcrição local com faster-whisper: GPU primeiro, CPU como reserva."""
from __future__ import annotations

import logging
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from meet_notes.models import Segment

log = logging.getLogger(__name__)

ModelFactory = Callable[..., Any]


def add_cuda_dll_dirs() -> None:
    """No Windows, registra as DLLs do CUDA instaladas pelos pacotes nvidia-* do pip."""
    if sys.platform != "win32":
        return
    try:
        import nvidia  # pacote namespace criado por nvidia-cublas-cu12 / nvidia-cudnn-cu12
    except ImportError:
        return
    for base in nvidia.__path__:
        for bin_dir in Path(base).glob("*/bin"):
            os.add_dll_directory(str(bin_dir))
            os.environ["PATH"] = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"


def _default_factory(*args: Any, **kwargs: Any) -> Any:
    from faster_whisper import WhisperModel

    return WhisperModel(*args, **kwargs)


class Transcriber:
    def __init__(
        self,
        model_name: str,
        fallback_model_name: str,
        language: str | None,
        model_factory: ModelFactory = _default_factory,
        on_fallback: Callable[[str], None] = lambda msg: None,
    ) -> None:
        self._model_name = model_name
        self._fallback_model_name = fallback_model_name
        self._language = language
        self._factory = model_factory
        self._on_fallback = on_fallback
        self._model: Any = None
        self.using_cpu = False

    def _load(self) -> Any:
        if self._model is None:
            add_cuda_dll_dirs()
            try:
                self._model = self._factory(self._model_name, device="cuda", compute_type="float16")
            except Exception as e:  # CUDA ausente, DLL faltando, memória insuficiente...
                log.warning("GPU indisponível (%s); usando CPU", e)
                self._use_cpu()
        return self._model

    def _use_cpu(self) -> None:
        self._on_fallback("GPU indisponível: transcrevendo na CPU, vai demorar mais.")
        self._model = self._factory(self._fallback_model_name, device="cpu", compute_type="int8")
        self.using_cpu = True

    def _run(self, wav_path: Path) -> list[Segment]:
        segments, _info = self._load().transcribe(
            str(wav_path),
            language=self._language,
            multilingual=self._language is None,
            vad_filter=True,
            beam_size=5,
        )
        # `segments` é um gerador: a transcrição acontece de fato aqui.
        return [Segment(s.start, s.end, s.text.strip()) for s in segments]

    def transcribe(self, wav_path: Path) -> list[Segment]:
        if not wav_path.exists() or wav_path.stat().st_size <= 44:  # só o cabeçalho WAV
            return []
        try:
            return self._run(wav_path)
        except RuntimeError as e:  # ex.: "CUDA failed with error out of memory"
            if self.using_cpu:
                raise
            log.warning("Erro na GPU durante a transcrição (%s); repetindo na CPU", e)
            self._use_cpu()
            return self._run(wav_path)
