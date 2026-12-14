import threading
import time
from datetime import datetime
from pathlib import Path

import pytest

from meet_notes.config import Config
from meet_notes.controller import Controller
from meet_notes.models import SessionMeta
from meet_notes.pipeline import STATUS_NO_SPEECH, STATUS_OK, STATUS_PENDING, PipelineResult
from meet_notes.recorder import KIND_ME, KIND_OTHERS, NoAudioDeviceError
from meet_notes.session import META_FILE, PENDING_DIR, new_session_dir


class FakeRecorder:
    def __init__(self, tracks=(KIND_OTHERS, KIND_ME), error=None):
        self.tracks = list(tracks)
        self.error = error
        self.started, self.stopped = [], 0

    def start(self, session_dir):
        if self.error:
            raise self.error
        self.started.append(session_dir)
        return self.tracks

    def stop(self):
        self.stopped += 1


class FakePipeline:
    def __init__(self, status=STATUS_OK, error=None):
        self.status, self.error, self.processed = status, error, []

    def process(self, session_dir):
        self.processed.append(session_dir)
        if self.error:
            raise self.error
        return PipelineResult(self.status, Path("t.md"), Path("r.md"), message="sem internet")


class FakeNotifier:
    def __init__(self):
        self.events = []

    def info(self, title, message, open_path=None):
        self.events.append(("info", title, open_path))

    def error(self, title, message):
        self.events.append(("error", title, None))


class Clock:
    def __init__(self):
        self.t = datetime(2026, 12, 14, 14, 0)

    def __call__(self):
        return self.t


@pytest.fixture
def make(tmp_path):
    def _make(recorder=None, pipeline=None, title="Kickoff"):
        clock = Clock()
        ctrl = Controller(
            Config(output_dir=tmp_path),
            recorder or FakeRecorder(),
            pipeline or FakePipeline(),
            FakeNotifier(),
            ask_title=lambda: title,
            now=clock,
            run_async=lambda fn: fn(),  # síncrono nos testes
        )
        return ctrl, clock

    return _make


def test_toggle_starts_and_stops_and_processes(make):
    ctrl, clock = make()
    ctrl.toggle()
    assert ctrl.is_recording
    session = ctrl._recorder.started[0]
    clock.t = datetime(2026, 12, 14, 15, 2)
    ctrl.toggle()
    assert not ctrl.is_recording
    assert ctrl._recorder.stopped == 1
    assert ctrl._pipeline.processed == [session]
    meta = SessionMeta.load(session / META_FILE)
    assert meta.ended_at == datetime(2026, 12, 14, 15, 2)
    assert meta.title == "Kickoff"
    assert meta.partial is False
    assert ctrl._notifier.events[-1] == ("info", "Resumo pronto", Path("r.md"))


def test_blank_title_is_not_saved(make):
    ctrl, _ = make(title="   ")
    ctrl.start()
    session = ctrl._recorder.started[0]
    ctrl.stop()
    assert SessionMeta.load(session / META_FILE).title is None


def test_partial_recording_is_flagged(make):
    ctrl, _ = make(recorder=FakeRecorder(tracks=[KIND_ME]))
    ctrl.start()
    session = ctrl._recorder.started[0]
    assert ctrl._notifier.events[0][:2] == ("error", "Gravação parcial")
    ctrl.stop()
    assert SessionMeta.load(session / META_FILE).partial is True


def test_no_device_cleans_up(make, tmp_path):
    ctrl, _ = make(recorder=FakeRecorder(error=NoAudioDeviceError("nada")))
    ctrl.start()
    assert not ctrl.is_recording
    assert list((tmp_path / PENDING_DIR).iterdir()) == []
    assert ctrl._notifier.events == [("error", "Não foi possível gravar", None)]


