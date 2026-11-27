"""Playback engine: one continuous PortAudio OutputStream that streams the
currently-playing slot to the radio's sound card, through the master
compressor and the output volume fader, while tracking the outgoing peak
level for the meter.

Only one slot plays at a time (see the project plan): ``play`` replaces
whatever was playing. The stream stays open for the whole session -- it
writes silence when idle -- so the output meter keeps working between overs
and the first sample of a new clip isn't delayed by opening a device.

The processing bus is mono; the output stream is opened with 2 channels and
the callback writes the mono block to both, so a clip is never stuck on just
the left speaker.

The realtime callback runs on PortAudio's own thread and must never block or
allocate wildly or touch Qt. It publishes state (peak level, "playback
finished") via plain attributes; the GUI polls them on a timer (see
ui.main_window). The one piece of shared mutable state that isn't a single
atomic value -- the active-playback record -- is swapped under a short lock,
exactly the pattern the reference project uses.

PipeWire routing (opening on the ALSA default, then moving that specific
stream onto a chosen sink via ``pactl``) is copied from the reference
project's SidetonePlayback.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

import numpy as np
import sounddevice as sd

from cqplayer.audio.compressor import Compressor
from cqplayer.audio.pipewire_route import (
    PipeWireSink,
    route_active_stream_to_sink,
    snapshot_sink_input_ids,
)

SAMPLE_RATE = 48_000
BLOCKSIZE = 1024
CHANNELS = 2

# Per-block linear ramp applied to volume changes, so dragging the fader
# doesn't step the gain (zipper noise). One block (~21 ms at 48 kHz) is
# quick enough to feel instant.
_VOLUME_RAMP_BLOCKS = 4


@dataclass
class _ActivePlayback:
    samples: np.ndarray
    slot_index: int
    pos: int = 0


class AudioEngine:
    def __init__(
        self,
        device: str | int | None = None,
        *,
        samplerate: int = SAMPLE_RATE,
        blocksize: int = BLOCKSIZE,
        compressor: Compressor | None = None,
        route_to_pipewire_sink: PipeWireSink | None = None,
    ) -> None:
        self.device = device
        self.samplerate = samplerate
        self._blocksize = blocksize
        self._route_to_pipewire_sink = route_to_pipewire_sink

        self.compressor = compressor if compressor is not None else Compressor()

        self._lock = threading.Lock()
        self._active: _ActivePlayback | None = None
        self._finished_pending = False

        self._volume = 0.8
        self._volume_current = 0.8

        self._output_peak = 0.0

        self._stream: sd.OutputStream | None = None

    # -- realtime callback ------------------------------------------------

    def _callback(self, outdata: np.ndarray, frames: int, time_info, status) -> None:
        block = np.zeros(frames, dtype=np.float32)

        with self._lock:
            active = self._active
            if active is not None:
                remaining = len(active.samples) - active.pos
                take = min(frames, remaining)
                if take > 0:
                    block[:take] = active.samples[active.pos:active.pos + take]
                    active.pos += take
                if active.pos >= len(active.samples):
                    self._active = None
                    self._finished_pending = True

        block = self.compressor.process(block, self.samplerate)

        block = self._apply_volume(block, frames)

        np.clip(block, -1.0, 1.0, out=block)
        self._output_peak = float(np.max(np.abs(block))) if frames else 0.0

        # The processing bus is mono; fan it out to every output channel so
        # a clip isn't stuck on the left speaker.
        outdata[:] = block[:, np.newaxis]

    def _apply_volume(self, block: np.ndarray, frames: int) -> np.ndarray:
        target = self._volume
        start = self._volume_current
        if abs(target - start) < 1e-5:
            self._volume_current = target
            return block * target
        ramp_frames = min(frames, self._blocksize * _VOLUME_RAMP_BLOCKS)
        gain = np.empty(frames, dtype=np.float32)
        gain[:ramp_frames] = np.linspace(start, target, ramp_frames, endpoint=False)
        gain[ramp_frames:] = target
        # Advance the "current" value proportionally to how far this block
        # got through the ramp.
        self._volume_current = float(gain[-1])
        return block * gain

    # -- lifecycle ------------------------------------------------------------

    def start(self) -> None:
        route = self._route_to_pipewire_sink
        before_ids = snapshot_sink_input_ids() if route is not None else None
        self._stream = sd.OutputStream(
            device=None if route is not None else self.device,
            samplerate=self.samplerate,
            blocksize=self._blocksize,
            channels=CHANNELS,
            dtype="float32",
            callback=self._callback,
        )
        self._stream.start()
        if route is not None and before_ids is not None:
            route_active_stream_to_sink(route, before_ids)

    def stop_stream(self) -> None:
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None

    # -- GUI-thread API -------------------------------------------------------

    def play(self, samples: np.ndarray, slot_index: int) -> None:
        """Start (or restart) playback of ``samples`` (mono ``(N,)``; a
        stereo array is downmixed). Any currently-playing slot is replaced.
        The output is fanned out to both channels in the callback."""
        samples = np.asarray(samples, dtype=np.float32)
        if samples.ndim == 2:
            samples = samples.mean(axis=1)
        record = _ActivePlayback(
            samples=np.ascontiguousarray(samples, dtype=np.float32), slot_index=slot_index
        )
        with self._lock:
            self._active = record
            self._finished_pending = False

    def stop(self) -> None:
        """Stop playback immediately (no "finished" event -- this was a
        deliberate stop, not the clip running out)."""
        with self._lock:
            self._active = None
            self._finished_pending = False

    def take_finished(self) -> bool:
        """True exactly once after a clip plays all the way through. The GUI
        poll timer calls this to run the PTT-release tail sequence."""
        with self._lock:
            if self._finished_pending:
                self._finished_pending = False
                return True
            return False

    def playback_progress(self) -> tuple[int, int] | None:
        """(frames_played, frames_total) for the active slot, or None when
        idle. Used for the per-slot progress bar."""
        with self._lock:
            if self._active is None:
                return None
            return self._active.pos, len(self._active.samples)

    def active_slot(self) -> int | None:
        with self._lock:
            return self._active.slot_index if self._active is not None else None

    def is_playing(self) -> bool:
        with self._lock:
            return self._active is not None

    def set_volume(self, linear: float) -> None:
        self._volume = min(1.0, max(0.0, float(linear)))

    def output_peak(self) -> float:
        """Peak absolute sample value of the most recent output block
        (post-compressor, post-volume), 0.0-1.0."""
        return self._output_peak
