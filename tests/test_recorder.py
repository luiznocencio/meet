import contextlib
import threading
import time
import wave

import numpy as np
import pytest

from meet_notes.recorder import (
    KIND_ME,
    KIND_OTHERS,
    TARGET_RATE,
    DeviceInfo,
    NoAudioDeviceError,
    Recorder,
    TrackRecorder,
    TrackWriter,
)
from meet_notes.session import ME_WAV, OTHERS_WAV


def _frames(path):
    with wave.open(str(path), "rb") as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, TARGET_RATE)
        return w.getnframes()


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class FakeSource:
    def __init__(self, rate=TARGET_RATE, fail=False):
        self.rate = rate
        self.fail = fail
        self.closed = False

    def read(self):
        if self.fail:
            raise RuntimeError("device gone")
        return np.full(int(self.rate * 0.1), 0.1, dtype=np.float32)  # 100 ms

    def close(self):
        self.closed = True


class FakeBackend:
    def __init__(self, devices=None, rate=TARGET_RATE):
        self.devices = devices if devices is not None else {
            KIND_OTHERS: DeviceInfo("spk1", "Alto-falantes"),
            KIND_ME: DeviceInfo("mic1", "Microfone"),
        }
        self.rate = rate
        self.opened = []

    def thread_context(self):
        return contextlib.nullcontext()

    def default_device(self, kind):
        return self.devices.get(kind)

    def open(self, kind, device):
        self.opened.append((kind, device.id))
        return FakeSource(self.rate)


def test_writer_resamples_48k_to_16k(tmp_path):
    w = TrackWriter(tmp_path / "a.wav")
    for i in range(10):  # 10 blocos de 100 ms a 48 kHz = 1 s
        w.feed(np.zeros(4800, dtype=np.float32), 48000, elapsed_end=(i + 1) * 0.1)
    w.close(end_seconds=1.0)
    assert abs(_frames(tmp_path / "a.wav") - TARGET_RATE) < 200


def test_writer_pads_gaps_but_not_jitter(tmp_path):
    w = TrackWriter(tmp_path / "a.wav")
    w.feed(np.zeros(1600, dtype=np.float32), TARGET_RATE, elapsed_end=0.1)
    w.feed(np.zeros(1600, dtype=np.float32), TARGET_RATE, elapsed_end=0.5)  # atraso de 0,3 s: ignora
    assert w.frames_written == 3200
    w.feed(np.zeros(1600, dtype=np.float32), TARGET_RATE, elapsed_end=3.1)  # lacuna de ~2,8 s: preenche
    assert w.frames_written == int(3.1 * TARGET_RATE)
    w.close(end_seconds=10.0)  # sem dados no fim: completa até o fim da gravação
    assert _frames(tmp_path / "a.wav") == 10 * TARGET_RATE


def test_track_switches_device_when_default_changes(tmp_path):
    clock, backend = FakeClock(), FakeBackend()
    track = TrackRecorder(KIND_OTHERS, tmp_path / OTHERS_WAV, backend, clock, t0=0.0)
    assert track.open()
    clock.t = 0.1
    track.step()
    backend.devices[KIND_OTHERS] = DeviceInfo("fone", "Fone de ouvido")
    clock.t = 2.5
    track.step()
    assert backend.opened == [(KIND_OTHERS, "spk1"), (KIND_OTHERS, "fone")]
    track.close()


def test_track_reopens_after_read_failure(tmp_path):
    clock, backend = FakeClock(), FakeBackend()
    track = TrackRecorder(KIND_ME, tmp_path / ME_WAV, backend, clock, t0=0.0)
    track.open()
    track._source.fail = True
    clock.t = 0.1
    track.step()  # falha: fecha a fonte
    assert track._source is None
    clock.t = 2.5
    track.step()  # verificação periódica reabre
    assert len(backend.opened) == 2
    clock.t = 10.0
    track.close()
    assert _frames(tmp_path / ME_WAV) == 10 * TARGET_RATE  # lacuna virou silêncio


def test_track_open_fails_without_device(tmp_path):
    track = TrackRecorder(KIND_ME, tmp_path / ME_WAV, FakeBackend(devices={}), FakeClock(), 0.0)
    assert track.open() is False
    track.close()
    assert not (tmp_path / ME_WAV).exists()


