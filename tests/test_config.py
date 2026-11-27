"""AppConfig: defaults, JSON round-trip, corrupt-file fallback, normalization."""

from __future__ import annotations

import json

from cqplayer.config import SLOT_COUNT, AppConfig
from cqplayer.hamlib.ctypes_bindings import RIG_MODEL_NETRIGCTL
from cqplayer.paths import config_path


def test_defaults_when_no_file():
    config = AppConfig.load()
    assert config.ptt_mode == "vox"
    assert len(config.slot_names) == SLOT_COUNT
    assert config.slot_names[0] == "1"
    assert config.output_volume == 0.8
    assert config.compressor_enabled is False


def test_round_trip():
    config = AppConfig()
    config.ptt_mode = "cat"
    config.slot_names[3] = "CQ DX"
    config.output_volume = 0.5
    config.compressor_enabled = True
    config.hamlib_rig_model_id = 1
    config.save()

    reloaded = AppConfig.load()
    assert reloaded.ptt_mode == "cat"
    assert reloaded.slot_names[3] == "CQ DX"
    assert reloaded.output_volume == 0.5
    assert reloaded.compressor_enabled is True
    assert reloaded.hamlib_rig_model_id == 1


def test_corrupt_file_falls_back_to_defaults():
    path = config_path()
    path.write_text("{ this is not json", encoding="utf-8")
    config = AppConfig.load()
    assert config.ptt_mode == "vox"


def test_unknown_keys_are_ignored():
    path = config_path()
    path.write_text(json.dumps({"config_version": 1, "bogus_key": 42, "ptt_mode": "cat"}), encoding="utf-8")
    config = AppConfig.load()
    assert config.ptt_mode == "cat"
    assert not hasattr(config, "bogus_key")


def test_normalize_pads_short_slot_name_list_and_clamps_volume():
    path = config_path()
    path.write_text(json.dumps({"config_version": 1, "slot_names": ["a", "b"], "output_volume": 3.0}), encoding="utf-8")
    config = AppConfig.load()
    assert len(config.slot_names) == SLOT_COUNT
    assert config.slot_names[:2] == ["a", "b"]
    assert config.output_volume == 1.0


def test_network_effective_target():
    config = AppConfig()
    config.hamlib_connection_type = "network"
    config.hamlib_network_host = "192.168.1.5"
    config.hamlib_network_port = 4533
    model_id, path, baud = config.hamlib_effective_target()
    assert model_id == RIG_MODEL_NETRIGCTL
    assert path == "192.168.1.5:4533"
    assert baud is None
