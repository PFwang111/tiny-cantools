"""Send Panel for CANalyzer - allows sending CAN messages manually."""

import logging
from typing import Optional, Dict

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QFormLayout,
    QLabel, QLineEdit, QSpinBox, QPushButton, QComboBox,
    QCheckBox, QGroupBox, QTableWidget, QTableWidgetItem,
    QMessageBox, QHeaderView, QAbstractItemView, QMenu
)

from ..core.message import CANMessage, Direction
from ..core.dbc_manager import DBCManager

logger = logging.getLogger(__name__)


class SendPanel(QWidget):
    """Panel for sending CAN messages manually."""

    message_send_requested = Signal(CANMessage)

    def __init__(self, dbc_manager: DBCManager, parent=None):
        super().__init__(parent)
        self._dbc_manager = dbc_manager
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        # Title
        title = QLabel("<h3>Send CAN Message</h3>")
        layout.addWidget(title)

        # CAN ID
        form = QFormLayout()

        id_layout = QHBoxLayout()
        self._id_edit = QLineEdit()
        self._id_edit.setPlaceholderText("0x123 or 291")
        id_layout.addWidget(self._id_edit)

        self._ext_id_check = QCheckBox("Extended ID")
        id_layout.addWidget(self._ext_id_check)

        self._fd_check = QCheckBox("CAN FD")
        id_layout.addWidget(self._fd_check)

        id_layout.addStretch()
        form.addRow("CAN ID:", id_layout)

        # Data
        self._data_edit = QLineEdit()
        self._data_edit.setPlaceholderText("AA BB CC DD ... (hex bytes separated by space)")
        form.addRow("Data (hex):", self._data_edit)

        # DLC
        self._dlc_spin = QSpinBox()
        self._dlc_spin.setRange(0, 64)
        self._dlc_spin.setValue(8)
        form.addRow("DLC:", self._dlc_spin)

        # Channel
        self._channel_spin = QSpinBox()
        self._channel_spin.setRange(0, 7)
        self._channel_spin.setValue(0)
        form.addRow("Channel:", self._channel_spin)

        layout.addLayout(form)

        # Send buttons
        btn_layout = QHBoxLayout()

        self._send_once_btn = QPushButton("📤 Send Once")
        self._send_once_btn.clicked.connect(self._send_once)
        btn_layout.addWidget(self._send_once_btn)

        self._send_cyclic_btn = QPushButton("🔁 Send Cyclic")
        self._send_cyclic_btn.setCheckable(True)
        self._send_cyclic_btn.clicked.connect(self._toggle_cyclic)
        btn_layout.addWidget(self._send_cyclic_btn)

        btn_layout.addStretch()
        layout.addLayout(btn_layout)

        # Cyclic settings
        cyclic_group = QGroupBox("Cyclic Settings")
        cyclic_layout = QFormLayout(cyclic_group)

        self._cycle_time_spin = QSpinBox()
        self._cycle_time_spin.setRange(1, 10000)
        self._cycle_time_spin.setValue(100)
        self._cycle_time_spin.setSuffix(" ms")
        cyclic_layout.addRow("Cycle Time:", self._cycle_time_spin)

        self._cycle_count_spin = QSpinBox()
        self._cycle_count_spin.setRange(0, 1000000)
        self._cycle_count_spin.setValue(0)
        self._cycle_count_spin.setSpecialValueText("Unlimited")
        cyclic_layout.addRow("Count:", self._cycle_count_spin)

        layout.addWidget(cyclic_group)

        # Message list
        layout.addWidget(QLabel("<h4>Sent Messages History</h4>"))

        self._history_table = QTableWidget()
        self._history_table.setColumnCount(5)
        self._history_table.setHorizontalHeaderLabels(
            ["ID", "DLC", "Data", "Count", "Type"]
        )
        self._history_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._history_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self._history_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self._history_table.customContextMenuRequested.connect(self._show_context_menu)
        self._history_table.verticalHeader().setVisible(False)
        header = self._history_table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(QHeaderView.Stretch)
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        layout.addWidget(self._history_table)

        layout.addStretch()

    def _parse_id(self) -> Optional[int]:
        """Parse CAN ID from input."""
        text = self._id_edit.text().strip()
        if not text:
            return None
        try:
            if text.startswith('0x') or text.startswith('0X'):
                return int(text, 16)
            return int(text)
        except ValueError:
            return None

    def _parse_data(self) -> Optional[bytes]:
        """Parse hex data from input."""
        text = self._data_edit.text().strip()
        if not text:
            return b''
        try:
            parts = text.split()
            return bytes(int(p, 16) for p in parts)
        except ValueError:
            return None

    def _send_once(self):
        """Send a single message."""
        can_id = self._parse_id()
        if can_id is None:
            QMessageBox.warning(self, "Invalid Input", "Please enter a valid CAN ID.")
            return

        data = self._parse_data()
        if data is None:
            QMessageBox.warning(self, "Invalid Input", "Please enter valid hex data (e.g., AA BB CC).")
            return

        dlc = self._dlc_spin.value()
        if len(data) > dlc:
            data = data[:dlc]
        elif len(data) < dlc:
            data = data + b'\x00' * (dlc - len(data))

        msg = CANMessage(
            arbitration_id=can_id,
            data=data,
            dlc=dlc,
            is_extended_id=self._ext_id_check.isChecked(),
            is_fd=self._fd_check.isChecked(),
            channel=self._channel_spin.value(),
            direction=Direction.TX
        )

        self.message_send_requested.emit(msg)
        self._add_to_history(msg, "Once")

    def _toggle_cyclic(self, checked: bool):
        """Toggle cyclic sending."""
        if checked:
            self._send_once_btn.setEnabled(False)
            self._send_cyclic_btn.setText("⏹ Stop Cyclic")
        else:
            self._send_once_btn.setEnabled(True)
            self._send_cyclic_btn.setText("🔁 Send Cyclic")

    def _add_to_history(self, msg: CANMessage, msg_type: str):
        """Add message to history table."""
        row = self._history_table.rowCount()
        self._history_table.insertRow(row)

        self._history_table.setItem(row, 0, QTableWidgetItem(msg.id_hex))
        self._history_table.setItem(row, 1, QTableWidgetItem(str(msg.dlc)))
        self._history_table.setItem(row, 2, QTableWidgetItem(msg.data_hex))
        self._history_table.setItem(row, 3, QTableWidgetItem("1"))
        self._history_table.setItem(row, 4, QTableWidgetItem(msg_type))

    def _show_context_menu(self, pos):
        index = self._history_table.indexAt(pos)
        if not index.isValid():
            return

        menu = QMenu(self)
        resend_action = menu.addAction("Resend")
        delete_action = menu.addAction("Delete")

        action = menu.exec(self._history_table.viewport().mapToGlobal(pos))
        if action == resend_action:
            # TODO: Implement resend from history
            pass
        elif action == delete_action:
            self._history_table.removeRow(index.row())

    def set_id(self, can_id: int, is_extended: bool = False):
        """Set CAN ID from external source."""
        self._id_edit.setText(f"0x{can_id:08X}" if is_extended else f"0x{can_id:03X}")
        self._ext_id_check.setChecked(is_extended)

    def set_data(self, data: bytes):
        """Set data from external source."""
        self._data_edit.setText(" ".join(f"{b:02X}" for b in data))
        self._dlc_spin.setValue(len(data))
