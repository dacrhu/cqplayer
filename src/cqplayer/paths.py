"""Where CQ Player keeps its config file and recorded slot audio.

One writable directory holds everything: ``config.json`` plus a ``slots/``
subdirectory of recorded/imported WAVs. The location is the platform's
standard per-user application-data directory (``~/.local/share/cqplayer`` on
Linux, ``%LOCALAPPDATA%\\cqplayer`` on Windows, ``~/Library/Application
Support/cqplayer`` on macOS), resolved via Qt's ``QStandardPaths`` so there's
no per-OS branching here and no extra dependency beyond PySide6, which the
app already pulls in.

``CQPLAYER_DATA_DIR`` overrides it wholesale -- used by the test-suite so it
never touches a real user's data, and handy for running two independent
copies side by side.

``QStandardPaths`` derives the leaf name from the running
``QCoreApplication``'s ``applicationName`` -- ``app.main`` sets that to
"cqplayer" (and deliberately sets *no* organizationName; with one, Qt's
Linux path becomes ``<data>/<org>/<app>``). The fallback below (no
QApplication yet, e.g. a bare unit test that forgot the env override) keeps
the same leaf name so both paths agree. ``_migrate_legacy_doubled_dir``
moves data out of the old ``cqplayer/cqplayer`` layout on first run.
"""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QStandardPaths

_APP_DIR_NAME = "cqplayer"


def data_dir() -> Path:
    """The app-data directory, created if missing."""
    override = os.environ.get("CQPLAYER_DATA_DIR")
    if override:
        directory = Path(override)
    else:
        base = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppDataLocation
        )
        # AppDataLocation already ends in the application name when a
        # QCoreApplication with one set exists; if it doesn't (returns a
        # bare data root, or ""), append our own leaf so the path is still
        # app-specific.
        directory = Path(base) if base else Path.home() / ".local" / "share"
        if directory.name != _APP_DIR_NAME:
            directory = directory / _APP_DIR_NAME
        directory.mkdir(parents=True, exist_ok=True)
        _migrate_legacy_doubled_dir(directory)
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _migrate_legacy_doubled_dir(target: Path) -> None:
    """Early builds set both organizationName and applicationName to
    "cqplayer", so Qt's AppDataLocation was ``.../cqplayer/cqplayer``. If
    that old directory has a config and the new location doesn't yet, move
    its contents up one level -- once."""
    legacy = target / _APP_DIR_NAME
    if not (legacy / "config.json").is_file() or (target / "config.json").exists():
        return
    try:
        for item in legacy.iterdir():
            dest = target / item.name
            if not dest.exists():
                item.rename(dest)
        legacy.rmdir()
    except OSError:
        pass  # best effort -- a failed migration just means a fresh config


def config_path() -> Path:
    return data_dir() / "config.json"


def slots_dir() -> Path:
    """Directory holding the per-slot recorded/imported WAV files."""
    directory = data_dir() / "slots"
    directory.mkdir(parents=True, exist_ok=True)
    return directory
