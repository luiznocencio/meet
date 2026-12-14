"""Grava duas trilhas (Outros = som do PC, Você = microfone) em WAV 16 kHz mono.

A captura em si fica num backend (no Windows, `audio_backend_win.py`). Este módulo
cuida da conversão, das lacunas e da troca de dispositivo, e é testável em qualquer SO.
"""
from __future__ import annotations

import contextlib
import logging
import threading
import time
import wave
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import numpy as np
import soxr

from meet_notes.session import ME_WAV, OTHERS_WAV

log = logging.getLogger(__name__)

TARGET_RATE = 16000
GAP_PAD_S = 0.5  # lacunas maiores que isso viram silêncio, para manter a linha do tempo
DEVICE_CHECK_S = 2.0
KIND_OTHERS = "outros"
KIND_ME = "voce"
TRACK_FILES = {KIND_OTHERS: OTHERS_WAV, KIND_ME: ME_WAV}


@dataclass(frozen=True)
class DeviceInfo:
    id: str
    name: str


class AudioSource(Protocol):
    rate: int

    def read(self) -> np.ndarray:
        """Amostras float32 mono disponíveis agora (pode ser vazio). Falha se o dispositivo sumir."""

    def close(self) -> None: ...


class AudioBackend(Protocol):
    def thread_context(self) -> contextlib.AbstractContextManager: ...

    def default_device(self, kind: str) -> DeviceInfo | None: ...

    def open(self, kind: str, device: DeviceInfo) -> AudioSource: ...


class NoAudioDeviceError(Exception):
    pass


class TrackWriter:
    """Converte para 16 kHz mono int16, grava em disco e preenche lacunas com silêncio."""

    def __init__(self, path: Path) -> None:
        self._wav = wave.open(str(path), "wb")
        self._wav.setnchannels(1)
        self._wav.setsampwidth(2)
        self._wav.setframerate(TARGET_RATE)
        self._rate: int | None = None
        self._resampler: soxr.ResampleStream | None = None
        self.frames_written = 0

    def _write(self, samples: np.ndarray) -> None:
        pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2")
        self._wav.writeframes(pcm.tobytes())
        self.frames_written += len(pcm)

    def pad_to(self, seconds: float) -> None:
        missing = int(seconds * TARGET_RATE) - self.frames_written
        if missing > GAP_PAD_S * TARGET_RATE:
            self._write(np.zeros(missing, dtype=np.float32))

    def _flush_resampler(self) -> None:
        if self._resampler is not None:
            self._write(self._resampler.resample_chunk(np.zeros(0, dtype=np.float32), last=True))
            self._resampler = None

    def feed(self, samples: np.ndarray, rate: int, elapsed_end: float) -> None:
        """`elapsed_end`: segundos desde o início da gravação no fim deste bloco."""
        if len(samples) == 0:
            return
        if rate != self._rate:
            self._flush_resampler()
            self._rate = rate
            if rate != TARGET_RATE:
                self._resampler = soxr.ResampleStream(rate, TARGET_RATE, 1, dtype="float32")
        self.pad_to(elapsed_end - len(samples) / rate)
        samples = samples.astype(np.float32, copy=False)
        self._write(self._resampler.resample_chunk(samples) if self._resampler else samples)

    def close(self, end_seconds: float) -> None:
        try:
            self._flush_resampler()
            self.pad_to(end_seconds)
        finally:
            self._wav.close()  # fecha o arquivo mesmo com erro (ex.: disco cheio)


