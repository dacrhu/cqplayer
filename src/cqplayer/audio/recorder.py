"""Input side: one continuous PortAudio InputStream that always feeds the
input level meter, and, while a slot is armed for recording, accumulates the
incoming samples so they can be written to that slot when recording stops.

Like the output engine the stream stays open for the whole session (the
meter needs it), and the realtime callback only does a fixed slice/copy plus
a peak calc -- no Python object churn on the audio thread beyond appending
one array to a list while recording.

The stream is mono (``channels=1``): radio RX audio / a mic is mono, and a
mono open is universally supported. Playback is still two-channel -- the
output engine fans its mono bus out to both speakers.

PipeWire source routing is copied from the reference project's AudioCapture
(open on the ALSA default, then move that stream onto the chosen source --
e.g. the monitor of the radio's RX audio -- via ``pactl``).
"""

from __future__ import annotations

import threading

import numpy as np
import sounddevice as sd

from cqplayer.audio.pipewire_route import (
    PipeWireSource,
    route_active_stream_to_source,
    snapshot_source_output_ids,
)
from cqplayer.audio.slots import MAX_SLOT_SECONDS

SAMPLE_RATE = 48_000
BLOCKSIZE = 1024


class Recorder:
    def __init__(
        self,
        device: str | int | None = None,
        *,
        samplerate: int = SAMPLE_RATE,
        blocksize: int = BLOCKSIZE,
        route_to_pipewire_source: PipeWireSource | None = None,
    ) -> None:
        self.device = device
        self.samplerate = samplerate
        self._blocksize = blocksize
        self._route_to_pipewire_source = route_to_pipewire_source

        self._lock = threading.Lock()
        self._recording = False
        self._chunks: list[np.ndarray] = []
        self._recorded_frames = 0
        self._max_frames = MAX_SLOT_SECONDS * samplerate
        self._limit_hit = False

        self._input_peak = 0.0

        self._stream: sd.InputStream | None = None

    # -- realtime callback ------------------------------------------------

    def _callback(self, indata: np.ndarray, frames: int, time_info, status) -> None:
        mono = indata[:, 0] if indata.ndim > 1 else indata
        self._input_peak = float(np.max(np.abs(mono))) if frames else 0.0

        with self._lock:
            if not self._recording:
                return
            if self._recorded_frames >= self._max_frames:
                self._recording = False
                self._limit_hit = True
                return
            self._chunks.append(mono.astype(np.float32, copy=True))
            self._recorded_frames += frames

    # -- lifecycle ------------------------------------------------------------

    def start(self) -> None:
        route = self._route_to_pipewire_source
        before_ids = snapshot_source_output_ids() if route is not None else None
        self._stream = sd.InputStream(
            device=None if route is not None else self.device,
            samplerate=self.samplerate,
            blocksize=self._blocksize,
            channels=1,
            dtype="float32",
            callback=self._callback,
        )
        self._stream.start()
        if route is not None and before_ids is not None:
            route_active_stream_to_source(route, before_ids)

    def stop_stream(self) -> None:
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None

    # -- GUI-thread API -------------------------------------------------------

    def start_recording(self) -> None:
        with self._lock:
            self._chunks = []
            self._recorded_frames = 0
            self._limit_hit = False
            self._recording = True

    def stop_recording(self) -> np.ndarray:
        """Stop and return everything captured since ``start_recording`` as
        one contiguous mono float32 array (empty if nothing came in).
        ``SlotStore.save_samples`` expands it to stereo on write."""
        with self._lock:
            self._recording = False
            chunks = self._chunks
            self._chunks = []
        if not chunks:
            return np.zeros(0, dtype=np.float32)
        return np.concatenate(chunks)

    @property
    def is_recording(self) -> bool:
        with self._lock:
            return self._recording

    def take_limit_hit(self) -> bool:
        """True once if recording auto-stopped at MAX_SLOT_SECONDS."""
        with self._lock:
            if self._limit_hit:
                self._limit_hit = False
                return True
            return False

    def recorded_seconds(self) -> float:
        with self._lock:
            return self._recorded_frames / self.samplerate

    def input_peak(self) -> float:
        """Peak absolute sample value of the most recent input block, 0.0-1.0."""
        return self._input_peak
