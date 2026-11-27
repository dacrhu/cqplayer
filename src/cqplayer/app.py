"""CQ Player application entry point."""

from __future__ import annotations

import argparse
import sys

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from cqplayer.hamlib.ctypes_bindings import HamlibUnavailableError, get_library


def _report_hamlib_status() -> None:
    """Print whether the Hamlib shared library loaded -- greped by the
    packaged-build smoke test in CI (see .github/workflows/) to confirm a
    bundled Hamlib actually links on the target platform."""
    try:
        get_library()
    except HamlibUnavailableError as exc:
        print(f"Hamlib: unavailable ({exc})")
    else:
        print("Hamlib: loaded")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cqplayer")
    parser.add_argument(
        "--smoke-test",
        action="store_true",
        help=(
            "Build the main window, report whether Hamlib loaded, then exit "
            "immediately instead of showing the window or entering the event "
            "loop. Used by CI to verify a packaged build starts up on the "
            "target platform; not for interactive use."
        ),
    )
    args, qt_args = parser.parse_known_args(argv if argv is not None else sys.argv[1:])

    app = QApplication([sys.argv[0], *qt_args])
    # Only the application name -- no organizationName. On Linux Qt's
    # AppDataLocation is "<data>/<org>/<app>" when an org is set, which with
    # org == app gave a redundant ".../cqplayer/cqplayer/". See
    # cqplayer.paths, which migrates that old layout on first run.
    app.setApplicationName("cqplayer")
    app.setApplicationDisplayName("CQ Player")

    # Imported after QApplication exists: cqplayer.paths resolves the data
    # directory via QStandardPaths, which wants the application name set.
    from cqplayer.config import AppConfig
    from cqplayer.ui.main_window import MainWindow
    from cqplayer.ui.style import STYLESHEET

    app.setStyleSheet(STYLESHEET)

    config = AppConfig.load()
    window = MainWindow(config)

    if args.smoke_test:
        _report_hamlib_status()

        def _shut_down() -> None:
            # closeEvent stops the audio streams and the PTT thread cleanly
            # -- calling app.quit() directly would leave them running into
            # interpreter teardown.
            window.close()
            app.quit()

        QTimer.singleShot(0, _shut_down)
        return app.exec()

    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
