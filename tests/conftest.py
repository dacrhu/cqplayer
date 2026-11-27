"""Shared fixtures: an isolated data directory so nothing here touches a
real user's config/recordings, and a QApplication for the widget/QObject
tests."""

from __future__ import annotations

import os

import pytest


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("CQPLAYER_DATA_DIR", str(tmp_path / "cqplayer-data"))
    yield tmp_path


@pytest.fixture(scope="session")
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app
