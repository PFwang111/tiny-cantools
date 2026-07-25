"""Trace View for CANalyzer - real-time CAN message display table."""

import logging
from typing import Optional, Dict, List

from PySide6.QtCore import (
    Qt, Signal, QTimer, QAbstractTableModel, QModelIndex, QSize,
    QSortFilterProxyModel
)
from PySide6.QtGui import QColor, QBrush, QFont
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QTableView, QHeaderView, QAbstractItemView,
    QLabel, QHBoxLayout, QLineEdit, QPushButton, QComboBox, QMenu, QMessageBox,
    QStyle
)

from ..core.message import CANMessage, Direction

logger = logging.getLogger(__name__)


class TraceFilterProxyModel(QSortFilterProxyModel):
    """Filter proxy matching hex CAN IDs and message names (case-insensitive)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._text = ""

    def set_filter_text(self, text: str):
        self._text = text.strip().lower()
        self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        if not self._text:
            return True
        model = self.sourceModel()
        msg = model.get_message(source_row) if model else None
        if msg is None:
            return False
        text = self._text
        # Hex ID: matches both "0x123" and "123" style input
        if text in msg.id_hex.lower():
            return True
        if text.startswith("0x") and text[2:] in msg.id_hex.lower():
            return True
        # Message name
        if text in msg.name.lower():
            return True
        # Channel number
        if text == str(msg.channel + 1):
            return True
        return False


class TraceTableModel(QAbstractTableModel):
    """Table model for trace view."""

    COLUMNS = [
        ("Timestamp", "timestamp"),
        ("Channel", "channel"),
        ("Dir", "direction"),
        ("ID", "arbitration_id"),
        ("Name", "name"),
        ("DLC", "dlc"),
        ("Data", "data_hex"),
        ("Cycle", "cycle_time"),
        ("Count", "count"),
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        self._messages: List[CANMessage] = []
        self._message_map: Dict[int, CANMessage] = {}  # arbitration_id -> latest message
        self._max_rows = 10000

    def rowCount(self, parent=QModelIndex()):
        return len(self._messages)

    def columnCount(self, parent=QModelIndex()):
        return len(self.COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return self.COLUMNS[section][0]
        return None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or index.row() >= len(self._messages):
            return None

        msg = self._messages[index.row()]
        col = index.column()

        if role == Qt.DisplayRole:
            if col == 0:
                # Playback messages carry the original wall-clock time in
                # absolute_timestamp; show relative + absolute then.
                if msg.absolute_timestamp is not None:
                    return f"{msg.timestamp:.6f} ({msg.absolute_timestamp:.3f})"
                return f"{msg.timestamp:.6f}"
            elif col == 1:
                return str(msg.channel + 1)
            elif col == 2:
                return "TX" if msg.direction == Direction.TX else "RX"
            elif col == 3:
                return msg.id_hex
            elif col == 4:
                return msg.name
            elif col == 5:
                return str(msg.dlc)
            elif col == 6:
                return msg.data_hex
            elif col == 7:
                return f"{msg.cycle_time:.1f}" if msg.cycle_time else "-"
            elif col == 8:
                return str(msg.count)

        elif role == Qt.TextAlignmentRole:
            if col in [0, 1, 5, 7, 8]:
                return Qt.AlignRight | Qt.AlignVCenter
            return Qt.AlignLeft | Qt.AlignVCenter

        elif role == Qt.ForegroundRole:
            if msg.is_error_frame:
                return QBrush(QColor(255, 90, 90))
            if msg.direction == Direction.TX:
                return QBrush(QColor(100, 160, 255))
            return None  # palette default — readable on both themes

        elif role == Qt.BackgroundRole:
            from .theme import is_dark
            if msg.is_error_frame:
                return QBrush(QColor(120, 40, 40) if is_dark() else QColor(255, 200, 200))
            if msg.is_fd:
                return QBrush(QColor(80, 80, 45) if is_dark() else QColor(255, 255, 220))
            return None

        elif role == Qt.FontRole:
            if msg.is_error_frame:
                font = QFont()
                font.setBold(True)
                return font
            return None

        return None

    def add_messages(self, msgs: list):
        """Add multiple messages to the trace in a single batch (much faster than add_message)."""
        if not msgs:
            return
        
        first_row = len(self._messages)
        
        # Trim if adding would exceed max_rows
        total_after = first_row + len(msgs)
        if total_after > self._max_rows:
            # Remove oldest rows first
            removed = total_after - self._max_rows
            self.beginRemoveRows(QModelIndex(), 0, removed - 1)
            self._messages = self._messages[removed:]
            self.endRemoveRows()
            first_row = len(self._messages)
        
        # Batch insert
        last_row = first_row + len(msgs) - 1
        self.beginInsertRows(QModelIndex(), first_row, last_row)
        self._messages.extend(msgs)
        for msg in msgs:
            self._message_map[msg.arbitration_id] = msg
        self.endInsertRows()

    def add_message(self, msg: CANMessage):
        """Add a single message to the trace."""
        self.beginInsertRows(QModelIndex(), len(self._messages), len(self._messages))
        self._messages.append(msg)
        self._message_map[msg.arbitration_id] = msg

        # Trim if too many rows
        if len(self._messages) > self._max_rows:
            removed = len(self._messages) - self._max_rows
            self.beginRemoveRows(QModelIndex(), 0, removed - 1)
            self._messages = self._messages[removed:]
            self.endRemoveRows()

        self.endInsertRows()

    def update_message(self, msg: CANMessage):
        """Update or add a message (for existing IDs, update cycle time)."""
        # Check if we already have this ID in the last few messages
        for i in range(len(self._messages) - 1, max(-1, len(self._messages) - 50), -1):
            if self._messages[i].arbitration_id == msg.arbitration_id:
                # Update existing message
                self._messages[i] = msg
                self.dataChanged.emit(self.index(i, 0), self.index(i, len(self.COLUMNS) - 1))
                return
        self.add_message(msg)

    def clear(self):
        """Clear all messages."""
        self.beginResetModel()
        self._messages.clear()
        self._message_map.clear()
        self.endResetModel()

    def get_message(self, row: int) -> Optional[CANMessage]:
        if 0 <= row < len(self._messages):
            return self._messages[row]
        return None

    def get_messages(self) -> List[CANMessage]:
        return list(self._messages)


class TraceView(QWidget):
    """Trace view widget for displaying CAN messages in real-time."""

    message_selected = Signal(CANMessage)
    message_double_clicked = Signal(CANMessage)
    send_requested = Signal(CANMessage)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._setup_ui()
        self._paused = False

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        # Toolbar
        toolbar = QHBoxLayout()
        toolbar.setSpacing(4)

        self._pause_btn = QPushButton(self.style().standardIcon(QStyle.SP_MediaPause), "Pause")
        self._pause_btn.setCheckable(True)
        self._pause_btn.toggled.connect(self._on_pause_toggle)
        toolbar.addWidget(self._pause_btn)

        self._clear_btn = QPushButton(self.style().standardIcon(QStyle.SP_TrashIcon), "Clear")
        self._clear_btn.clicked.connect(self.clear)
        toolbar.addWidget(self._clear_btn)

        toolbar.addStretch()

        self._filter_edit = QLineEdit()
        self._filter_edit.setPlaceholderText("Filter by ID (hex) or name...")
        self._filter_edit.setMaximumWidth(250)
        self._filter_edit.setClearButtonEnabled(True)
        self._filter_edit.textChanged.connect(self._on_filter_text_changed)
        toolbar.addWidget(self._filter_edit)

        self._row_count_label = QLabel("Rows: 0")
        toolbar.addWidget(self._row_count_label)

        layout.addLayout(toolbar)

        # Table
        self._table = QTableView()
        self._model = TraceTableModel(self)
        self._proxy = TraceFilterProxyModel(self)
        self._proxy.setSourceModel(self._model)
        self._table.setModel(self._proxy)

        self._table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self._table.setAlternatingRowColors(True)
        self._table.setShowGrid(False)
        self._table.verticalHeader().setVisible(False)
        self._table.setContextMenuPolicy(Qt.CustomContextMenu)
        self._table.customContextMenuRequested.connect(self._show_context_menu)

        # Header setup
        header = self._table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)  # Timestamp
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)  # Channel
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)  # Dir
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)  # ID
        header.setSectionResizeMode(4, QHeaderView.Stretch)           # Name
        header.setSectionResizeMode(5, QHeaderView.ResizeToContents)  # DLC
        header.setSectionResizeMode(6, QHeaderView.ResizeToContents)  # Data
        header.setSectionResizeMode(7, QHeaderView.ResizeToContents)  # Cycle
        header.setSectionResizeMode(8, QHeaderView.ResizeToContents)  # Count

        layout.addWidget(self._table)

        # Double click handler
        self._table.doubleClicked.connect(self._on_double_click)

        # Auto scroll timer
        self._scroll_timer = QTimer(self)
        self._scroll_timer.timeout.connect(self._auto_scroll)
        self._scroll_timer.start(100)

    def add_messages(self, msgs: list):
        """Add multiple messages to the trace view in a batch."""
        if self._paused or not msgs:
            return
        self._model.add_messages(msgs)
        self._row_count_label.setText(f"Rows: {len(self._model.get_messages())}")

    def add_message(self, msg: CANMessage):
        """Add a single message to the trace view."""
        if self._paused:
            return
        self._model.update_message(msg)
        self._row_count_label.setText(f"Rows: {len(self._model.get_messages())}")

    def clear(self):
        """Clear all messages."""
        self._model.clear()
        self._row_count_label.setText("Rows: 0")

    def _on_pause_toggle(self, checked: bool):
        self._paused = checked
        self._pause_btn.setText("Resume" if checked else "Pause")

    def _auto_scroll(self):
        if not self._paused and self._model.rowCount() > 0:
            self._table.scrollToBottom()

    def _on_double_click(self, index):
        msg = self._model.get_message(self._proxy.mapToSource(index).row())
        if msg:
            self.message_double_clicked.emit(msg)

    def _show_context_menu(self, pos):
        index = self._table.indexAt(pos)
        if not index.isValid():
            return

        msg = self._model.get_message(self._proxy.mapToSource(index).row())
        if not msg:
            return

        menu = QMenu(self)
        send_action = menu.addAction("Send same message")
        copy_action = menu.addAction("Copy to clipboard")
        details_action = menu.addAction("View details")

        action = menu.exec(self._table.viewport().mapToGlobal(pos))
        if action == send_action:
            self.send_requested.emit(msg)
        elif action == copy_action:
            text = str(msg)
            from PySide6.QtWidgets import QApplication
            QApplication.clipboard().setText(text)
        elif action == details_action:
            self._show_message_details(msg)

    def _show_message_details(self, msg: CANMessage):
        details = f"""Message Details:

