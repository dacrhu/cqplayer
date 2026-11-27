"""Application configuration: a plain, human-readable JSON file.

Same approach as the reference project (cwrobot): a dataclass with an
explicit schema version, serialized to a hand-editable JSON file (useful
when debugging Hamlib port/baud issues), migrated forward by ``_migrate``
as the schema grows.

The file lives next to the recorded slot audio -- see ``cqplayer.paths``.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Literal

from cqplayer.hamlib.ctypes_bindings import RIG_MODEL_NETRIGCTL
from cqplayer.paths import config_path

CONFIG_VERSION = 1

PttMode = Literal["vox", "cat"]
HamlibConnectionType = Literal["serial", "network"]

SLOT_COUNT = 8


def _default_slot_names() -> list[str]:
    return [str(i + 1) for i in range(SLOT_COUNT)]


@dataclass
class AppConfig:
    config_version: int = CONFIG_VERSION

    # -- Audio devices (see cqplayer.audio.devices for how a saved name
    # resolves to a real PortAudio device or a PipeWire node). None means
    # "use the system default".
    input_device: str | None = None
    output_device: str | None = None

    # Master output level, linear 0.0-1.0 (the UI slider shows a dB readout
    # on top of this). Applied in cqplayer.audio.engine's callback.
    output_volume: float = 0.8

    # Editable per-slot labels shown above each big Play button.
    slot_names: list[str] = field(default_factory=_default_slot_names)

    # -- PTT: how the radio is switched to transmit while a slot plays.
    #   "vox"  -- do nothing; the operator's radio keys itself off the audio.
    #   "cat"  -- key PTT over Hamlib (serial or a rigctld TCP connection)
    #             before playback and release it after.
    ptt_mode: PttMode = "vox"

    # Hamlib CAT target -- identical shape to the reference project. Either
    # a local serial port (rig_model_id + port_path + baud_rate) or a TCP
    # connection to a running rigctld daemon (network_host:network_port,
    # Hamlib's own NETRIGCTL backend). The operator starts rigctld
    # themselves; CQ Player never spawns one.
    hamlib_connection_type: HamlibConnectionType = "serial"
    hamlib_rig_model_id: int | None = None
    hamlib_port_path: str = ""
    hamlib_baud_rate: int = 9600
    hamlib_network_host: str = "localhost"
    hamlib_network_port: int = 4532  # rigctld's default port

    # PTT engage/release timing padding around playback (milliseconds).
    # lead-in: wait after keying PTT before audio starts, so the first
    # syllable isn't clipped while the rig's T/R relay settles. tail: wait
    # after audio ends before releasing PTT.
    ptt_lead_in_ms: int = 200
    ptt_tail_ms: int = 150

    # -- Master compressor (cqplayer.audio.compressor), applied to the mixed
    # output before the volume fader. Off by default.
    compressor_enabled: bool = False
    compressor_threshold_db: float = -18.0
    compressor_ratio: float = 3.0
    compressor_attack_ms: float = 10.0
    compressor_release_ms: float = 120.0
    compressor_makeup_db: float = 0.0

    @classmethod
    def load(cls) -> "AppConfig":
        path = config_path()
        if not path.exists():
            return cls()
        try:
            with path.open("r", encoding="utf-8") as f:
                data = json.load(f)
        except (json.JSONDecodeError, OSError):
            # Corrupt or unreadable config: fall back to defaults rather
            # than crash on startup.
            return cls()
        data = _migrate(data)
        known_fields = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in known_fields}
        config = cls(**filtered)
        config._normalize()
        return config

    def _normalize(self) -> None:
        """Defensive fixups for a hand-edited or older config file."""
        names = list(self.slot_names or [])
        if len(names) < SLOT_COUNT:
            names += _default_slot_names()[len(names):]
        self.slot_names = [str(n) for n in names[:SLOT_COUNT]]
        self.output_volume = min(1.0, max(0.0, float(self.output_volume)))

    def hamlib_effective_target(self) -> tuple[int | None, str, int | None]:
        """The (model_id, port_path, baud_rate) triple to hand to
        ``HamlibRig``, resolving the serial-vs-network choice into what it
        understands. Network mode is Hamlib's NETRIGCTL backend with a
        "host:port" pathname and no serial speed; serial mode is the
        configured fields verbatim (model_id may be None -- "no rig picked
        yet")."""
        if self.hamlib_connection_type == "network":
            return (
                RIG_MODEL_NETRIGCTL,
                f"{self.hamlib_network_host}:{self.hamlib_network_port}",
                None,
            )
        return (self.hamlib_rig_model_id, self.hamlib_port_path, self.hamlib_baud_rate)

    def save(self) -> None:
        path = config_path()
        tmp_path = path.with_suffix(".json.tmp")
        with tmp_path.open("w", encoding="utf-8") as f:
            json.dump(asdict(self), f, indent=2, ensure_ascii=False)
            f.write("\n")
        tmp_path.replace(path)


def _migrate(data: dict) -> dict:
    """Placeholder for forward config migrations, keyed off config_version."""
    version = data.get("config_version", 1)
    if version < CONFIG_VERSION:
        data["config_version"] = CONFIG_VERSION
    return data
