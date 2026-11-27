"""F1..F8 / Esc hotkeys, driven headless through the real MainWindow."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from cqplayer.config import AppConfig
from cqplayer.ui.main_window import MainWindow


@pytest.fixture
def window(tmp_path, monkeypatch):
    monkeypatch.setenv("CQPLAYER_DATA_DIR", str(tmp_path))
    QApplication.instance() or QApplication([])
    w = MainWindow(AppConfig())
    w.show()
    w.activateWindow()
    QTest.qWaitForWindowActive(w)
    yield w
    w.close()


def test_button_text_shows_key(window):
    assert "(F1)" in window.slots[0].play_button.text()
    assert "(F8)" in window.slots[7].play_button.text()


def test_f_key_triggers_play_request(window):
    got = []
    window.slots[2].play_requested.connect(got.append)
    window.slots[2].set_audio_present(True, 1.0)
    QTest.keyClick(window, Qt.Key.Key_F3)
    assert got == [2]


def test_f_key_ignored_for_empty_slot(window):
    got = []
    window.slots[0].play_requested.connect(got.append)
    QTest.keyClick(window, Qt.Key.Key_F1)
    assert got == []


def test_escape_without_playback_is_noop(window):
    QTest.keyClick(window, Qt.Key.Key_Escape)
