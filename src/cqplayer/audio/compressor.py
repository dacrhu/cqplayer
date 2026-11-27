"""Master feed-forward compressor, run block-by-block inside the output
callback (cqplayer.audio.engine).

Design: a one-pole envelope detector (``scipy.signal.lfilter``, so the
per-sample recursion runs in C, not Python) tracks the signal level with
separate attack and release time constants; a static gain curve above the
threshold is then applied sample-accurately. All parameters are plain
attributes that the GUI thread can rewrite live between callbacks -- the
next block just picks up the new values, same pattern the reference
project's SidetonePlayback uses for its own live-tweakable fields.

``enabled = False`` makes ``process`` return the block untouched (not even a
copy), so leaving the compressor off costs nothing.

Nothing here opens an audio device; ``process`` is a pure function of its
input plus the small carried-over filter state, so it's exercised directly
in tests.
"""

from __future__ import annotations

import numpy as np
from scipy.signal import lfilter

# Level floor for the detector's dB conversion, so digital silence maps to a
# finite, very-low dB value instead of -inf.
_LEVEL_FLOOR = 1e-7


class Compressor:
    def __init__(
        self,
        *,
        enabled: bool = False,
        threshold_db: float = -18.0,
        ratio: float = 3.0,
        attack_ms: float = 10.0,
        release_ms: float = 120.0,
        makeup_db: float = 0.0,
    ) -> None:
        self.enabled = enabled
        self.threshold_db = float(threshold_db)
        self.ratio = float(ratio)
        self.attack_ms = float(attack_ms)
        self.release_ms = float(release_ms)
        self.makeup_db = float(makeup_db)

        # Detector state carried between blocks: the last envelope value
        # (linear amplitude). Starts at silence.
        self._env = 0.0

    def reset(self) -> None:
        self._env = 0.0

    def update(
        self,
        *,
        enabled: bool | None = None,
        threshold_db: float | None = None,
        ratio: float | None = None,
        attack_ms: float | None = None,
        release_ms: float | None = None,
        makeup_db: float | None = None,
    ) -> None:
        """Live parameter update from the GUI thread. Only the given fields
        change; the detector state is left alone so an adjustment mid-play
        doesn't click."""
        if enabled is not None:
            self.enabled = enabled
        if threshold_db is not None:
            self.threshold_db = float(threshold_db)
        if ratio is not None:
            self.ratio = float(ratio)
        if attack_ms is not None:
            self.attack_ms = float(attack_ms)
        if release_ms is not None:
            self.release_ms = float(release_ms)
        if makeup_db is not None:
            self.makeup_db = float(makeup_db)

    def process(self, block: np.ndarray, samplerate: int) -> np.ndarray:
        """Return ``block`` compressed. 1-D float32 in, 1-D float32 out
        (the engine runs a single mono bus and fans it out to both output
        channels afterwards).

        A disabled compressor returns the input array as-is.
        """
        if not self.enabled:
            return block

        rectified = np.abs(block.astype(np.float64))

        # One-pole smoothing with an attack coefficient when the rectified
        # signal is rising toward the envelope and a release coefficient
        # when it's falling. Splitting the block at rising/falling regions
        # is overkill here; instead run two passes and pick per-sample,
        # which is still all vectorised C work.
        attack_coeff = _one_pole_coeff(self.attack_ms, samplerate)
        release_coeff = _one_pole_coeff(self.release_ms, samplerate)

        env_attack, _ = lfilter([1 - attack_coeff], [1, -attack_coeff], rectified, zi=[self._env * attack_coeff])
        env_release, _ = lfilter([1 - release_coeff], [1, -release_coeff], rectified, zi=[self._env * release_coeff])
        env = np.where(rectified >= env_release, env_attack, env_release)
        self._env = float(env[-1])

        env_db = 20.0 * np.log10(np.maximum(env, _LEVEL_FLOOR))
        over_db = env_db - self.threshold_db
        # Amount (in dB) to pull the signal down: only where it's over the
        # threshold, scaled by (1 - 1/ratio).
        reduction_db = np.where(over_db > 0.0, over_db * (1.0 - 1.0 / self.ratio), 0.0)

        gain = 10.0 ** ((self.makeup_db - reduction_db) / 20.0)
        return (block.astype(np.float64) * gain).astype(np.float32)


def _one_pole_coeff(time_ms: float, samplerate: int) -> float:
    """Pole location for a one-pole low-pass whose step response reaches
    ~63% in ``time_ms``. Clamped away from exactly 0/1 for degenerate
    inputs."""
    time_ms = max(time_ms, 0.01)
    coeff = float(np.exp(-1.0 / (samplerate * (time_ms / 1000.0))))
    return min(max(coeff, 0.0), 0.999999)
