"""One slot's UI: an editable name, a big Play/Stop button, and Record /
Load / Clear controls with a progress bar.

Pure view -- it emits intent signals keyed by slot index and exposes small
setters MainWindow calls to reflect engine/recorder state. It never touches
the audio layer itself.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QWidget,
)


def _fmt_time(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    return f"{seconds // 60}:{seconds % 60:02d}"


class SlotWidget(QGroupBox):
    play_requested = Signal(int)
    stop_requested = Signal(int)
    record_toggled = Signal(int, bool)
    load_requested = Signal(int)
    clear_requested = Signal(int)
    name_changed = Signal(int, str)

    def __init__(self, index: int, name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.index = index
        self._playing = False
        self._recording = False
        self._has_audio = False
        self._duration_s = 0.0

        layout = QGridLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setHorizontalSpacing(6)
        layout.setVerticalSpacing(6)

        self.name_edit = QLineEdit(name, self)
        self.name_edit.setPlaceholderText(f"Slot {index + 1}")
        self.name_edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.name_edit.editingFinished.connect(
            lambda: self.name_changed.emit(self.index, self.name_edit.text())
        )
        layout.addWidget(self.name_edit, 0, 0, 1, 3)

        self.play_button = QPushButton(self._play_text(False), self)
        self.play_button.setObjectName("slotPlayButton")
        self.play_button.clicked.connect(self._on_play_clicked)
        layout.addWidget(self.play_button, 1, 0, 1, 3)

        self.progress = QProgressBar(self)
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 1000)
        self.progress.setValue(0)
        self.progress.setFixedHeight(6)
        layout.addWidget(self.progress, 2, 0, 1, 3)

        self.time_label = QLabel("empty", self)
        self.time_label.setProperty("role", "fieldLabel")
        layout.addWidget(self.time_label, 3, 0, 1, 3)

        self.record_button = QPushButton("● Record", self)
        self.record_button.setObjectName("slotRecordButton")
        self.record_button.setCheckable(True)
        self.record_button.clicked.connect(self._on_record_clicked)
        layout.addWidget(self.record_button, 4, 0)

        self.load_button = QPushButton("File…", self)
        self.load_button.setProperty("role", "secondary")
        self.load_button.clicked.connect(lambda: self.load_requested.emit(self.index))
        layout.addWidget(self.load_button, 4, 1)

        self.clear_button = QPushButton("Clear", self)
        self.clear_button.setProperty("role", "secondary")
        self.clear_button.clicked.connect(lambda: self.clear_requested.emit(self.index))
        layout.addWidget(self.clear_button, 4, 2)

        self._refresh_enabled()

    # -- signal handlers ----------------------------------------------------

    def _on_play_clicked(self) -> None:
        if self._playing:
            self.stop_requested.emit(self.index)
        else:
            self.play_requested.emit(self.index)

    def _on_record_clicked(self) -> None:
        self.record_toggled.emit(self.index, self.record_button.isChecked())

    # -- state setters (called by MainWindow) -----------------------------

    def set_audio_present(self, present: bool, duration_s: float) -> None:
        self._has_audio = present
        self._duration_s = duration_s
        if not present:
            self.progress.setValue(0)
            self.time_label.setText("empty")
        else:
            self.time_label.setText(f"0:00 / {_fmt_time(duration_s)}")
        self._refresh_enabled()

    def _play_text(self, playing: bool) -> str:
        key = f"F{self.index + 1}"
        return f"■  STOP ({key})" if playing else f"▶  PLAY ({key})"

    def set_playing(self, playing: bool) -> None:
        if playing == self._playing:
            return
        self._playing = playing
        self.play_button.setText(self._play_text(playing))
        self.play_button.setProperty("playing", "true" if playing else "false")
        _repolish(self.play_button)
        if not playing:
            self.progress.setValue(0)
            if self._has_audio:
                self.time_label.setText(f"0:00 / {_fmt_time(self._duration_s)}")
        self._refresh_enabled()

    def set_progress(self, played_s: float) -> None:
        if self._duration_s <= 0:
            return
        frac = min(1.0, played_s / self._duration_s)
        self.progress.setValue(int(frac * 1000))
        self.time_label.setText(f"{_fmt_time(played_s)} / {_fmt_time(self._duration_s)}")

    def set_recording(self, recording: bool) -> None:
        self._recording = recording
        if self.record_button.isChecked() != recording:
            self.record_button.setChecked(recording)
        self.record_button.setText("● Recording" if recording else "● Record")
        self.record_button.setProperty("recording", "true" if recording else "false")
        _repolish(self.record_button)
        if recording:
            self.time_label.setText("recording…")
        self._refresh_enabled()

    def set_recording_elapsed(self, seconds: float) -> None:
        if self._recording:
            self.time_label.setText(f"recording… {_fmt_time(seconds)}")

    def set_other_activity(self, busy: bool) -> None:
        """Another slot is recording -- disable this one's transport so two
        slots can't fight over the streams."""
        self._other_busy = busy
        self._refresh_enabled()

    # -- internals ------------------------------------------------------------

    _other_busy = False

    def _refresh_enabled(self) -> None:
        other_busy = getattr(self, "_other_busy", False)
        self.play_button.setEnabled(self._has_audio and not self._recording and not other_busy)
        self.record_button.setEnabled(not self._playing and not other_busy)
        self.load_button.setEnabled(not self._playing and not self._recording and not other_busy)
        self.clear_button.setEnabled(
            self._has_audio and not self._playing and not self._recording and not other_busy
        )


def _repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)
