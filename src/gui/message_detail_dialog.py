"""Message detail dialog (TRC-004): bit-level view + decoded signal values.

Opened by double-clicking a trace row. Shows the raw bytes as a bit grid
with each signal's bit span highlighted in its own color (correct mapping
for both Intel/little-endian and Motorola/big-endian signals), plus a
table of decoded physical/raw/enum values.
"""

import logging
from typing import Dict, Optional, Tuple

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QBrush
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QTableWidget, QTableWidgetItem,
    QHeaderView, QSplitter, QWidget, QGroupBox
)

from ..core.message import CANMessage, Direction

logger = logging.getLogger(__name__)

# Signal span colors (readable on the dark theme)
_SPAN_COLORS = [
    "#3b6ea5", "#4a8f4a", "#a5733b", "#8f4a8f", "#3b8f8f",
    "#a53b3b", "#6ea53b", "#a53b73", "#5a5aa5", "#3ba573",
]


def signal_bit_cells(start: int, length: int, is_little_endian: bool,
                     dlc: int):
    """Yield (byte, bit) cell coordinates covered by a signal.

    DBC start-bit conventions (bit index n -> byte n//8, bit n%8; bit 7 is
    the byte's MSB):
    - Little endian (@1): start is the LSB; bit i of the signal is at
      linear index start+i, cell = (idx//8, idx%8).
    - Big endian (@0): start is the MSB; bits descend within the byte,
      then continue at the next byte's MSB.
    """
    if is_little_endian:
        for i in range(length):
            idx = start + i
            byte = idx // 8
            if byte >= dlc:
                break
            yield byte, idx % 8
    else:
        byte, bit = start // 8, start % 8
        for _ in range(length):
            if byte >= dlc:
                break
            yield byte, bit
            if bit == 0:
                byte += 1
                bit = 7
            else:
                bit -= 1


class MessageDetailDialog(QDialog):
    """Non-modal message inspector with bit-level signal highlighting."""

    def __init__(self, msg: CANMessage, parent=None):
        super().__init__(parent, Qt.Window)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle(f"Message Details — {msg.id_hex} {msg.name}")
        self._msg = msg
        self._setup_ui()
        self.resize(560, 480)

    def _setup_ui(self):
        layout = QVBoxLayout(self)

        # Header info
        ts_line = f"{self._msg.timestamp:.6f}"
        if self._msg.absolute_timestamp is not None:
            ts_line += f"  (abs {self._msg.absolute_timestamp:.6f})"
        direction = "TX" if self._msg.direction == Direction.TX else "RX"
        flags = []
        if self._msg.is_extended_id:
            flags.append("EXT")
        if self._msg.is_fd:
            flags.append("FD")
        if self._msg.is_error_frame:
            flags.append("ERROR")
        flag_str = f"  [{' '.join(flags)}]" if flags else ""
        header = QLabel(
            f"<b>{self._msg.name}</b>  {self._msg.id_hex}{flag_str}<br>"
            f"Time: {ts_line}   Ch: {self._msg.channel + 1}   Dir: {direction}   "
            f"DLC: {self._msg.dlc}<br>Data: {self._msg.data_hex}"
        )
        header.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(header)

        splitter = QSplitter(Qt.Vertical)

        # --- Bit grid ---
        grid_group = QGroupBox("Bit layout (colored by signal)")
        grid_layout = QVBoxLayout(grid_group)
        self._bit_table = QTableWidget()
        grid_layout.addWidget(self._bit_table)
        splitter.addWidget(grid_group)

        # --- Signal values ---
        sig_group = QGroupBox("Decoded signals")
        sig_layout = QVBoxLayout(sig_group)
        self._sig_table = QTableWidget()
        sig_layout.addWidget(self._sig_table)
        splitter.addWidget(sig_group)

        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)
        layout.addWidget(splitter)

        self._build_bit_grid()
        self._build_signal_table()

    # ----------------------------------------------------------- bit grid

    def _build_bit_grid(self):
        msg = self._msg
        dlc = max(1, msg.dlc)
        table = self._bit_table
        table.setColumnCount(8)
        table.setRowCount(dlc)
        table.setHorizontalHeaderLabels([f"b{7 - i}" for i in range(8)])
        table.setVerticalHeaderLabels([f"Byte {i}" for i in range(dlc)])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.verticalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setSelectionMode(QTableWidget.NoSelection)

        # Fill raw bit values (MSB first per byte)
        for byte_idx in range(dlc):
            byte_val = msg.data[byte_idx] if byte_idx < len(msg.data) else 0
            for bit in range(8):
                col = 7 - bit  # display b7..b0 left to right
                cell = QTableWidgetItem(str((byte_val >> bit) & 1))
                cell.setTextAlignment(Qt.AlignCenter)
                table.setItem(byte_idx, col, cell)

        # Color signal spans
        dbc_msg = msg.dbc_message
        if dbc_msg is None:
            return
        for idx, sig in enumerate(getattr(dbc_msg, "signals", [])):
            color = QColor(_SPAN_COLORS[idx % len(_SPAN_COLORS)])
            is_little = getattr(sig, "byte_order", "little_endian") in (
                "little_endian", "little"
            )
            start = getattr(sig, "start", 0)
            length = getattr(sig, "length", 0)
            for byte, bit in signal_bit_cells(start, length, is_little, dlc):
                col = 7 - bit
                cell = table.item(byte, col)
                if cell is None:
                    continue
                cell.setBackground(QBrush(color))
                cell.setForeground(QBrush(QColor("#ffffff")))
                cell.setToolTip(f"{sig.name} ({start}+{length}b)")
                cell.setData(Qt.UserRole, sig.name)

        # Clicking a grid cell highlights the matching signal row
        table.cellClicked.connect(self._on_bit_clicked)

    def _on_bit_clicked(self, row: int, col: int):
        cell = self._bit_table.item(row, col)
        sig_name = cell.data(Qt.UserRole) if cell else None
        if not sig_name:
            return
        for r in range(self._sig_table.rowCount()):
            name_item = self._sig_table.item(r, 0)
            if name_item and name_item.text() == sig_name:
                self._sig_table.selectRow(r)
                return

    # ------------------------------------------------------- signal table

    def _build_signal_table(self):
        table = self._sig_table
        signals = self._msg.signals or {}
        table.setColumnCount(5)
        table.setHorizontalHeaderLabels(
            ["Signal", "Physical", "Raw", "Unit", "Enum"]
        )
        table.setRowCount(len(signals))
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectRows)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for col in range(1, 5):
            table.horizontalHeader().setSectionResizeMode(
                col, QHeaderView.ResizeToContents
            )

        for row, sig in enumerate(signals.values()):
            values = [
                sig.name,
                f"{sig.physical_value:.6g}",
                str(sig.raw_value),
                sig.unit,
                sig.enum_value or "-",
            ]
            for col, text in enumerate(values):
                item = QTableWidgetItem(text)
                if col in (1, 2):
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                table.setItem(row, col, item)

        if not signals:
            table.setRowCount(1)
            item = QTableWidgetItem("(no DBC signals decoded)")
            item.setForeground(QBrush(QColor("#888888")))
            table.setItem(0, 0, item)
