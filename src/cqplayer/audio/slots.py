"""The 8 audio slots: load, save, and format-normalize their contents.

Every slot is stored on disk as a single mono 48 kHz WAV under
``paths.slots_dir()`` (``slot1.wav`` .. ``slot8.wav``). Recording writes one
straight from the input stream; "open file" decodes whatever the user picked
(WAV/FLAC/OGG via libsndfile), downmixes to mono and resamples to 48 kHz,
then writes the same canonical WAV.

Mono storage keeps the realtime playback callback trivial. Playback still
comes out of *both* speakers: the output stream is stereo and the engine
writes the mono block to both channels (see ``audio.engine``).

``SlotStore`` caches decoded samples in memory (8 short clips -- a CQ call is
seconds long) so repeated Play presses don't re-read the file.
"""

from __future__ import annotations

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

from cqplayer.paths import slots_dir

SLOT_COUNT = 8
TARGET_SAMPLERATE = 48_000

# Hard cap on how much audio a single slot may hold, so a runaway recording
# or a huge imported file can't exhaust memory. 10 minutes is far longer
# than any realistic pre-recorded over.
MAX_SLOT_SECONDS = 600
_MAX_SLOT_FRAMES = MAX_SLOT_SECONDS * TARGET_SAMPLERATE


class SlotStore:
    def __init__(self) -> None:
        self._cache: dict[int, np.ndarray | None] = {}

    # -- paths ----------------------------------------------------------------

    @staticmethod
    def slot_path(index: int):
        _check_index(index)
        return slots_dir() / f"slot{index + 1}.wav"

    def has_audio(self, index: int) -> bool:
        return self.slot_path(index).is_file()

    # -- read ---------------------------------------------------------------

    def load(self, index: int) -> np.ndarray | None:
        """Decoded mono float32 samples at 48 kHz, or None if the slot is
        empty. Cached after the first read."""
        _check_index(index)
        if index in self._cache:
            return self._cache[index]

        path = self.slot_path(index)
        if not path.is_file():
            self._cache[index] = None
            return None

        data, samplerate = sf.read(str(path), dtype="float32", always_2d=False)
        samples = _to_mono_48k(data, samplerate)
        self._cache[index] = samples
        return samples

    def duration_s(self, index: int) -> float:
        samples = self.load(index)
        if samples is None:
            return 0.0
        return len(samples) / TARGET_SAMPLERATE

    # -- write ------------------------------------------------------------

    def save_samples(self, index: int, samples: np.ndarray, samplerate: int = TARGET_SAMPLERATE) -> None:
        """Normalize ``samples`` (mono ``(N,)`` or multi-channel ``(N, ch)``)
        to canonical mono/48 kHz form and write the slot's WAV atomically."""
        _check_index(index)
        mono = _to_mono_48k(np.asarray(samples, dtype=np.float32), samplerate)
        mono = mono[:_MAX_SLOT_FRAMES]

        path = self.slot_path(index)
        tmp_path = path.with_name(path.name + ".tmp")
        # Explicit format: the ".tmp" extension defeats libsndfile's
        # filename-based format detection.
        sf.write(str(tmp_path), mono, TARGET_SAMPLERATE, subtype="PCM_16", format="WAV")
        tmp_path.replace(path)
        self._cache[index] = mono

    def import_file(self, index: int, source_path) -> None:
        """Decode an external audio file into the slot. Any libsndfile
        failure (unsupported format, unreadable file) propagates to the
        caller -- the UI turns it into a status-bar message."""
        _check_index(index)
        data, samplerate = sf.read(str(source_path), dtype="float32", always_2d=False)
        self.save_samples(index, data, samplerate)

    def clear(self, index: int) -> None:
        _check_index(index)
        self.slot_path(index).unlink(missing_ok=True)
        self._cache[index] = None


def _check_index(index: int) -> None:
    if not 0 <= index < SLOT_COUNT:
        raise IndexError(f"slot index {index} out of range 0..{SLOT_COUNT - 1}")


def _to_mono_48k(data: np.ndarray, samplerate: int) -> np.ndarray:
    """Downmix to mono and resample to 48 kHz. Returns contiguous float32."""
    samples = np.asarray(data, dtype=np.float32)
    if samples.ndim == 2:
        samples = samples.mean(axis=1)
    samples = np.ascontiguousarray(samples, dtype=np.float32)

    if samplerate != TARGET_SAMPLERATE and samples.size:
        resampled = resample_poly(samples, TARGET_SAMPLERATE, int(samplerate))
        samples = np.ascontiguousarray(resampled, dtype=np.float32)

    return samples
