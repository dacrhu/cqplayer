"""Unit tests for cqplayer.audio.devices.

PipeWire-backed listing/resolution is exercised via mocked
cqplayer.audio.pipewire_route calls, so this suite runs headless without a
live PipeWire session and without touching sounddevice/PortAudio.
"""

from __future__ import annotations

from unittest.mock import patch

from cqplayer.audio.devices import (
    AudioDevice,
    find_input_device_by_name,
    find_output_device_by_name,
    list_input_devices,
    list_output_devices,
    resolve_input_device,
    resolve_output_device,
)
from cqplayer.audio.pipewire_route import PipeWireSink, PipeWireSource

# hostapi 0 = ALSA (kept), hostapi 1 = JACK (filtered out -- pipewire-jack
# exposes the same nodes a second time and opening those hangs).
_HOSTAPIS = [{"name": "ALSA"}, {"name": "JACK Audio Connection Kit"}]

_PORTAUDIO_DEVICES = [
    {"name": "HDA Intel PCH", "max_input_channels": 2, "max_output_channels": 0, "hostapi": 0},
    {"name": "HDA Intel PCH", "max_input_channels": 0, "max_output_channels": 2, "hostapi": 0},
    {"name": "default", "max_input_channels": 2, "max_output_channels": 2, "hostapi": 0},
    # JACK duplicate of a node -- must never be selected.
    {"name": "Radio", "max_input_channels": 0, "max_output_channels": 2, "hostapi": 1},
]

_SOURCES = [PipeWireSource(id=1, name="radio.monitor", description="Radio monitor")]
_SINKS = [PipeWireSink(id=2, name="radio_null", description="Radio")]


def _patch_portaudio():
    """Patch both sounddevice probes devices.py uses."""
    return (
        patch("cqplayer.audio.devices.sd.query_devices", return_value=list(_PORTAUDIO_DEVICES)),
        patch("cqplayer.audio.devices.sd.query_hostapis", return_value=_HOSTAPIS),
    )


class _Ctx:
    """Enter/exit a bundle of patch context managers together."""

    def __init__(self, *cms):
        self._cms = cms

    def __enter__(self):
        for cm in self._cms:
            cm.__enter__()
        return self

    def __exit__(self, *exc):
        for cm in reversed(self._cms):
            cm.__exit__(*exc)


def _portaudio(*extra):
    return _Ctx(*_patch_portaudio(), *extra)


class TestListInputDevices:
    def test_merges_portaudio_and_pipewire_sources(self) -> None:
        with _portaudio(
            patch("cqplayer.audio.devices.list_pipewire_sources", return_value=_SOURCES),
        ):
            devices = list_input_devices()
        names = [d.name for d in devices]
        assert "HDA Intel PCH" in names
        assert "Radio monitor" in names

    def test_jack_hostapi_devices_are_excluded(self) -> None:
        with _portaudio(
            patch("cqplayer.audio.devices.list_pipewire_sinks", return_value=[]),
        ):
            devices = list_output_devices()
        # "Radio" only exists on the JACK host api in the fixture.
        assert all(d.name != "Radio" for d in devices)

    def test_no_pipewire_sources_still_lists_portaudio_devices(self) -> None:
        with _portaudio(
            patch("cqplayer.audio.devices.list_pipewire_sources", return_value=[]),
        ):
            devices = list_input_devices()
        assert [d.name for d in devices] == ["HDA Intel PCH", "default"]


class TestListOutputDevices:
    def test_merges_portaudio_and_pipewire_sinks(self) -> None:
        with _portaudio(
            patch("cqplayer.audio.devices.list_pipewire_sinks", return_value=_SINKS),
        ):
            devices = list_output_devices()
        # JACK "Radio" excluded; PipeWire (Tier B) "Radio" still appended.
        assert [d.name for d in devices] == ["HDA Intel PCH", "default", "Radio"]
        assert devices[-1].index == -1  # the Tier B one


class TestFindDeviceByName:
    def test_find_input_device_by_name_matches_alsa_portaudio_only(self) -> None:
        with _portaudio():
            found = find_input_device_by_name("HDA Intel PCH")
            assert found is not None and found.max_input_channels == 2
            assert found.index == 0
            assert find_input_device_by_name("Radio monitor") is None

    def test_find_output_device_by_name_ignores_jack_duplicate(self) -> None:
        with _portaudio():
            assert find_output_device_by_name("default") is not None
            # "Radio" is JACK-only in the fixture -> not a Tier A device.
            assert find_output_device_by_name("Radio") is None

    def test_none_and_empty_name_return_none_without_querying(self) -> None:
        with patch(
            "cqplayer.audio.devices.sd.query_devices",
            side_effect=AssertionError("must not query PortAudio for an unset name"),
        ):
            assert find_input_device_by_name(None) is None
            assert find_input_device_by_name("") is None
            assert find_output_device_by_name(None) is None
            assert find_output_device_by_name("") is None


class TestResolveInputDevice:
    def test_portaudio_match_returns_index_and_needs_no_routing(self) -> None:
        with _portaudio(
            patch(
                "cqplayer.audio.devices.find_pipewire_source_by_name",
                side_effect=AssertionError("must not fall through to PipeWire on a Tier A hit"),
            ),
        ):
            device, source = resolve_input_device("HDA Intel PCH")
        assert device == 0  # PortAudio index, not the name
        assert source is None

    def test_falls_back_to_pipewire_source(self) -> None:
        with _portaudio(
            patch(
                "cqplayer.audio.devices.find_pipewire_source_by_name",
                return_value=_SOURCES[0],
            ),
        ):
            device, source = resolve_input_device("Radio monitor")
        assert device is None
        assert source == _SOURCES[0]

    def test_unknown_name_resolves_to_default(self) -> None:
        with _portaudio(
            patch("cqplayer.audio.devices.find_pipewire_source_by_name", return_value=None),
        ):
            assert resolve_input_device("Nonexistent") == (None, None)

    def test_none_name_resolves_to_default_without_querying_pipewire(self) -> None:
        with _portaudio(
            patch(
                "cqplayer.audio.devices.find_pipewire_source_by_name",
                side_effect=AssertionError("must not query PipeWire for an unset name"),
            ),
        ):
            assert resolve_input_device(None) == (None, None)


class TestResolveOutputDevice:
    def test_portaudio_match_returns_index(self) -> None:
        with _portaudio(
            patch(
                "cqplayer.audio.devices.find_pipewire_sink_by_name",
                side_effect=AssertionError("must not fall through to PipeWire on a Tier A hit"),
            ),
        ):
            device, sink = resolve_output_device("default")
        assert device == 2
        assert sink is None

    def test_jack_only_name_falls_back_to_pipewire_sink(self) -> None:
        with _portaudio(
            patch("cqplayer.audio.devices.find_pipewire_sink_by_name", return_value=_SINKS[0]),
        ):
            device, sink = resolve_output_device("Radio")
        assert device is None
        assert sink == _SINKS[0]


def test_audio_device_has_index_field() -> None:
    d = AudioDevice(index=3, name="x", label="x", max_input_channels=1, max_output_channels=0)
    assert d.index == 3
