"""Audio device enumeration, including PipeWire virtual/monitor sources.

Background (see the project plan plan): the system PortAudio build has no
PulseAudio host API (this has never shipped in a released PortAudio
version), so `sd.query_hostapis()` cannot be used to reach PipeWire/Pulse
virtual sources directly.

Two tiers, merged into one flat list per direction:
  - Tier A: whatever `sd.query_devices()` reports via the ALSA host API
    (hardware devices, plus the system's "pipewire"/"default" entries,
    which already tunnel through PipeWire's own default routing).
  - Tier B: PipeWire sinks/sources fetched live from `pactl` (see
    `audio/pipewire_route.py`), for picking a *specific* named PipeWire
    node -- e.g. a monitor of another application's output, so it can be
    used as an RX input, per the project plan.

Selecting a Tier A device opens it directly, exactly as before. Selecting a
Tier B device can't go through PortAudio at all (it only exposes PipeWire's
own named nodes via its JACK host API, which is not what we want here);
instead the caller opens the stream on the ALSA "default" device and uses
`pipewire_route.route_active_stream_to_sink`/`..._to_source` to move it
onto the chosen node after the fact. `resolve_input_device`/
`resolve_output_device` below do that Tier A/Tier B lookup so callers don't
have to know which tier a saved device name came from.

Nothing here ever writes a config file -- no `~/.config/alsa/asoundrc`,
no `~/.config/alsa/conf.d/*`. `pactl`/PipeWire are queried live on every
call.
"""

from __future__ import annotations

from dataclasses import dataclass

import sounddevice as sd

from cqplayer.audio.pipewire_route import (
    PipeWireSink,
    PipeWireSource,
    find_pipewire_sink_by_name,
    find_pipewire_source_by_name,
    list_pipewire_sinks,
    list_pipewire_sources,
)


@dataclass(frozen=True)
class AudioDevice:
    """A PortAudio-visible (Tier A) device.

    `index` is the PortAudio device index and is what callers pass as
    `sounddevice`'s `device=` arg -- not `name`. A bare name string would
    make PortAudio do its own cross-host-API lookup and could still land on
    the JACK copy of a node; the index is unambiguous.
    """

    index: int
    name: str
    label: str
    max_input_channels: int
    max_output_channels: int


def _alsa_hostapi_index() -> int | None:
    """Index of PortAudio's ALSA host API, or None if this build has none.

    On Linux `sd.query_devices()` also lists a JACK host API (pipewire-jack
    exposes it): the *same* PipeWire node then shows up twice, once per host
    API. Opening the JACK copy is a problem -- PortAudio's JACK backend can
    block indefinitely when a second JACK stream is opened while a first one
    is already running (which is exactly what CQ Player does: a permanent
    output stream plus a permanent input stream). The ALSA copy of the same
    node has no such issue, so Tier A is restricted to the ALSA host API.
    """
    try:
        for index, api in enumerate(sd.query_hostapis()):
            if "alsa" in api["name"].lower():
                return index
    except Exception:  # noqa: BLE001 -- never let probing crash startup
        pass
    return None


def _portaudio_devices() -> list[dict]:
    """`sd.query_devices()` restricted to the ALSA host API when there is one
    (see `_alsa_hostapi_index`); the full list otherwise (macOS/Windows, or
    an ALSA-less build). Each entry gets a `"pa_index"` key -- its position
    in the *unfiltered* list, i.e. its PortAudio device index."""
    try:
        devices = list(sd.query_devices())
    except Exception:  # noqa: BLE001
        return []
    for i, d in enumerate(devices):
        d["pa_index"] = i
    alsa = _alsa_hostapi_index()
    if alsa is None:
        return devices
    return [d for d in devices if d.get("hostapi") == alsa]


def rescan_devices() -> None:
    """Ask PortAudio to reinitialize, so hardware devices that appeared or
    disappeared since startup (USB hotplug, etc.) show up in
    `sd.query_devices()`. PipeWire sinks/sources are queried live via
    `pactl` on every `list_*`/`find_*` call already, so there's nothing to
    refresh for those."""
    sd._terminate()
    sd._initialize()


def _make_device(d: dict) -> AudioDevice:
    return AudioDevice(
        index=d["pa_index"],
        name=d["name"],
        label=d["name"],
        max_input_channels=d["max_input_channels"],
        max_output_channels=d["max_output_channels"],
    )


def list_input_devices() -> list[AudioDevice]:
    """Tier A input devices, plus every PipeWire source (including sink
    monitors) as a selectable pseudo-device."""
    devices = [_make_device(d) for d in _portaudio_devices() if d["max_input_channels"] > 0]
    devices.extend(
        AudioDevice(
            index=-1,
            name=source.description,
            label=source.description,
            max_input_channels=1,
            max_output_channels=0,
        )
        for source in list_pipewire_sources()
    )
    return devices


def list_output_devices() -> list[AudioDevice]:
    """Tier A output devices, plus every PipeWire sink as a selectable
    pseudo-device."""
    devices = [_make_device(d) for d in _portaudio_devices() if d["max_output_channels"] > 0]
    devices.extend(
        AudioDevice(
            index=-1,
            name=sink.description,
            label=sink.description,
            max_input_channels=0,
            max_output_channels=1,
        )
        for sink in list_pipewire_sinks()
    )
    return devices


def find_input_device_by_name(name: str | None) -> AudioDevice | None:
    """Tier A only -- look up a real PortAudio input device by name."""
    if not name:
        return None
    for d in _portaudio_devices():
        if d["max_input_channels"] > 0 and d["name"] == name:
            return _make_device(d)
    return None


def find_output_device_by_name(name: str | None) -> AudioDevice | None:
    """Tier A only -- look up a real PortAudio output device by name."""
    if not name:
        return None
    for d in _portaudio_devices():
        if d["max_output_channels"] > 0 and d["name"] == name:
            return _make_device(d)
    return None


def resolve_input_device(name: str | None) -> tuple[int | None, PipeWireSource | None]:
    """Resolve a saved/selected input device name to either a PortAudio
    device *index* (pass straight to `sd.InputStream(device=...)`) or a
    `PipeWireSource` to route onto after opening the stream on the default
    device -- never both.

    Tier A is tried first, so a PipeWire source that happens to share a
    name with a real PortAudio device resolves to the direct (cheaper,
    no-routing-needed) path. Returns `(None, None)` for an unset/unknown
    name -- callers should treat that as "use the system default".
    """
    if not name:
        return None, None
    device = find_input_device_by_name(name)
    if device is not None:
        return device.index, None
    source = find_pipewire_source_by_name(name)
    if source is not None:
        return None, source
    return None, None


def resolve_output_device(name: str | None) -> tuple[int | None, PipeWireSink | None]:
    """Output-side mirror of `resolve_input_device`."""
    if not name:
        return None, None
    device = find_output_device_by_name(name)
    if device is not None:
        return device.index, None
    sink = find_pipewire_sink_by_name(name)
    if sink is not None:
        return None, sink
    return None, None


__all__ = [
    "AudioDevice",
    "find_input_device_by_name",
    "find_output_device_by_name",
    "list_input_devices",
    "list_output_devices",
    "rescan_devices",
    "resolve_input_device",
    "resolve_output_device",
]
