"""Captura de áudio no Windows (WASAPI, via biblioteca soundcard). Só funciona no Windows."""
from __future__ import annotations

import contextlib
import ctypes
import logging
from collections.abc import Iterator

import numpy as np

from meet_notes.recorder import KIND_OTHERS, DeviceInfo

log = logging.getLogger(__name__)

CAPTURE_RATE = 48000
COINIT_MULTITHREADED = 0x0


@contextlib.contextmanager
def _com_initialized() -> Iterator[None]:
    """Cada thread que usa áudio do Windows precisa inicializar o COM."""
    ole32 = ctypes.windll.ole32
    hr = ole32.CoInitializeEx(None, COINIT_MULTITHREADED)
    try:
        yield
    finally:
        if hr in (0, 1):  # S_OK, S_FALSE
            ole32.CoUninitialize()


class SoundcardSource:
    rate = CAPTURE_RATE

    def __init__(self, microphone) -> None:
        self._recorder = microphone.recorder(samplerate=CAPTURE_RATE)
        self._recorder.__enter__()

    def read(self) -> np.ndarray:
        # numframes=None: devolve o que houver; em silêncio total, a soundcard devolve zeros.
        data = self._recorder.record(numframes=None)
        if data.size == 0:
            return np.zeros(0, dtype=np.float32)
        return data.mean(axis=1).astype(np.float32)

    def close(self) -> None:
        self._recorder.__exit__(None, None, None)


class WindowsAudioBackend:
    def thread_context(self) -> contextlib.AbstractContextManager:
        return _com_initialized()

    def default_device(self, kind: str) -> DeviceInfo | None:
        import soundcard as sc

        try:
            device = sc.default_speaker() if kind == KIND_OTHERS else sc.default_microphone()
            return DeviceInfo(id=device.id, name=device.name)
        except Exception as e:  # nenhum dispositivo padrão
            log.info("Sem dispositivo padrão para %s: %s", kind, e)
            return None

    def open(self, kind: str, device: DeviceInfo) -> SoundcardSource:
        import soundcard as sc

        # Para "Outros", o "microfone" é o loopback do alto-falante padrão (o que você ouve).
        microphone = sc.get_microphone(device.id, include_loopback=(kind == KIND_OTHERS))
        return SoundcardSource(microphone)