class TrackRecorder:
    """Uma trilha: abre o dispositivo padrão, lê, grava e troca de dispositivo se ele mudar."""

    def __init__(
        self,
        kind: str,
        path: Path,
        backend: AudioBackend,
        clock: Callable[[], float],
        t0: float,
    ) -> None:
        self.kind = kind
        self._path = path
        self._backend = backend
        self._clock = clock
        self._t0 = t0
        self._device: DeviceInfo | None = None
        self._source: AudioSource | None = None
        self._writer: TrackWriter | None = None
        self._last_check = clock()

    def open(self) -> bool:
        if not self._reopen():
            return False
        self._writer = TrackWriter(self._path)
        return True

    def _reopen(self) -> bool:
        self._close_source()
        device = self._backend.default_device(self.kind)
        if device is None:
            return False
        try:
            self._source = self._backend.open(self.kind, device)
        except Exception as e:
            log.warning("Não foi possível abrir %s (%s): %s", self.kind, device.name, e)
            return False
        if self._device is not None and device.id != self._device.id:
            log.info("Trilha %s trocou de dispositivo: %s -> %s", self.kind, self._device.name, device.name)
        self._device = device
        return True

    def _close_source(self) -> None:
        if self._source is not None:
            with contextlib.suppress(Exception):
                self._source.close()
            self._source = None

    def _check_device(self) -> None:
        device = self._backend.default_device(self.kind)
        if self._source is None or (device is not None and device.id != self._device.id):
            self._reopen()

    def step(self) -> None:
        now = self._clock()
        if now - self._last_check >= DEVICE_CHECK_S:
            self._last_check = now
            self._check_device()
        if self._source is None:
            return
        try:
            samples = self._source.read()
        except Exception as e:
            log.warning("Falha lendo %s: %s; vai reabrir", self.kind, e)
            self._close_source()
            return
        self._writer.feed(samples, self._source.rate, self._clock() - self._t0)

    def close(self) -> None:
        self._close_source()
        if self._writer is not None:
            self._writer.close(self._clock() - self._t0)


class Recorder:
    """Grava as duas trilhas em threads próprias."""

    def __init__(
        self,
        backend: AudioBackend,
        clock: Callable[[], float] = time.monotonic,
        idle_sleep_s: float = 0.02,
        open_timeout_s: float = 10.0,
        stop_timeout_s: float = 10.0,
    ) -> None:
        self._backend = backend
        self._clock = clock
        self._idle_sleep_s = idle_sleep_s
        self._open_timeout_s = open_timeout_s
        self._stop_timeout_s = stop_timeout_s
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []

    @property
    def is_recording(self) -> bool:
        return bool(self._threads)

    def start(self, session_dir: Path) -> list[str]:
        """Começa a gravar. Devolve as trilhas abertas; erro se nenhuma abriu."""
        # Um Event novo por sessão: uma thread antiga que demorou a parar nunca volta a gravar.
        stop = self._stop = threading.Event()
        t0 = self._clock()
        opened: dict[str, bool] = {}
        ready = {kind: threading.Event() for kind in TRACK_FILES}

        def run(kind: str) -> None:
            try:
                with self._backend.thread_context():
                    track = TrackRecorder(kind, session_dir / TRACK_FILES[kind], self._backend, self._clock, t0)
                    try:
                        opened[kind] = track.open()
                    except Exception:
                        log.exception("Não foi possível abrir a trilha %s", kind)
                        opened[kind] = False
                    ready[kind].set()
                    if opened[kind]:
                        self._record(kind, track, stop)
            except Exception:  # ex.: falha ao inicializar o COM da thread
                log.exception("Erro na thread da trilha %s", kind)
            finally:
                ready[kind].set()  # start() nunca fica esperando à toa

        threads = [threading.Thread(target=run, args=(k,), name=f"rec-{k}", daemon=True) for k in TRACK_FILES]
        for t in threads:
            t.start()
        for kind, event in ready.items():
            event.wait(self._open_timeout_s)

        started = [k for k in TRACK_FILES if opened.get(k)]
        # Guarda todas: uma trilha que abriu depois do tempo limite também é parada e esperada.
        self._threads = threads
        if not started:
            self.stop()
            raise NoAudioDeviceError("Nenhum dispositivo de áudio disponível (som do PC nem microfone).")
        return started

    def _record(self, kind: str, track: TrackRecorder, stop: threading.Event) -> None:
        try:
            while not stop.is_set():
                track.step()
                time.sleep(self._idle_sleep_s)
        except Exception:
            log.exception("A trilha %s parou de gravar por um erro", kind)
        finally:
            try:
                track.close()
            except Exception:
                log.exception("Erro ao fechar a trilha %s", kind)

    def stop(self) -> None:
        self._stop.set()
        for t in self._threads:
            t.join(timeout=self._stop_timeout_s)
            if t.is_alive():
                log.warning("A thread %s não terminou a tempo", t.name)
        self._threads = []
