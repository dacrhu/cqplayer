"""AudioEngine mixer/callback behaviour, without opening a real device."""

from __future__ import annotations

import numpy as np

from cqplayer.audio.compressor import Compressor
from cqplayer.audio.engine import CHANNELS, AudioEngine


def _run_callback(engine: AudioEngine, frames: int) -> np.ndarray:
    out = np.zeros((frames, CHANNELS), dtype=np.float32)
    engine._callback(out, frames, None, None)
    return out


def test_idle_output_is_silence():
    engine = AudioEngine(compressor=Compressor(enabled=False))
    assert np.allclose(_run_callback(engine, 512), 0.0)
    assert engine.output_peak() == 0.0


def test_mono_clip_is_duplicated_to_both_channels():
    engine = AudioEngine(compressor=Compressor(enabled=False))
    engine.set_volume(1.0)
    engine._volume_current = 1.0
    samples = np.linspace(0.1, 0.5, 800, dtype=np.float32)
    engine.play(samples, slot_index=3)

    assert engine.is_playing()
    assert engine.active_slot() == 3

    first = _run_callback(engine, 512)
    assert np.allclose(first[:, 0], samples[:512], atol=1e-6)
    assert np.allclose(first[:, 1], samples[:512], atol=1e-6)  # left == right

    second = _run_callback(engine, 512)  # 288 real samples, then silence
    assert np.allclose(second[:288, 0], samples[512:], atol=1e-6)
    assert np.allclose(second[288:], 0.0)

    assert engine.take_finished() is True
    assert engine.take_finished() is False
    assert not engine.is_playing()


def test_stereo_input_is_downmixed_then_fanned_out():
    engine = AudioEngine(compressor=Compressor(enabled=False))
    engine.set_volume(1.0)
    engine._volume_current = 1.0
    stereo = np.column_stack(
        [np.full(256, 0.4, dtype=np.float32), np.full(256, 0.2, dtype=np.float32)]
    )
    engine.play(stereo, slot_index=0)
    out = _run_callback(engine, 256)
    # mean of 0.4 and 0.2 -> 0.3, on both output channels
    assert np.allclose(out[:, 0], 0.3, atol=1e-6)
    assert np.allclose(out[:, 1], 0.3, atol=1e-6)


def test_volume_gain_is_applied_and_peak_reported():
    engine = AudioEngine(compressor=Compressor(enabled=False))
    engine.set_volume(0.5)
    engine._volume_current = 0.5  # skip the ramp for a deterministic check
    engine.play(np.full(256, 0.8, dtype=np.float32), slot_index=0)
    out = _run_callback(engine, 256)
    assert np.allclose(out, 0.4, atol=1e-6)
    assert abs(engine.output_peak() - 0.4) < 1e-6


def test_stop_is_not_reported_as_finished():
    engine = AudioEngine(compressor=Compressor(enabled=False))
    engine.play(np.ones(1000, dtype=np.float32), slot_index=0)
    _run_callback(engine, 128)
    engine.stop()
    assert engine.take_finished() is False
    assert engine.playback_progress() is None


def test_play_replaces_previous_slot():
    engine = AudioEngine(compressor=Compressor(enabled=False))
    engine.play(np.ones(1000, dtype=np.float32), slot_index=1)
    _run_callback(engine, 100)
    engine.play(np.full(1000, 0.2, dtype=np.float32), slot_index=5)
    assert engine.active_slot() == 5
    progress = engine.playback_progress()
    assert progress is not None and progress[0] == 0
