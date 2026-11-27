"""PttController: keys the radio's PTT around playback.

Runs as a QObject on its own QThread (the same pattern the reference
project uses for its frequency monitor): every Hamlib call
(``open``/``set_ptt``/``close``) is an ordinary blocking call whose retry
and timeout budget can take seconds when the rig doesn't answer, and none of
that may block the GUI thread. MainWindow talks to this object only through
queued signal/slot connections -- never by calling its methods directly.

Two modes:

  * ``vox``  -- there is nothing to key. ``key_on``/``key_off`` immediately
    emit ``ptt_engaged``/``ptt_released`` so MainWindow's playback sequence
    is identical to CAT mode, just with no radio round-trip.

  * ``cat``  -- open a ``HamlibRig`` (lazily, on the first ``key_on`` or an
    explicit ``connect``) and hold it open across overs, toggling
    ``set_ptt``. Unlike the reference project's per-send connections, PTT
    keying happens often enough that reopening every time would add
    noticeable latency and serial churn.

The rig handle is closed on ``set_target`` (mode/target change), on any
error, and on ``shutdown``.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QObject, Signal

from cqplayer.hamlib.ctypes_bindings import HamlibUnavailableError
from cqplayer.hamlib.rig_client import HamlibError, HamlibRig

logger = logging.getLogger(__name__)


class PttController(QObject):
    #: PTT is now engaged (or, in VOX mode, "go ahead and play").
    ptt_engaged = Signal()
    #: PTT is now released.
    ptt_released = Signal()
    #: (connected, human-readable detail) -- for the status bar.
    connection_changed = Signal(bool, str)
    #: A CAT operation failed; the argument is an operator-facing message.
    error = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._mode: str = "vox"
        self._model_id: int | None = None
        self._port_path: str = ""
        self._baud_rate: int | None = None
        self._rig: HamlibRig | None = None
        self._keyed = False

    # -- queued slots (never call directly from the GUI thread) ------------

    def set_target(
        self, mode: str, model_id: int | None, port_path: str, baud_rate: int | None
    ) -> None:
        """Switch mode and/or CAT target. Drops any open rig handle; the
        next ``key_on`` (or ``connect``) reopens against the new target."""
        self._close_rig()
        self._mode = mode
        self._model_id = model_id
        self._port_path = port_path
        self._baud_rate = baud_rate
        if mode != "cat":
            self.connection_changed.emit(False, "VOX (no CAT)")

    def connect(self) -> None:
        """Explicitly open the CAT connection now (Settings "connect" /
        app start), so the status bar reflects reachability before the
        first over. No-op in VOX mode."""
        if self._mode != "cat":
            return
        self._ensure_rig()

    def key_on(self) -> None:
        if self._mode != "cat":
            self.ptt_engaged.emit()
            return
        rig = self._ensure_rig()
        if rig is None:
            return  # _ensure_rig already emitted an error
        try:
            rig.set_ptt(True)
        except (HamlibError, HamlibUnavailableError) as exc:
            self._close_rig()
            self.error.emit(f"PTT on failed: {exc}")
            return
        self._keyed = True
        self.ptt_engaged.emit()

    def key_off(self) -> None:
        if self._mode != "cat":
            self.ptt_released.emit()
            return
        if self._rig is not None and self._keyed:
            try:
                self._rig.set_ptt(False)
            except (HamlibError, HamlibUnavailableError) as exc:
                self._close_rig()
                self.error.emit(f"PTT off failed: {exc}")
        self._keyed = False
        self.ptt_released.emit()

    def shutdown(self) -> None:
        if self._rig is not None and self._keyed:
            try:
                self._rig.set_ptt(False)
            except Exception:  # noqa: BLE001 -- best effort on the way out
                pass
        self._close_rig()

    # -- internals ------------------------------------------------------------

    def _ensure_rig(self) -> HamlibRig | None:
        if self._rig is not None:
            return self._rig
        if self._model_id is None:
            self.error.emit("No radio model selected in Settings.")
            return None
        rig = HamlibRig(
            model_id=self._model_id, port_path=self._port_path, baud_rate=self._baud_rate
        )
        try:
            rig.open()
        except (HamlibError, HamlibUnavailableError) as exc:
            self.connection_changed.emit(False, f"CAT error: {exc}")
            self.error.emit(f"CAT connection failed: {exc}")
            return None
        self._rig = rig
        self.connection_changed.emit(True, "CAT connected")
        return rig

    def _close_rig(self) -> None:
        if self._rig is not None:
            try:
                self._rig.close()
            except Exception:  # noqa: BLE001
                pass
        self._rig = None
        self._keyed = False