def test_pending_summary_notifies_error(make):
    ctrl, _ = make(pipeline=FakePipeline(status=STATUS_PENDING))
    ctrl.start()
    ctrl.stop()
    assert ctrl._notifier.events[-1][:2] == ("error", "Resumo pendente")


def test_no_speech_notifies_info(make):
    ctrl, _ = make(pipeline=FakePipeline(status=STATUS_NO_SPEECH))
    ctrl.start()
    ctrl.stop()
    assert ctrl._notifier.events[-1] == ("info", "Nada relevante gravado", Path("t.md"))


def test_pipeline_crash_is_reported(make):
    ctrl, _ = make(pipeline=FakePipeline(error=RuntimeError("boom")))
    ctrl.start()
    ctrl.stop()
    assert ctrl._notifier.events[-1][:2] == ("error", "Erro ao processar a reunião")


def test_pending_excludes_current_recording_and_processes_others(make, tmp_path):
    ctrl, _ = make()
    old = new_session_dir(tmp_path, datetime(2026, 12, 13, 10, 0))
    SessionMeta(started_at=datetime(2026, 12, 13, 10, 0)).save(old / META_FILE)
    ctrl.start()
    assert ctrl.pending() == [old]
    ctrl.process_pending()
    assert ctrl._pipeline.processed == [old]


def _controller(tmp_path, recorder, pipeline, ask_title=lambda: None, run_async=lambda fn: fn()):
    return Controller(
        Config(output_dir=tmp_path), recorder, pipeline, FakeNotifier(),
        ask_title=ask_title, now=Clock(), run_async=run_async,
    )


def test_just_stopped_session_is_not_pending_while_title_dialog_is_open(tmp_path):
    deferred = []
    recorder, pipeline = FakeRecorder(), FakePipeline()
    ctrl = _controller(tmp_path, recorder, pipeline, run_async=deferred.append)
    ctrl.start()
    ctrl.stop()
    assert ctrl.pending() == []  # diálogo de título ainda aberto
    deferred.pop()()  # o usuário responde; processa
    assert pipeline.processed == recorder.started
    # O FakePipeline não apaga a sessão: depois de processada, ela deixa de estar "ocupada".
    assert ctrl.pending() == recorder.started


def test_new_session_is_not_pending_while_devices_open(tmp_path):
    seen = []

    class SlowRecorder(FakeRecorder):
        def start(self, session_dir):
            seen.append(ctrl.pending())
            return super().start(session_dir)

    ctrl = _controller(tmp_path, SlowRecorder(), FakePipeline())
    ctrl.start()
    assert seen == [[]]


def test_title_dialog_failure_still_processes(tmp_path):
    def broken_dialog():
        raise RuntimeError("tkinter indisponível")

    recorder, pipeline = FakeRecorder(), FakePipeline()
    ctrl = _controller(tmp_path, recorder, pipeline, ask_title=broken_dialog)
    ctrl.start()
    ctrl.stop()
    assert pipeline.processed == recorder.started
    assert ctrl.pending() == recorder.started  # não ficou presa como "ocupada"


def test_concurrent_start_creates_one_session(tmp_path):
    class SlowRecorder(FakeRecorder):
        def start(self, session_dir):
            time.sleep(0.1)
            return super().start(session_dir)

    recorder = SlowRecorder()
    ctrl = _controller(tmp_path, recorder, FakePipeline())
    threads = [threading.Thread(target=ctrl.start) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(recorder.started) == 1


def test_is_busy_until_processing_ends(tmp_path):
    deferred = []
    ctrl = _controller(tmp_path, FakeRecorder(), FakePipeline(), run_async=deferred.append)
    assert not ctrl.is_busy
    ctrl.start()
    ctrl.stop()
    assert ctrl.is_busy
    waiter = threading.Thread(target=ctrl.wait_idle, kwargs={"poll_s": 0.01})
    waiter.start()
    deferred.pop()()
    waiter.join(timeout=2)
    assert not waiter.is_alive() and not ctrl.is_busy
