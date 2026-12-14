import wave
from types import SimpleNamespace

import pytest

from meet_notes.models import Segment
from meet_notes.transcriber import Transcriber


def _wav(path, seconds=1.0):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * int(16000 * seconds))
    return path


class FakeModel:
    def __init__(self, device, fail_on_transcribe=False):
        self.device = device
        self.fail = fail_on_transcribe
        self.kwargs = None

    def transcribe(self, path, **kwargs):
        self.kwargs = kwargs

        def gen():
            if self.fail:
                raise RuntimeError("CUDA failed with error out of memory")
            yield SimpleNamespace(start=0.0, end=1.5, text=f" olá ({self.device}) ")

        return gen(), None


class Factory:
    def __init__(self, gpu_load_fails=False, gpu_run_fails=False):
        self.gpu_load_fails = gpu_load_fails
        self.gpu_run_fails = gpu_run_fails
        self.calls = []

    def __call__(self, name, device, compute_type):
        self.calls.append((name, device, compute_type))
        if device == "cuda" and self.gpu_load_fails:
            raise ValueError("no CUDA")
        return FakeModel(device, fail_on_transcribe=device == "cuda" and self.gpu_run_fails)


def test_uses_gpu_model_by_default(tmp_path):
    factory = Factory()
    t = Transcriber("large-v3-turbo", "small", None, model_factory=factory)
    assert t.transcribe(_wav(tmp_path / "a.wav")) == [Segment(0.0, 1.5, "olá (cuda)")]
    assert factory.calls == [("large-v3-turbo", "cuda", "float16")]
    assert t.using_cpu is False


def test_passes_language_options(tmp_path):
    factory = Factory()
    t = Transcriber("m", "s", None, model_factory=factory)
    t.transcribe(_wav(tmp_path / "a.wav"))
    assert t._model.kwargs == {"language": None, "multilingual": True, "vad_filter": True, "beam_size": 5}
    t2 = Transcriber("m", "s", "pt", model_factory=Factory())
    t2.transcribe(_wav(tmp_path / "b.wav"))
    assert t2._model.kwargs["language"] == "pt"
    assert t2._model.kwargs["multilingual"] is False


def test_falls_back_to_cpu_when_gpu_load_fails(tmp_path):
    messages = []
    factory = Factory(gpu_load_fails=True)
    t = Transcriber("large-v3-turbo", "small", None, model_factory=factory, on_fallback=messages.append)
    assert t.transcribe(_wav(tmp_path / "a.wav")) == [Segment(0.0, 1.5, "olá (cpu)")]
    assert factory.calls[-1] == ("small", "cpu", "int8")
    assert t.using_cpu is True
    assert len(messages) == 1


def test_falls_back_to_cpu_when_gpu_fails_mid_transcription(tmp_path):
    factory = Factory(gpu_run_fails=True)
    t = Transcriber("large-v3-turbo", "small", None, model_factory=factory)
    assert t.transcribe(_wav(tmp_path / "a.wav")) == [Segment(0.0, 1.5, "olá (cpu)")]
    assert t.using_cpu is True


def test_cpu_error_is_raised(tmp_path):
    def always_broken(name, device, compute_type):
        return FakeModel(device, fail_on_transcribe=True)

    t = Transcriber("m", "s", None, model_factory=always_broken)
    t._use_cpu()
    with pytest.raises(RuntimeError):
        t.transcribe(_wav(tmp_path / "a.wav"))


def test_missing_or_empty_file_returns_empty(tmp_path):
    factory = Factory()
    t = Transcriber("m", "s", None, model_factory=factory)
    assert t.transcribe(tmp_path / "nao-existe.wav") == []
    assert t.transcribe(_wav(tmp_path / "vazio.wav", seconds=0)) == []
    assert factory.calls == []  # nem carrega o modelo
