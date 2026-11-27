"""Main window: the 8 slot grid (4 columns x 2 rows -- a wide, landscape
layout) plus a bottom bar (output volume + level meter + PTT/mode status), a
menu bar, and a status bar.

This class is the orchestrator. It owns:
  * the always-open output ``AudioEngine`` and input ``Recorder`` streams,
  * a ``SlotStore`` for the on-disk recordings,
  * a ``PttController`` parked on its own ``QThread`` (talked to only via
    queued signals -- see that module's docstring),
  * a ~40 ms poll ``QTimer`` that drives the meter, the playing slot's
    progress bar, and the "clip finished -> release PTT" hand-off (the
    realtime audio callback can't emit Qt signals, so it flags and the
    timer notices).

Playback sequence (identical for VOX and CAT -- VOX just answers
``ptt_engaged`` instantly): Play -> ``ptt.key_on`` -> on ``ptt_engaged``,
wait ``lead_in_ms`` -> ``engine.play``. Stop / clip-end -> ``engine.stop``
-> wait ``tail_ms`` -> ``ptt.key_off``.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from cqplayer import __version__
from cqplayer.audio import devices as audio_devices
from cqplayer.audio.compressor import Compressor
from cqplayer.audio.engine import AudioEngine
from cqplayer.audio.recorder import Recorder
from cqplayer.audio.slots import SLOT_COUNT, TARGET_SAMPLERATE, SlotStore
from cqplayer.config import AppConfig
from cqplayer.ptt.controller import PttController
from cqplayer.ui.level_meter import LevelMeter
from cqplayer.ui.settings_dialog import SettingsDialog
from cqplayer.ui.slot_widget import SlotWidget
from cqplayer.ui.style import make_separator

logger = logging.getLogger(__name__)

_POLL_INTERVAL_MS = 40
_AUDIO_FILE_FILTER = "Audio files (*.wav *.flac *.ogg *.oga *.aiff *.aif);;All files (*)"


class MainWindow(QMainWindow):
    # Requests into the PttController, which lives on its own thread -- see
    # that module's docstring for why these must be queued signals.
    _ptt_set_target = Signal(str, object, str, object)
    _ptt_connect = Signal()
    _ptt_key_on = Signal()
    _ptt_key_off = Signal()
    _ptt_shutdown = Signal()

    def __init__(self, config: AppConfig) -> None:
        super().__init__()
        self.config = config
        self.setWindowTitle("CQ Player")
        self.resize(1120, 420)

        self.slot_store = SlotStore()
        self._pending_slot: int | None = None  # armed for play, waiting on ptt_engaged
        self._recording_slot: int | None = None
        self._audio_ready = False

        self._build_ui()
        self._build_menu()

        # -- audio engine + recorder ------------------------------------
        self._compressor = Compressor(
            enabled=config.compressor_enabled,
            threshold_db=config.compressor_threshold_db,
            ratio=config.compressor_ratio,
            attack_ms=config.compressor_attack_ms,
            release_ms=config.compressor_release_ms,
            makeup_db=config.compressor_makeup_db,
        )
        self._engine: AudioEngine | None = None
        self._recorder: Recorder | None = None
        self._start_audio(config.input_device, config.output_device)

        # -- PTT controller on its own thread -------------------------
        self._ptt = PttController()
        self._ptt_thread = QThread(self)
        self._ptt.moveToThread(self._ptt_thread)
        self._ptt.ptt_engaged.connect(self._on_ptt_engaged)
        self._ptt.ptt_released.connect(self._on_ptt_released)
        self._ptt.connection_changed.connect(self._on_ptt_connection_changed)
        self._ptt.error.connect(self._on_ptt_error)
        self._ptt_set_target.connect(self._ptt.set_target)
        self._ptt_connect.connect(self._ptt.connect)
        self._ptt_key_on.connect(self._ptt.key_on)
        self._ptt_key_off.connect(self._ptt.key_off)
        self._ptt_shutdown.connect(self._ptt.shutdown)
        self._ptt_thread.start()
        self._sync_ptt_target()

        # -- poll timer ------------------------------------------------
        self._poll = QTimer(self)
        self._poll.setInterval(_POLL_INTERVAL_MS)
        self._poll.timeout.connect(self._on_poll)
        self._poll.start()

        self._refresh_slot_audio_state()

    # -- construction -----------------------------------------------------

    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(10, 10, 10, 10)
        outer.setSpacing(10)

        # Landscape layout: 4 columns x 2 rows, so the window is wider than
        # it is tall rather than a tall single stack.
        columns = 4
        grid = QGridLayout()
        grid.setSpacing(8)
        self.slots: list[SlotWidget] = []
        for i in range(SLOT_COUNT):
            slot = SlotWidget(i, self.config.slot_names[i], central)
            slot.play_requested.connect(self._on_play_requested)
            slot.stop_requested.connect(self._on_stop_requested)
            slot.record_toggled.connect(self._on_record_toggled)
            slot.load_requested.connect(self._on_load_requested)
            slot.clear_requested.connect(self._on_clear_requested)
            slot.name_changed.connect(self._on_name_changed)
            self.slots.append(slot)
            grid.addWidget(slot, i // columns, i % columns)
            # F1..F8 act exactly like clicking the slot's Play/Stop button
            # (click() honours the disabled state, so an empty slot or an
            # active recording blocks it). F-keys, not digits, so they don't
            # collide with typing into the slot-name fields.
            shortcut = QShortcut(QKeySequence(f"F{i + 1}"), self)
            shortcut.activated.connect(slot.play_button.click)
        for c in range(columns):
            grid.setColumnStretch(c, 1)
        outer.addLayout(grid)

        # Esc = stop whatever is transmitting.
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self).activated.connect(self._on_escape)

        outer.addWidget(make_separator(central))

        bottom = QHBoxLayout()
        bottom.setSpacing(10)

        bottom.addWidget(QLabel("Volume", central))
        self.volume_slider = QSlider(Qt.Orientation.Horizontal, central)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(int(round(self.config.output_volume * 100)))
        self.volume_slider.setFixedWidth(160)
        self.volume_slider.valueChanged.connect(self._on_volume_changed)
        bottom.addWidget(self.volume_slider)

        self.volume_label = QLabel("", central)
        self.volume_label.setFixedWidth(52)
        bottom.addWidget(self.volume_label)

        self.meter = LevelMeter(central)
        bottom.addWidget(self.meter, stretch=1)

        self.ptt_status_label = QLabel("VOX", central)
        self.ptt_status_label.setFixedWidth(120)
        bottom.addWidget(self.ptt_status_label)

        outer.addLayout(bottom)

        self._update_volume_label()
        self.statusBar().showMessage("Starting…")

    def _build_menu(self) -> None:
        menu = self.menuBar()

        file_menu = menu.addMenu("&File")
        quit_action = QAction("&Quit", self)
        quit_action.triggered.connect(self.close)
        file_menu.addAction(quit_action)

        settings_menu = menu.addMenu("&Settings")
        open_settings = QAction("&Settings…", self)
        open_settings.triggered.connect(self._open_settings)
        settings_menu.addAction(open_settings)

        help_menu = menu.addMenu("&Help")
        about = QAction("&About", self)
        about.triggered.connect(self._show_about)
        help_menu.addAction(about)

    # -- audio lifecycle ------------------------------------------------

    def _start_audio(self, input_name: str | None, output_name: str | None) -> None:
        """(Re)open the input and output streams on the configured devices.
        A failure on either side is reported but non-fatal -- the app stays
        usable (e.g. import files, edit settings)."""
        self._stop_audio()

        out_dev, out_sink = audio_devices.resolve_output_device(output_name)
        in_dev, in_source = audio_devices.resolve_input_device(input_name)

        engine = AudioEngine(
            device=out_dev,
            compressor=self._compressor,
            route_to_pipewire_sink=out_sink,
        )
        engine.set_volume(self.config.output_volume)
        recorder = Recorder(device=in_dev, route_to_pipewire_source=in_source)

        errors = []
        try:
            engine.start()
            self._engine = engine
        except Exception as exc:  # noqa: BLE001
            errors.append(f"kimenet ({output_name or 'alap'}): {exc}")
        try:
            recorder.start()
            self._recorder = recorder
        except Exception as exc:  # noqa: BLE001
            errors.append(f"bemenet ({input_name or 'alap'}): {exc}")

        self._audio_ready = self._engine is not None
        if errors:
            self.statusBar().showMessage("Audio hiba — " + "; ".join(errors))
        else:
            self.statusBar().showMessage(
                f"Audio ready (in: {input_name or 'default'}, out: {output_name or 'default'})"
            )

    def _stop_audio(self) -> None:
        if self._recorder is not None:
            self._recorder.stop_stream()
            self._recorder = None
        if self._engine is not None:
            self._engine.stop_stream()
            self._engine = None

    def _sync_ptt_target(self) -> None:
        model_id, port_path, baud_rate = self.config.hamlib_effective_target()
        self._ptt_set_target.emit(self.config.ptt_mode, model_id, port_path, baud_rate)
        if self.config.ptt_mode == "cat":
            self._ptt_connect.emit()
            self.ptt_status_label.setText("CAT…")
        else:
            self.ptt_status_label.setText("VOX")

    # -- slot transport --------------------------------------------------

    def _on_play_requested(self, index: int) -> None:
        if not self._audio_ready or self._engine is None:
            self.statusBar().showMessage("No output audio device.")
            return
        if self._recording_slot is not None:
            return
        samples = self.slot_store.load(index)
        if samples is None or len(samples) == 0:
            self.statusBar().showMessage(f"Slot {index + 1} is empty.")
            return

        # Replace any current playback immediately, then run the PTT-engage
        # sequence for the new slot.
        self._engine.stop()
        self._clear_playing_ui()
        self._pending_slot = index
        self.statusBar().showMessage(f"Preparing to transmit — {self._slot_label(index)}…")
        self._ptt_key_on.emit()

    def _on_ptt_engaged(self) -> None:
        index = self._pending_slot
        if index is None:
            return
        self.ptt_status_label.setText("TX" if self.config.ptt_mode == "cat" else "VOX · TX")
        QTimer.singleShot(self.config.ptt_lead_in_ms, lambda: self._begin_playback(index))

    def _begin_playback(self, index: int) -> None:
        if self._pending_slot != index or self._engine is None:
            return
        samples = self.slot_store.load(index)
        if samples is None:
            self._pending_slot = None
            self._ptt_key_off.emit()
            return
        self._pending_slot = None
        self._engine.play(samples, index)
        self.slots[index].set_playing(True)
        self.statusBar().showMessage(f"Transmitting — {self._slot_label(index)}")

    def _on_escape(self) -> None:
        if self._pending_slot is not None or any(s._playing for s in self.slots):
            self._stop_playback()

    def _on_stop_requested(self, index: int) -> None:
        self._stop_playback()

    def _stop_playback(self) -> None:
        if self._engine is not None:
            self._engine.stop()
        self._pending_slot = None
        self._clear_playing_ui()
        QTimer.singleShot(self.config.ptt_tail_ms, self._ptt_key_off.emit)
        self.statusBar().showMessage("Transmission finished.")

    def _on_ptt_released(self) -> None:
        if self.config.ptt_mode == "cat":
            self.ptt_status_label.setText("CAT csatlakozva")
        else:
            self.ptt_status_label.setText("VOX")

    def _clear_playing_ui(self) -> None:
        for slot in self.slots:
            slot.set_playing(False)
        self.meter.set_source_label("INPUT")

    # -- recording ------------------------------------------------------

    def _on_record_toggled(self, index: int, on: bool) -> None:
        if on:
            self._start_recording(index)
        else:
            self._finish_recording(index)

    def _start_recording(self, index: int) -> None:
        if self._recorder is None:
            self.statusBar().showMessage("No input audio device for recording.")
            self.slots[index].set_recording(False)
            return
        if self._engine is not None and self._engine.is_playing():
            self._stop_playback()
        self._recording_slot = index
        self._recorder.start_recording()
        self.slots[index].set_recording(True)
        for i, slot in enumerate(self.slots):
            slot.set_other_activity(i != index)
        self.statusBar().showMessage(f"Recording — {self._slot_label(index)}")

    def _finish_recording(self, index: int) -> None:
        if self._recorder is None or self._recording_slot != index:
            return
        samples = self._recorder.stop_recording()
        self._recording_slot = None
        for slot in self.slots:
            slot.set_other_activity(False)
        slot = self.slots[index]
        slot.set_recording(False)
        if len(samples) == 0:
            self.statusBar().showMessage("The recording was empty — not saved.")
            self._refresh_slot_audio_state()
            return
        try:
            self.slot_store.save_samples(index, samples, TARGET_SAMPLERATE)
        except Exception as exc:  # noqa: BLE001
            self.statusBar().showMessage(f"Saving recording failed: {exc}")
        else:
            self.statusBar().showMessage(
                f"Recording saved — {self._slot_label(index)} ({self.slot_store.duration_s(index):.1f}s)"
            )
        self._refresh_slot_audio_state()

    # -- file import / clear / rename ----------------------------------

    def _on_load_requested(self, index: int) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, f"Audio file for slot {index + 1}", "", _AUDIO_FILE_FILTER
        )
        if not path:
            return
        try:
            self.slot_store.import_file(index, path)
        except Exception as exc:  # noqa: BLE001 -- libsndfile raises many types
            self.statusBar().showMessage(f"Loading failed: {exc}")
            return
        self.statusBar().showMessage(
            f"Loaded — {self._slot_label(index)} ({self.slot_store.duration_s(index):.1f}s)"
        )
        self._refresh_slot_audio_state()

    def _on_clear_requested(self, index: int) -> None:
        if not self.slot_store.has_audio(index):
            return
        confirm = QMessageBox.question(
            self,
            "Clear slot",
            f"Delete the audio in slot {self._slot_label(index)}?",
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        self.slot_store.clear(index)
        self.statusBar().showMessage(f"Slot cleared — {index + 1}.")
        self._refresh_slot_audio_state()

    def _on_name_changed(self, index: int, text: str) -> None:
        self.config.slot_names[index] = text.strip() or str(index + 1)

    def _slot_label(self, index: int) -> str:
        name = self.config.slot_names[index].strip()
        return name or f"Slot {index + 1}"

    def _refresh_slot_audio_state(self) -> None:
        for i, slot in enumerate(self.slots):
            present = self.slot_store.has_audio(i)
            slot.set_audio_present(present, self.slot_store.duration_s(i) if present else 0.0)

    # -- volume + poll -------------------------------------------------

    def _on_volume_changed(self, value: int) -> None:
        self.config.output_volume = value / 100.0
        if self._engine is not None:
            self._engine.set_volume(self.config.output_volume)
        self._update_volume_label()

    def _update_volume_label(self) -> None:
        v = self.config.output_volume
        if v <= 0.0009:
            self.volume_label.setText("−∞ dB")
        else:
            import math

            self.volume_label.setText(f"{20 * math.log10(v):+.0f} dB")

    def _on_poll(self) -> None:
        engine = self._engine
        recorder = self._recorder

        if engine is not None and engine.take_finished():
            self._clear_playing_ui()
            QTimer.singleShot(self.config.ptt_tail_ms, self._ptt_key_off.emit)
            self.statusBar().showMessage("Transmission finished.")

        playing = engine is not None and engine.is_playing()
        if playing:
            self.meter.set_source_label("TX")
            self.meter.set_peak(engine.output_peak())
            progress = engine.playback_progress()
            active = engine.active_slot()
            if progress is not None and active is not None:
                played, _total = progress
                self.slots[active].set_progress(played / TARGET_SAMPLERATE)
        else:
            self.meter.set_source_label("INPUT")
            self.meter.set_peak(recorder.input_peak() if recorder is not None else 0.0)

        if recorder is not None and self._recording_slot is not None:
            if recorder.take_limit_hit():
                self.statusBar().showMessage("Recording stopped automatically (max length).")
                self._finish_recording(self._recording_slot)
            elif self._recording_slot is not None:
                self.slots[self._recording_slot].set_recording_elapsed(recorder.recorded_seconds())

    # -- settings + about ---------------------------------------------

    def _open_settings(self) -> None:
        prev_input = self.config.input_device
        prev_output = self.config.output_device
        prev_ptt_mode = self.config.ptt_mode
        prev_target = self.config.hamlib_effective_target()

        dialog = SettingsDialog(self.config, self)
        if not dialog.exec():
            return

        self._compressor.update(
            enabled=self.config.compressor_enabled,
            threshold_db=self.config.compressor_threshold_db,
            ratio=self.config.compressor_ratio,
            attack_ms=self.config.compressor_attack_ms,
            release_ms=self.config.compressor_release_ms,
            makeup_db=self.config.compressor_makeup_db,
        )
        if (
            self.config.input_device != prev_input
            or self.config.output_device != prev_output
        ):
            self._start_audio(self.config.input_device, self.config.output_device)
        if (
            self.config.ptt_mode != prev_ptt_mode
            or self.config.hamlib_effective_target() != prev_target
        ):
            self._sync_ptt_target()

    def _show_about(self) -> None:
        QMessageBox.information(
            self,
            "About",
            f"CQ Player — v{__version__}\n\n"
            "Pre-recorded audio player for radio amateurs\n"
            "(recording, 8 slots, CAT/VOX PTT, master compressor).",
        )

    # -- shutdown ------------------------------------------------------

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt override)
        self._poll.stop()
        if self._recording_slot is not None:
            self._finish_recording(self._recording_slot)
        self._stop_audio()

        self._ptt_shutdown.emit()
        self._ptt_thread.quit()
        self._ptt_thread.wait(2000)

        for i, slot in enumerate(self.slots):
            self.config.slot_names[i] = slot.name_edit.text().strip() or str(i + 1)
        self.config.save()
        super().closeEvent(event)

    # -- PTT status signal handlers ---------------------------------

    def _on_ptt_connection_changed(self, connected: bool, detail: str) -> None:
        self.ptt_status_label.setText(detail)
        self.statusBar().showMessage(f"Radio: {detail}")

    def _on_ptt_error(self, message: str) -> None:
        self.statusBar().showMessage(message)
        # A failed key_on leaves a slot armed but never playing -- unwind it.
        if self._pending_slot is not None:
            self._pending_slot = None
            self._clear_playing_ui()
