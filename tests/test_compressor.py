"""Compressor DSP, exercised by calling process() directly on blocks."""

from __future__ import annotations

import numpy as np

from cqplayer.audio.compressor import Compressor

SR = 48_000


def _db(linear: float) -> float:
    return 20.0 * np.log10(linear)


def _steady_tone(amplitude: float, seconds: float = 0.5) -> np.ndarray:
    n = int(SR * seconds)
    return (amplitude * np.sin(2 * np.pi * 400 * np.arange(n) / SR)).astype(np.float32)


def _process_in_blocks(comp: Compressor, signal: np.ndarray, block: int = 1024) -> np.ndarray:
    out = []
    for start in range(0, len(signal), block):
        out.append(comp.process(signal[start:start + block], SR))
    return np.concatenate(out)


def test_disabled_returns_input_untouched():
    comp = Compressor(enabled=False)
    block = _steady_tone(0.9, 0.05)
    assert comp.process(block, SR) is block


def test_below_threshold_is_left_alone():
    comp = Compressor(enabled=True, threshold_db=-12.0, ratio=4.0, makeup_db=0.0)
    signal = _steady_tone(0.1)  # -20 dBFS, below the -12 dB threshold
    out = _process_in_blocks(comp, signal)
    tail = out[-4096:]
    assert np.max(np.abs(tail)) < 0.12  # essentially unchanged


def test_above_threshold_is_reduced_toward_expected_gain():
    threshold_db = -18.0
    ratio = 4.0
    comp = Compressor(
        enabled=True, threshold_db=threshold_db, ratio=ratio,
        attack_ms=5.0, release_ms=50.0, makeup_db=0.0,
    )
    amp = 0.5  # ~ -6 dBFS, 12 dB over threshold
    signal = _steady_tone(amp, seconds=1.0)
    out = _process_in_blocks(comp, signal)
    tail_peak = float(np.max(np.abs(out[-8192:])))

    over_db = _db(amp) - threshold_db
    expected_out_db = threshold_db + over_db / ratio
    # Detector/attack means it won't be textbook-exact; allow a wide band
    # but confirm it landed well below the uncompressed level and near the
    # predicted output.
    assert _db(tail_peak) < _db(amp) - 4.0
    assert abs(_db(tail_peak) - expected_out_db) < 4.0


def test_makeup_gain_lifts_a_below_threshold_signal():
    comp = Compressor(enabled=True, threshold_db=-6.0, ratio=2.0, makeup_db=6.0)
    signal = _steady_tone(0.1, seconds=0.5)
    out = _process_in_blocks(comp, signal)
    tail_peak = float(np.max(np.abs(out[-4096:])))
    assert tail_peak > 0.15  # ~ +6 dB on 0.1


def test_state_continuity_no_giant_jump_at_block_boundary():
    comp = Compressor(enabled=True, threshold_db=-24.0, ratio=6.0, attack_ms=10.0, release_ms=100.0)
    signal = _steady_tone(0.7, seconds=0.2)
    a = comp.process(signal[:1024], SR)
    b = comp.process(signal[1024:2048], SR)
    boundary_gap = abs(abs(b[0]) - abs(a[-1]))
    assert boundary_gap < 0.2
