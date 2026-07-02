"""Connection Dialog for CANalyzer - configure CAN interface settings."""

import logging
from typing import Optional, List

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout,
    QLabel, QComboBox, QLineEdit, QSpinBox, QCheckBox,
    QPushButton, QDialogButtonBox, QGroupBox, QMessageBox
)

import can

logger = logging.getLogger(__name__)


class ConnectionDialog(QDialog):
    """Dialog for configuring CAN connection settings."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Connect to CAN Bus")
        self.setMinimumWidth(400)
        self._setup_ui()
        self._load_interfaces()

    def _setup_ui(self):
        layout = QVBoxLayout(self)

        # Interface settings
        form = QFormLayout()

        self._interface_combo = QComboBox()
        self._interface_combo.setEditable(True)
        self._interface_combo.currentTextChanged.connect(self._on_interface_changed)
        form.addRow("Interface:", self._interface_combo)

        self._channel_edit = QLineEdit()
        self._channel_edit.setPlaceholderText("e.g., can0, 0, COM3")
        form.addRow("Channel:", self._channel_edit)

        self._bitrate_spin = QSpinBox()
        self._bitrate_spin.setRange(10000, 10000000)
        self._bitrate_spin.setValue(500000)
        self._bitrate_spin.setSingleStep(100000)
        self._bitrate_spin.setSuffix(" bps")
        form.addRow("Bitrate:", self._bitrate_spin)

        layout.addLayout(form)

        # CAN FD settings
        fd_group = QGroupBox("CAN FD Options")
        fd_layout = QVBoxLayout(fd_group)

        self._fd_check = QCheckBox("Enable CAN FD")
        fd_layout.addWidget(self._fd_check)

        fd_form = QFormLayout()
        self._data_bitrate_spin = QSpinBox()
        self._data_bitrate_spin.setRange(10000, 10000000)
        self._data_bitrate_spin.setValue(2000000)
        self._data_bitrate_spin.setSingleStep(100000)
        self._data_bitrate_spin.setSuffix(" bps")
        self._data_bitrate_spin.setEnabled(False)
        fd_form.addRow("Data Bitrate:", self._data_bitrate_spin)
        fd_layout.addLayout(fd_form)

        self._fd_check.toggled.connect(self._data_bitrate_spin.setEnabled)
        layout.addWidget(fd_group)

        # Buttons
        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        # Preset buttons
        preset_layout = QHBoxLayout()
        preset_layout.addWidget(QLabel("Presets:"))

        virtual_btn = QPushButton("Virtual (test)")
        virtual_btn.clicked.connect(self._set_virtual)
        preset_layout.addWidget(virtual_btn)

        socketcan_btn = QPushButton("SocketCAN (Linux)")
        socketcan_btn.clicked.connect(self._set_socketcan)
        preset_layout.addWidget(socketcan_btn)

        pcan_btn = QPushButton("PCAN (Windows)")
        pcan_btn.clicked.connect(self._set_pcan)
        preset_layout.addWidget(pcan_btn)

        preset_layout.addStretch()
        layout.addLayout(preset_layout)

        layout.addStretch()

    def _load_interfaces(self):
        """Load available CAN interfaces."""
        interfaces = list(can.interfaces.VALID_INTERFACES)
        interfaces.sort()
        for iface in interfaces:
            self._interface_combo.addItem(iface)

        # Add common virtual/test interfaces
        if 'virtual' in interfaces:
            self._interface_combo.setCurrentText('virtual')
        elif 'socketcan' in interfaces:
            self._interface_combo.setCurrentText('socketcan')
        elif 'pcan' in interfaces:
            self._interface_combo.setCurrentText('pcan')

    def _on_interface_changed(self, text: str):
        """Update defaults when interface changes."""
        if text == 'virtual':
            self._channel_edit.setText('')
        elif text == 'socketcan':
            self._channel_edit.setText('vcan0')
        elif text in ('pcan', 'peak_can'):
            self._channel_edit.setText('PCAN_USBBUS1')
        elif text == 'kvaser':
            self._channel_edit.setText('0')
        elif text == 'ixxat':
            self._channel_edit.setText('0')
        elif text == 'slcan':
            self._channel_edit.setText('COM3')

    def _set_virtual(self):
        self._interface_combo.setCurrentText('virtual')
        self._channel_edit.setText('')
        self._bitrate_spin.setValue(500000)
        self._fd_check.setChecked(False)

    def _set_socketcan(self):
        self._interface_combo.setCurrentText('socketcan')
        self._channel_edit.setText('vcan0')
        self._bitrate_spin.setValue(500000)
        self._fd_check.setChecked(False)

    def _set_pcan(self):
        self._interface_combo.setCurrentText('pcan')
        self._channel_edit.setText('PCAN_USBBUS1')
        self._bitrate_spin.setValue(500000)
        self._fd_check.setChecked(False)

    def _on_accept(self):
        if not self._interface_combo.currentText():
            QMessageBox.warning(self, "Invalid Input", "Please select an interface.")
            return
        self.accept()

    def get_settings(self) -> dict:
        """Get connection settings as dictionary."""
        return {
            'interface': self._interface_combo.currentText(),
            'channel': self._channel_edit.text() or None,
            'bitrate': self._bitrate_spin.value(),
            'fd': self._fd_check.isChecked(),
            'data_bitrate': self._data_bitrate_spin.value() if self._fd_check.isChecked() else None,
        }
