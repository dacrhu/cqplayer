"""App-wide QSS: accent colors for the big per-slot Play buttons, the Record
buttons, and the neutral "secondary" utility buttons.

Deliberately narrow -- it adds colored accents on top of whatever base Qt/
system theme is active (light or dark), it does not reskin the whole app.
Colors are from the Flat UI Colors palette (https://flatuicolors.com/),
matching the reference project.

Dynamic properties (``playing`` on the Play button, ``recording`` on the
Record button) only re-evaluate on the widget's next style polish, so
SlotWidget calls ``style().unpolish(w); style().polish(w)`` after toggling
them.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QWidget

_PLAY_GREEN = "#2ecc71"
_PLAY_GREEN_HOVER = "#27ae60"
_STOP_RED = "#e74c3c"
_STOP_RED_HOVER = "#c0392b"
_REC_RED = "#e74c3c"
_DISABLED_BG = "#7f8c8d"
_DISABLED_FG = "#dcdcdc"
_SEPARATOR = "#95a5a6"


def make_separator(parent: QWidget | None = None) -> QFrame:
    line = QFrame(parent)
    line.setObjectName("separatorLine")
    line.setFrameShape(QFrame.Shape.HLine)
    line.setFixedHeight(2)
    return line


STYLESHEET = f"""
QFrame#separatorLine {{ background-color: {_SEPARATOR}; border: none; }}

/* Big per-slot Play/Stop button */
QPushButton#slotPlayButton {{
    min-height: 64px;
    font-size: 17px;
    font-weight: 700;
    color: #ffffff;
    background-color: {_PLAY_GREEN};
    border: none;
    border-radius: 6px;
    padding: 4px 8px;
}}
QPushButton#slotPlayButton:hover {{ background-color: {_PLAY_GREEN_HOVER}; }}
QPushButton#slotPlayButton[playing="true"] {{ background-color: {_STOP_RED}; }}
QPushButton#slotPlayButton[playing="true"]:hover {{ background-color: {_STOP_RED_HOVER}; }}
QPushButton#slotPlayButton:disabled {{ background-color: {_DISABLED_BG}; color: {_DISABLED_FG}; }}

/* Per-slot Record toggle */
QPushButton#slotRecordButton {{
    border: 1px solid {_SEPARATOR};
    border-radius: 4px;
    padding: 4px 10px;
}}
QPushButton#slotRecordButton[recording="true"] {{
    background-color: {_REC_RED};
    color: #ffffff;
    border-color: {_REC_RED};
}}

/* Neutral utility buttons (Load, Clear, Rescan, Test connection, ...) */
QPushButton[role="secondary"] {{
    background-color: palette(button);
    border: 1px solid {_SEPARATOR};
    border-radius: 4px;
    padding: 4px 10px;
}}
QPushButton[role="secondary"]:hover {{ background-color: palette(midlight); }}
QPushButton[role="secondary"]:disabled {{
    background-color: {_DISABLED_BG};
    border-color: {_DISABLED_BG};
    color: {_DISABLED_FG};
}}

QLabel[role="fieldLabel"] {{ color: palette(placeholdertext); font-size: 0.92em; }}
"""
