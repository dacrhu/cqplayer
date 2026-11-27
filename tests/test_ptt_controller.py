"""PttController: VOX mode needs no Hamlib; CAT mode drives a rig object."""

from __future__ import annotations

import pytest

from cqplayer.ptt import controller as controller_mod
from cqplayer.ptt.controller import PttController


class _FakeRig:
    instances: list["_FakeRig"] = []

    def __init__(self, model_id, port_path, baud_rate=None):
        self.model_id = model_id
        self.opened = False
        self.closed = False
        self.ptt_calls: list[bool] = []
        _FakeRig.instances.append(self)

    def open(self):
        self.opened = True

    def close(self):
        self.closed = True

    def set_ptt(self, on: bool):
        self.ptt_calls.append(on)


@pytest.fixture(autouse=True)
def _fake_rig(monkeypatch):
    _FakeRig.instances = []
    monkeypatch.setattr(controller_mod, "HamlibRig", _FakeRig)
    yield


def _collect(signal) -> list:
    received = []
    signal.connect(lambda *args: received.append(args))
    return received


def test_vox_mode_emits_engaged_and_released_without_rig(qapp):
    ctrl = PttController()
    ctrl.set_target("vox", None, "", None)
    engaged = _collect(ctrl.ptt_engaged)
    released = _collect(ctrl.ptt_released)

    ctrl.key_on()
    ctrl.key_off()

    assert len(engaged) == 1
    assert len(released) == 1
    assert _FakeRig.instances == []  # never touched Hamlib


def test_cat_mode_opens_rig_and_toggles_ptt(qapp):
    ctrl = PttController()
    ctrl.set_target("cat", 1, "/dev/ttyUSB0", 9600)
    engaged = _collect(ctrl.ptt_engaged)
    released = _collect(ctrl.ptt_released)

    ctrl.key_on()
    ctrl.key_off()

    assert len(_FakeRig.instances) == 1
    rig = _FakeRig.instances[0]
    assert rig.opened is True
    assert rig.ptt_calls == [True, False]
    assert len(engaged) == 1 and len(released) == 1


def test_cat_mode_reuses_one_rig_handle_across_overs(qapp):
    ctrl = PttController()
    ctrl.set_target("cat", 1, "/dev/ttyUSB0", 9600)
    ctrl.key_on()
    ctrl.key_off()
    ctrl.key_on()
    ctrl.key_off()
    assert len(_FakeRig.instances) == 1
    assert _FakeRig.instances[0].ptt_calls == [True, False, True, False]


def test_set_target_closes_previous_handle(qapp):
    ctrl = PttController()
    ctrl.set_target("cat", 1, "/dev/ttyUSB0", 9600)
    ctrl.key_on()
    ctrl.set_target("vox", None, "", None)
    assert _FakeRig.instances[0].closed is True


def test_cat_mode_missing_model_emits_error(qapp):
    ctrl = PttController()
    ctrl.set_target("cat", None, "", None)
    errors = _collect(ctrl.error)
    ctrl.key_on()
    assert errors  # complained instead of crashing
    assert _FakeRig.instances == []