def test_recorder_records_both_tracks(tmp_path):
    rec = Recorder(FakeBackend(), idle_sleep_s=0.01)
    assert set(rec.start(tmp_path)) == {KIND_ME, KIND_OTHERS}
    assert rec.is_recording
    time.sleep(0.2)
    rec.stop()
    assert not rec.is_recording
    assert _frames(tmp_path / ME_WAV) > 0
    assert _frames(tmp_path / OTHERS_WAV) > 0


def test_recorder_with_only_microphone(tmp_path):
    rec = Recorder(FakeBackend(devices={KIND_ME: DeviceInfo("mic1", "Mic")}), idle_sleep_s=0.01)
    assert rec.start(tmp_path) == [KIND_ME]
    rec.stop()
    assert (tmp_path / ME_WAV).exists()
    assert not (tmp_path / OTHERS_WAV).exists()


def test_recorder_without_any_device(tmp_path):
    rec = Recorder(FakeBackend(devices={}), idle_sleep_s=0.01)
    with pytest.raises(NoAudioDeviceError):
        rec.start(tmp_path)
    assert not rec.is_recording


def _rec_threads():
    return [t for t in threading.enumerate() if t.name.startswith("rec-") and t.is_alive()]


class BlockingBackend(FakeBackend):
    """A primeira leitura de cada trilha fica presa até `release` (imita um driver travado)."""

    def __init__(self):
        super().__init__()
        self.release = threading.Event()

    def open(self, kind, device):
        source = super().open(kind, device)
        release, read = self.release, source.read
        source.read = lambda: (release.wait(5), read())[1]
        return source


def test_slow_thread_from_previous_session_never_resumes(tmp_path):
    backend = BlockingBackend()
    rec = Recorder(backend, idle_sleep_s=0.01, stop_timeout_s=0.05)
    (tmp_path / "s1").mkdir()
    (tmp_path / "s2").mkdir()
    rec.start(tmp_path / "s1")
    rec.stop()  # as threads da sessão 1 continuam presas na leitura
    old = _rec_threads()
    assert len(old) == 2
    rec.start(tmp_path / "s2")
    backend.release.set()
    for t in old:
        t.join(timeout=2)
    assert not any(t.is_alive() for t in old)
    rec.stop()


def test_track_opened_after_timeout_is_still_stopped(tmp_path):
    class SlowOthers(FakeBackend):
        def open(self, kind, device):
            source = super().open(kind, device)
            if kind == KIND_OTHERS:
                time.sleep(0.3)
                close = source.close
                source.close = lambda: (time.sleep(0.3), close())  # stop() precisa esperar por ela
            return source

    rec = Recorder(SlowOthers(), idle_sleep_s=0.01, open_timeout_s=0.05)
    assert rec.start(tmp_path) == [KIND_ME]
    time.sleep(0.4)  # agora a trilha "outros" também abriu
    rec.stop()
    assert _rec_threads() == []


def test_writer_close_releases_file_even_on_error(tmp_path):
    w = TrackWriter(tmp_path / "a.wav")

    def disk_full(seconds):
        raise OSError("disco cheio")

    w.pad_to = disk_full
    with pytest.raises(OSError):
        w.close(1.0)
    assert w._wav._file is None  # o arquivo foi fechado


def test_track_error_is_logged_and_file_closed(tmp_path, caplog, monkeypatch):
    def broken_feed(self, samples, rate, elapsed_end):
        raise ValueError("falha no soxr")

    monkeypatch.setattr(TrackWriter, "feed", broken_feed)
    rec = Recorder(FakeBackend(devices={KIND_ME: DeviceInfo("mic1", "Mic")}), idle_sleep_s=0.01)
    with caplog.at_level("ERROR"):
        rec.start(tmp_path)
        time.sleep(0.1)
        rec.stop()
    assert "parou de gravar" in caplog.text
    assert _frames(tmp_path / ME_WAV) == 0


def test_track_that_crashes_while_opening_is_logged_without_waiting(tmp_path, caplog):
    class BrokenSpeaker(FakeBackend):
        def default_device(self, kind):
            if kind == KIND_OTHERS:
                raise RuntimeError("Error 0x100000001")
            return super().default_device(kind)

    rec = Recorder(BrokenSpeaker(), idle_sleep_s=0.01)  # open_timeout_s padrão: 10 s
    started_at = time.monotonic()
    with caplog.at_level("ERROR"):
        assert rec.start(tmp_path) == [KIND_ME]
    assert time.monotonic() - started_at < 2
    assert "abrir a trilha outros" in caplog.text
    rec.stop()
