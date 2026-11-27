"""Settings dialog: Audio devices, Radio / PTT, and Compressor.

Structure and the Hamlib section are lifted from the reference project's
settings dialog (device combos with a live rescan, the ~300-entry editable
rig-model combo with a "contains" completer, serial-vs-rigctld connection
toggle, a "Test connection" button). ``_on_accept`` writes straight into the
shared ``AppConfig`` and saves it, same as there.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from cqplayer.audio import devices as audio_devices
from cqplayer.config import AppConfig
from cqplayer.hamlib.ctypes_bindings import RIG_MODEL_NETRIGCTL, HamlibUnavailableError
from cqplayer.hamlib.rig_client import HamlibError, HamlibRig, list_rig_models
from cqplayer.hamlib.serial_ports import list_serial_ports
from cqplayer.ui.style import make_separator

_BAUD_RATE_PRESETS = [1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200]


class SettingsDialog(QDialog):
    def __init__(self, config: AppConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.config = config
        self.setWindowTitle("Settings")

        layout = QVBoxLayout(self)
        tabs = QTabWidget(self)
        layout.addWidget(tabs)

        tabs.addTab(self._build_audio_tab(), "Audio devices")
        tabs.addTab(self._build_radio_tab(), "Radio / PTT")
        tabs.addTab(self._build_compressor_tab(), "Compressor")

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    # -- Audio devices ------------------------------------------------------

    def _build_audio_tab(self) -> QWidget:
        widget = QWidget(self)
        form = QFormLayout(widget)

        self.input_device_combo = QComboBox(self)
        self.output_device_combo = QComboBox(self)
        self.audio_error_label = QLabel("", self)
        self.audio_error_label.setWordWrap(True)

        self._populate_device_combos()

        form.addRow("Input device (recording):", self.input_device_combo)
        form.addRow("Output device (radio):", self.output_device_combo)

        rescan = QPushButton("Rescan devices", self)
        rescan.setProperty("role", "secondary")
        rescan.clicked.connect(self._on_rescan_clicked)
        form.addRow(rescan)
        form.addRow(self.audio_error_label)
        return widget

    def _populate_device_combos(
        self, preserve_input: str | None = None, preserve_output: str | None = None
    ) -> None:
        if preserve_input is None:
            preserve_input = self.config.input_device
        if preserve_output is None:
            preserve_output = self.config.output_device
        try:
            inputs = audio_devices.list_input_devices()
            outputs = audio_devices.list_output_devices()
        except Exception as exc:  # noqa: BLE001 -- PortAudio failures must not crash the dialog
            self.audio_error_label.setText(f"Device list error: {exc}")
            return
        self.audio_error_label.setText("")
        self._fill_combo(self.input_device_combo, [d.label for d in inputs], preserve_input)
        self._fill_combo(self.output_device_combo, [d.label for d in outputs], preserve_output)

    @staticmethod
    def _fill_combo(combo: QComboBox, labels: list[str], selected: str | None) -> None:
        combo.blockSignals(True)
        combo.clear()
        combo.addItem("(system default)", userData=None)
        combo.addItems(labels)
        if selected:
            idx = combo.findText(selected)
            if idx >= 0:
                combo.setCurrentIndex(idx)
        combo.blockSignals(False)

    def _on_rescan_clicked(self) -> None:
        try:
            audio_devices.rescan_devices()
        except Exception as exc:  # noqa: BLE001
            self.audio_error_label.setText(f"Rescan error: {exc}")
        self._populate_device_combos(
            preserve_input=self.input_device_combo.currentText() or None,
            preserve_output=self.output_device_combo.currentText() or None,
        )

    def _selected_device(self, combo: QComboBox) -> str | None:
        if combo.currentIndex() <= 0:
            return None
        return combo.currentText().strip() or None

    # -- Radio / PTT --------------------------------------------------------

    def _build_radio_tab(self) -> QWidget:
        widget = QWidget(self)
        form = QFormLayout(widget)

        self.ptt_mode_combo = QComboBox(self)
        self.ptt_mode_combo.addItem("VOX (the radio keys itself)", userData="vox")
        self.ptt_mode_combo.addItem("CAT (Hamlib PTT)", userData="cat")
        idx = self.ptt_mode_combo.findData(self.config.ptt_mode)
        self.ptt_mode_combo.setCurrentIndex(idx if idx >= 0 else 0)
        form.addRow("PTT mode:", self.ptt_mode_combo)

        self.lead_in_spin = QSpinBox(self)
        self.lead_in_spin.setRange(0, 2000)
        self.lead_in_spin.setSingleStep(10)
        self.lead_in_spin.setSuffix(" ms")
        self.lead_in_spin.setValue(self.config.ptt_lead_in_ms)
        form.addRow("PTT lead-in:", self.lead_in_spin)

        self.tail_spin = QSpinBox(self)
        self.tail_spin.setRange(0, 2000)
        self.tail_spin.setSingleStep(10)
        self.tail_spin.setSuffix(" ms")
        self.tail_spin.setValue(self.config.ptt_tail_ms)
        form.addRow("PTT tail:", self.tail_spin)

        form.addRow(make_separator(self))

        try:
            models = list_rig_models()
        except HamlibUnavailableError as exc:
            form.addRow(QLabel(f"CAT unavailable: {exc}"))
            self.connection_type_combo = None
            self.rig_model_combo = None
            self.port_combo = None
            self.baud_rate_combo = None
            self.network_host_edit = None
            self.network_port_spin = None
            self.test_result_label = None
            return widget

        self._radio_form = form
        self.connection_type_combo = QComboBox(self)
        self.connection_type_combo.addItem("Serial port", userData="serial")
        self.connection_type_combo.addItem("Network — rigctld (TCP)", userData="network")
        conn_idx = self.connection_type_combo.findData(self.config.hamlib_connection_type)
        self.connection_type_combo.setCurrentIndex(conn_idx if conn_idx >= 0 else 0)
        self.connection_type_combo.currentIndexChanged.connect(self._update_connection_rows)
        form.addRow("Connection:", self.connection_type_combo)

        self.rig_model_combo = QComboBox(self)
        self.rig_model_combo.setEditable(True)
        self.rig_model_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.rig_model_combo.addItem("(none selected)", userData=None)
        for model in models:
            self.rig_model_combo.addItem(str(model), userData=model.model_id)
        completer = QCompleter([str(m) for m in models], self.rig_model_combo)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.rig_model_combo.setCompleter(completer)
        sel = self.rig_model_combo.findData(self.config.hamlib_rig_model_id)
        self.rig_model_combo.setCurrentIndex(sel if sel >= 0 else 0)
        form.addRow("Radio model:", self.rig_model_combo)

        self.port_combo = QComboBox(self)
        self.port_combo.setEditable(True)
        self.port_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.port_combo.lineEdit().setPlaceholderText("/dev/ttyUSB0")
        self._populate_port_combo()
        port_row = QHBoxLayout()
        port_row.setContentsMargins(0, 0, 0, 0)
        port_row.addWidget(self.port_combo, stretch=1)
        refresh_port = QPushButton("Refresh", self)
        refresh_port.setProperty("role", "secondary")
        refresh_port.clicked.connect(lambda: self._populate_port_combo(self.port_combo.currentText()))
        port_row.addWidget(refresh_port)
        self._port_row = port_row
        form.addRow("Port:", port_row)

        self.baud_rate_combo = QComboBox(self)
        self.baud_rate_combo.setEditable(True)
        for baud in _BAUD_RATE_PRESETS:
            self.baud_rate_combo.addItem(str(baud))
        self.baud_rate_combo.setCurrentText(str(self.config.hamlib_baud_rate))
        form.addRow("Baud rate:", self.baud_rate_combo)

        self.network_host_edit = QComboBox(self)
        self.network_host_edit.setEditable(True)
        self.network_host_edit.addItems(["localhost", "127.0.0.1"])
        self.network_host_edit.setCurrentText(self.config.hamlib_network_host)
        form.addRow("rigctld host:", self.network_host_edit)

        self.network_port_spin = QSpinBox(self)
        self.network_port_spin.setRange(1, 65535)
        self.network_port_spin.setValue(self.config.hamlib_network_port)
        form.addRow("rigctld port:", self.network_port_spin)

        self._update_connection_rows()

        test_button = QPushButton("Test connection", self)
        test_button.setProperty("role", "secondary")
        test_button.clicked.connect(self._on_test_connection_clicked)
        form.addRow(test_button)
        self.test_result_label = QLabel("", self)
        self.test_result_label.setWordWrap(True)
        form.addRow(self.test_result_label)
        return widget

    def _populate_port_combo(self, preserve: str | None = None) -> None:
        if preserve is None:
            preserve = self.config.hamlib_port_path
        try:
            ports = list_serial_ports()
        except Exception:  # noqa: BLE001
            ports = []
        self.port_combo.blockSignals(True)
        self.port_combo.clear()
        for port in ports:
            self.port_combo.addItem(port.device)
            self.port_combo.setItemData(
                self.port_combo.count() - 1,
                f"{port.device} -- {port.description}",
                Qt.ItemDataRole.ToolTipRole,
            )
        existing = self.port_combo.findText(preserve)
        if existing >= 0:
            self.port_combo.setCurrentIndex(existing)
        else:
            self.port_combo.setEditText(preserve)
        self.port_combo.blockSignals(False)

    def _update_connection_rows(self) -> None:
        if self.connection_type_combo is None:
            return
        is_network = self.connection_type_combo.currentData() == "network"
        for field in (self.rig_model_combo, self._port_row, self.baud_rate_combo):
            self._radio_form.setRowVisible(field, not is_network)
        for field in (self.network_host_edit, self.network_port_spin):
            self._radio_form.setRowVisible(field, is_network)

    def _current_hamlib_target(self) -> tuple[int | None, str, int | None]:
        if self.connection_type_combo is not None and (
            self.connection_type_combo.currentData() == "network"
        ):
            host = self.network_host_edit.currentText().strip() or "localhost"
            return (RIG_MODEL_NETRIGCTL, f"{host}:{self.network_port_spin.value()}", None)
        return (
            self.rig_model_combo.currentData(),
            self.port_combo.currentText().strip(),
            self._parsed_baud_rate(),
        )

    def _parsed_baud_rate(self) -> int | None:
        if self.baud_rate_combo is None:
            return None
        try:
            return int(self.baud_rate_combo.currentText().strip())
        except ValueError:
            return None

    def _on_test_connection_clicked(self) -> None:
        model_id, port_path, baud_rate = self._current_hamlib_target()
        if model_id is None:
            self.test_result_label.setText("Select a radio model first.")
            return
        self.test_result_label.setText("Connecting…")
        rig = HamlibRig(model_id=model_id, port_path=port_path, baud_rate=baud_rate)
        try:
            rig.open()
        except (HamlibError, HamlibUnavailableError) as exc:
            self.test_result_label.setText(f"Failed: {exc}")
            return
        rig.close()
        self.test_result_label.setText("Connected ✓")

    # -- Compressor -------------------------------------------------------

    def _build_compressor_tab(self) -> QWidget:
        widget = QWidget(self)
        form = QFormLayout(widget)

        self.compressor_enabled_check = QCheckBox("Master compressor enabled", self)
        self.compressor_enabled_check.setChecked(self.config.compressor_enabled)
        form.addRow(self.compressor_enabled_check)
        form.addRow(make_separator(self))

        self.threshold_spin = _dspin(-60.0, 0.0, 1.0, " dB", self.config.compressor_threshold_db)
        form.addRow("Threshold:", self.threshold_spin)

        self.ratio_spin = _dspin(1.0, 20.0, 0.5, " : 1", self.config.compressor_ratio)
        form.addRow("Ratio:", self.ratio_spin)

        self.attack_spin = _dspin(0.1, 200.0, 1.0, " ms", self.config.compressor_attack_ms)
        form.addRow("Attack:", self.attack_spin)

        self.release_spin = _dspin(5.0, 2000.0, 5.0, " ms", self.config.compressor_release_ms)
        form.addRow("Release:", self.release_spin)

        self.makeup_spin = _dspin(0.0, 24.0, 0.5, " dB", self.config.compressor_makeup_db)
        form.addRow("Makeup gain:", self.makeup_spin)
        return widget

    # -- accept ------------------------------------------------------------

    def _on_accept(self) -> None:
        self.config.input_device = self._selected_device(self.input_device_combo)
        self.config.output_device = self._selected_device(self.output_device_combo)

        self.config.ptt_mode = self.ptt_mode_combo.currentData()
        self.config.ptt_lead_in_ms = self.lead_in_spin.value()
        self.config.ptt_tail_ms = self.tail_spin.value()

        if self.rig_model_combo is not None:
            self.config.hamlib_connection_type = self.connection_type_combo.currentData()
            self.config.hamlib_rig_model_id = self.rig_model_combo.currentData()
            self.config.hamlib_port_path = self.port_combo.currentText().strip()
            baud = self._parsed_baud_rate()
            if baud is not None:
                self.config.hamlib_baud_rate = baud
            self.config.hamlib_network_host = (
                self.network_host_edit.currentText().strip() or "localhost"
            )
            self.config.hamlib_network_port = self.network_port_spin.value()

        self.config.compressor_enabled = self.compressor_enabled_check.isChecked()
        self.config.compressor_threshold_db = self.threshold_spin.value()
        self.config.compressor_ratio = self.ratio_spin.value()
        self.config.compressor_attack_ms = self.attack_spin.value()
        self.config.compressor_release_ms = self.release_spin.value()
        self.config.compressor_makeup_db = self.makeup_spin.value()

        self.config.save()
        self.accept()


def _dspin(lo: float, hi: float, step: float, suffix: str, value: float) -> QDoubleSpinBox:
    spin = QDoubleSpinBox()
    spin.setRange(lo, hi)
    spin.setSingleStep(step)
    spin.setSuffix(suffix)
    spin.setValue(value)
    return spin