Timestamp: {msg.timestamp:.6f}
Absolute Timestamp: {f'{msg.absolute_timestamp:.6f}' if msg.absolute_timestamp is not None else '-'}
Channel: {msg.channel + 1}
Direction: {'TX' if msg.direction == Direction.TX else 'RX'}
ID: {msg.id_hex} ({msg.arbitration_id})
Extended ID: {'Yes' if msg.is_extended_id else 'No'}
CAN FD: {'Yes' if msg.is_fd else 'No'}
Error Frame: {'Yes' if msg.is_error_frame else 'No'}
DLC: {msg.dlc}
Data: {msg.data_hex}

Signals:
"""
        if msg.signals:
            for sig in msg.signals.values():
                details += f"  {sig}\n"
        else:
            details += "  (No DBC signals decoded)\n"

        QMessageBox.information(self, "Message Details", details)

    def _on_filter_text_changed(self, text: str):
        self._proxy.set_filter_text(text)

    def get_selected_messages(self) -> List[CANMessage]:
        """Get selected messages."""
        messages = []
        for index in self._table.selectionModel().selectedRows():
            msg = self._model.get_message(self._proxy.mapToSource(index).row())
            if msg:
                messages.append(msg)
        return messages

    def set_paused(self, paused: bool):
        self._paused = paused
        self._pause_btn.setChecked(paused)

    @property
    def is_paused(self) -> bool:
        return self._paused
