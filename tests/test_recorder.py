"""Recorder callback: level tracking always, accumulation only while armed."""

from __future__ import annotations

import numpy as np

from cqplayer.audio.recorder import Recorder


def _feed(recorder: Recorder, block: np.ndarray) -> None:
    recorder._callback(block.reshape(-1, 1), len(block), None, None)


def test_input_peak_tracks_without_recording():
    recorder = Recorder()
    _feed(recorder, np.full(256, 0.25, dtype=np.float32))
    assert abs(recorder.input_peak() - 0.25) < 1e-6
    assert recorder.is_recording is False


def test_accumulates_only_between_start_and_stop():
    recorder = Recorder()
    _feed(recorder, np.full(256, 0.1, dtype=np.float32))  # ignored

    recorder.start_recording()
    _feed(recorder, np.full(256, 0.2, dtype=np.float32))
    _feed(recorder, np.full(256, 0.3, dtype=np.float32))
    captured = recorder.stop_recording()

    assert len(captured) == 512
    assert np.allclose(captured[:256], 0.2)
    assert np.allclose(captured[256:], 0.3)

    _feed(recorder, np.full(256, 0.9, dtype=np.float32))  # ignored again
    assert len(recorder.stop_recording()) == 0


def test_multichannel_device_input_is_monoized():
    # sounddevice hands a 2-D (frames, channels) buffer even from a 1-ch
    # stream; a genuinely multichannel device would give >1 column. Either
    # way the recorder keeps a single (mono) channel.
    recorder = Recorder()
    recorder.start_recording()
    block = np.column_stack(
        [np.full(128, 0.2, dtype=np.float32), np.full(128, -0.5, dtype=np.float32)]
    )
    recorder._callback(block, 128, None, None)
    captured = recorder.stop_recording()
    assert captured.ndim == 1
    assert len(captured) == 128
    assert np.allclose(captured, 0.2)  # channel 0


def test_empty_recording_returns_empty_array():
    recorder = Recorder()
    recorder.start_recording()
    out = recorder.stop_recording()
    assert isinstance(out, np.ndarray)
    assert len(out) == 0


def test_auto_stops_at_frame_limit():
    recorder = Recorder(samplerate=1000)
    recorder._max_frames = 2048
    recorder.start_recording()
    for _ in range(4):
        _feed(recorder, np.zeros(1024, dtype=np.float32))
    assert recorder.is_recording is False
    assert recorder.take_limit_hit() is True
    assert recorder.take_limit_hit() is False
