"""Captura de áudio no Windows (WASAPI, via biblioteca soundcard). Só funciona no Windows."""
from __future__ import annotations

import contextlib
import ctypes
import logging
from collections.abc import Iterator

import numpy as np

# Importar aqui, na thread principal, ANTES de qualquer CoInitializeEx: ao ser importada, a
# soundcard inicializa o COM e trata S_FALSE ("já inicializado") como erro. Importada dentro
# de uma thread de gravação (que já chamou CoInitializeEx), ela falharia sempre.
import soundcard as sc

from meet_notes.recorder import KIND_OTHERS, DeviceInfo

log = logging.getLogger(__name__)

CAPTURE_RATE = 48000
BUFFER_FRAMES = CAPTURE_RATE // 2  # 0,5 s de folga no buffer do WASAPI
READ_FRAMES = CAPTURE_RATE // 10  # cada leitura espera 100 ms de áudio (ritmo real)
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
        self._recorder = microphone.recorder(samplerate=CAPTURE_RATE, blocksize=BUFFER_FRAMES)
        self._recorder.__enter__()

    def read(self) -> np.ndarray:
        # Bloco fixo: a leitura espera 100 ms de áudio, sem deixar o buffer transbordar.
        # Em silêncio total (loopback sem som), a soundcard devolve zeros.
        data = self._recorder.record(numframes=READ_FRAMES)
        if data.size == 0:
            return np.zeros(0, dtype=np.float32)
        return data.mean(axis=1).astype(np.float32)

    def close(self) -> None:
        self._recorder.__exit__(None, None, None)


class WindowsAudioBackend:
    def thread_context(self) -> contextlib.AbstractContextManager:
        return _com_initialized()

    def default_device(self, kind: str) -> DeviceInfo | None:
        try:
            device = sc.default_speaker() if kind == KIND_OTHERS else sc.default_microphone()
            return DeviceInfo(id=device.id, name=device.name)
        except Exception as e:  # nenhum dispositivo padrão
            log.info("Sem dispositivo padrão para %s: %s", kind, e)
            return None

    def open(self, kind: str, device: DeviceInfo) -> SoundcardSource:
        # Para "Outros", o "microfone" é o loopback do alto-falante padrão (o que você ouve).
        microphone = sc.get_microphone(device.id, include_loopback=(kind == KIND_OTHERS))
        return SoundcardSource(microphone)
