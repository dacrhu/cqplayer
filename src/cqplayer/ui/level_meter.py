"""A horizontal audio level meter with green/amber/red zones and a decaying
peak-hold tick.

Shows one source at a time: the input signal normally, or the outgoing
(post-compressor, post-volume) level while a slot is playing -- MainWindow's
poll timer feeds it whichever is relevant and sets the caption via
``set_source_label``.

Values come in as linear peak amplitude (0.0-1.0) and are drawn on a dBFS
scale from ``_MIN_DB`` to 0.
"""

from __future__ import annotations

import time

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter
from PySide6.QtWidgets import QWidget

_MIN_DB = -60.0
_AMBER_DB = -12.0
_RED_DB = -3.0
_PEAK_HOLD_S = 1.2
_PEAK_DECAY_DB_PER_S = 20.0


def _to_db(linear: float) -> float:
    if linear <= 1e-7:
        return _MIN_DB
    import math

    return max(_MIN_DB, min(0.0, 20.0 * math.log10(linear)))


def _db_fraction(db: float) -> float:
    return (db - _MIN_DB) / (0.0 - _MIN_DB)


class LevelMeter(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(26)
        self.setMinimumWidth(160)
        self._level_db = _MIN_DB
        self._peak_db = _MIN_DB
        self._peak_set_at = 0.0
        self._label = "INPUT"

    def set_source_label(self, text: str) -> None:
        if text != self._label:
            self._label = text
            self.update()

    def set_peak(self, linear: float) -> None:
        now = time.monotonic()
        db = _to_db(linear)
        self._level_db = db

        # Peak-hold: jump up instantly, then hold, then decay.
        held = self._peak_db - _PEAK_DECAY_DB_PER_S * max(0.0, now - self._peak_set_at - _PEAK_HOLD_S)
        if db >= self._peak_db or now - self._peak_set_at > _PEAK_HOLD_S + 2.0:
            self._peak_db = db
            self._peak_set_at = now
        else:
            self._peak_db = max(db, held, _MIN_DB)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt override)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)

        rect = self.rect().adjusted(1, 1, -1, -1)
        w = rect.width()
        h = rect.height()

        painter.fillRect(rect, self.palette().base())

        # Filled bar up to the current level.
        level_frac = _db_fraction(self._level_db)
        bar_w = int(w * level_frac)
        if bar_w > 0:
            gradient = QLinearGradient(rect.left(), 0, rect.right(), 0)
            gradient.setColorAt(0.0, QColor("#2ecc71"))
            gradient.setColorAt(max(0.0, _db_fraction(_AMBER_DB)), QColor("#2ecc71"))
            gradient.setColorAt(min(1.0, _db_fraction(_AMBER_DB) + 0.001), QColor("#f1c40f"))
            gradient.setColorAt(max(0.0, _db_fraction(_RED_DB)), QColor("#f1c40f"))
            gradient.setColorAt(min(1.0, _db_fraction(_RED_DB) + 0.001), QColor("#e74c3c"))
            gradient.setColorAt(1.0, QColor("#e74c3c"))
            painter.fillRect(QRectF(rect.left(), rect.top(), bar_w, h), gradient)

        # Peak-hold tick.
        peak_frac = _db_fraction(self._peak_db)
        if peak_frac > 0.0:
            x = rect.left() + int(w * peak_frac)
            painter.setPen(QColor("#ecf0f1") if self._peak_db < _RED_DB else QColor("#c0392b"))
            painter.drawLine(x, rect.top(), x, rect.bottom())

        # Frame + caption.
        painter.setPen(QColor(self.palette().mid().color()))
        painter.drawRect(rect)
        painter.setPen(self.palette().text().color())
        painter.drawText(rect.adjusted(6, 0, -6, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._label)
        painter.end()
