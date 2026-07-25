"""Signal watch panel (WCH-002) with sparklines and threshold alarms (WCH-003).

A table of user-watched signals: current value, running min/max, a mini
trend sparkline, and threshold state. Thresholds default to the DBC
min/max and can be edited per signal; violations highlight the row and
raise a status-bar alarm (re-armed when the signal returns to range).
"""

import logging
from collections import deque
from typing import Dict, List, Optional

from PySide6.QtCore import Qt, QTimer, Signal, QSize
from PySide6.QtGui import QColor, QBrush
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QTreeWidget, QTreeWidgetItem, QMenu, QHeaderView,
    QAbstractItemView, QDialog, QFormLayout, QDoubleSpinBox, QDialogButtonBox,
    QLabel
)

from ..core.message import CANMessage
from .widgets.sparkline import SparklineDelegate

logger = logging.getLogger(__name__)

COL_NAME = 0
COL_VALUE = 1
COL_UNIT = 2
COL_MIN = 3
COL_MAX = 4
COL_TREND = 5
COL_ALM = 6

_SPARK_POINTS = 120


class _ThresholdDialog(QDialog):
    """Edit low/high alarm thresholds for a signal."""

    def __init__(self, name: str, low: Optional[float], high: Optional[float],
                 parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Thresholds: {name}")
        layout = QFormLayout(self)

        self._low = QDoubleSpinBox()
        self._low.setRange(-1e12, 1e12)
        self._low.setDecimals(4)
        self._low.setValue(low if low is not None else 0.0)
        self._low.setSpecialValueText("(none)")
        self._low.setMinimum(-1e12)
        layout.addRow("Low limit:", self._low)

        self._high = QDoubleSpinBox()
        self._high.setRange(-1e12, 1e12)
        self._high.setDecimals(4)
        self._high.setValue(high if high is not None else 0.0)
        layout.addRow("High limit:", self._high)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def values(self):
        return self._low.value(), self._high.value()


class _WatchEntry:
    """Per-signal watch state."""

    def __init__(self, name: str, unit: str, low: Optional[float],
                 high: Optional[float]):
        self.name = name
        self.unit = unit
        self.low = low
        self.high = high
        self.values = deque(maxlen=_SPARK_POINTS)
        self.current: Optional[float] = None
        self.run_min: Optional[float] = None
        self.run_max: Optional[float] = None
        self.alarm = False

    def add_point(self, value: float):
        self.values.append(value)
        self.current = value
        if self.run_min is None or value < self.run_min:
            self.run_min = value
        if self.run_max is None or value > self.run_max:
            self.run_max = value

    def check_alarm(self) -> bool:
        """Update alarm state; returns True on a rising edge."""
        if self.current is None:
            return False
        violated = ((self.low is not None and self.current < self.low) or
                    (self.high is not None and self.current > self.high))
        rising = violated and not self.alarm
        self.alarm = violated
        return rising


class WatchPanel(QWidget):
    """Dockable signal watch list with sparklines and threshold alarms."""

    alarm_raised = Signal(str, float)  # signal name, current value

    def __init__(self, parent=None):
        super().__init__(parent)
        self._entries: Dict[str, _WatchEntry] = {}
        self._items: Dict[str, QTreeWidgetItem] = {}
        self._setup_ui()

        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._refresh)
        self._refresh_timer.start(200)  # 5 Hz display refresh

    # ------------------------------------------------------------------ UI

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(2)

        hint = QLabel("Right-click a signal in the DBC browser to watch it")
        hint.setStyleSheet("color: #888;")
        layout.addWidget(hint)

        self._tree = QTreeWidget()
        self._tree.setHeaderLabels(
            ["Signal", "Value", "Unit", "Min", "Max", "Trend", "ALM"]
        )
        self._tree.setRootIsDecorated(False)
        self._tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self._tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self._tree.customContextMenuRequested.connect(self._show_context_menu)
        self._tree.setItemDelegateForColumn(COL_TREND, SparklineDelegate(self._tree))

        header = self._tree.header()
        header.setSectionResizeMode(COL_NAME, QHeaderView.Stretch)
        for col in (COL_VALUE, COL_UNIT, COL_MIN, COL_MAX, COL_ALM):
            header.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(COL_TREND, QHeaderView.Interactive)
        self._tree.setColumnWidth(COL_TREND, 140)

        layout.addWidget(self._tree)

    # ------------------------------------------------------------ watch admin

    def add_signal(self, full_name: str, unit: str = "",
                   low: Optional[float] = None, high: Optional[float] = None) -> bool:
        """Watch a signal; thresholds default to the DBC min/max."""
        if full_name in self._entries:
            return False
        entry = _WatchEntry(full_name, unit, low, high)
        self._entries[full_name] = entry

        item = QTreeWidgetItem()
        item.setText(COL_NAME, full_name.rsplit(".", 1)[-1])
        item.setToolTip(COL_NAME, full_name)
        item.setData(COL_NAME, Qt.UserRole, full_name)
        item.setSizeHint(COL_NAME, QSize(-1, 30))  # room for the sparkline
        item.setText(COL_VALUE, "-")
        item.setText(COL_UNIT, unit)
        item.setText(COL_MIN, "-")
        item.setText(COL_MAX, "-")
        item.setText(COL_ALM, "")
        for col in (COL_VALUE, COL_MIN, COL_MAX, COL_ALM):
            item.setTextAlignment(col, Qt.AlignRight | Qt.AlignVCenter)
        self._tree.addTopLevelItem(item)
        self._items[full_name] = item
        logger.info(f"Watching signal: {full_name} (limits: {low}, {high})")
        return True

    def remove_signal(self, full_name: str):
        self._entries.pop(full_name, None)
        item = self._items.pop(full_name, None)
        if item is not None:
            self._tree.takeTopLevelItem(self._tree.indexOfTopLevelItem(item))

    def watched_signals(self) -> List[str]:
        return list(self._entries.keys())

    def get_config(self) -> List[dict]:
        """Snapshot watch entries for project persistence."""
        return [
            {"name": e.name, "unit": e.unit, "low": e.low, "high": e.high}
            for e in self._entries.values()
        ]

    def apply_config(self, entries: List[dict]):
        """Restore watch entries from a project file."""
        self.clear_all()
        for entry in entries:
            name = entry.get("name")
            if name:
                self.add_signal(name, entry.get("unit", ""),
                                entry.get("low"), entry.get("high"))

    def clear_all(self):
        self._entries.clear()
        self._items.clear()
        self._tree.clear()

    # -------------------------------------------------------------- ingest

    def process_messages(self, msgs: List[CANMessage]):
        """Feed a decoded message batch (live or playback)."""
        if not self._entries:
            return
        for msg in msgs:
            for sig_name, sig_value in msg.signals.items():
                entry = (self._entries.get(f"{msg.name}.{sig_name}") or
                         self._entries.get(sig_name))
                if entry is not None:
                    entry.add_point(sig_value.physical_value)

    # ------------------------------------------------------------- refresh

    def _refresh(self):
        for name, entry in self._entries.items():
            item = self._items.get(name)
            if item is None:
                continue

            if entry.check_alarm():
                self.alarm_raised.emit(name, entry.current)

            if entry.current is None:
                continue
            item.setText(COL_VALUE, f"{entry.current:.3f}")
            item.setText(COL_MIN, "-" if entry.run_min is None else f"{entry.run_min:.3f}")
            item.setText(COL_MAX, "-" if entry.run_max is None else f"{entry.run_max:.3f}")

            if entry.alarm:
                item.setText(COL_ALM, "ALM")
                item.setBackground(COL_VALUE, QBrush(QColor(120, 40, 40)))
                item.setForeground(COL_VALUE, QBrush(QColor(255, 120, 120)))
            else:
                item.setText(COL_ALM, "")
                item.setBackground(COL_VALUE, QBrush())
                item.setForeground(COL_VALUE, QBrush())

            # Sparkline data via roles (delegate paints it)
            item.setData(COL_TREND, Qt.UserRole, list(entry.values))
            item.setData(COL_TREND, Qt.UserRole + 1,
                         (entry.low, entry.high) if (entry.low is not None or
                                                     entry.high is not None) else None)
            item.setData(COL_TREND, Qt.UserRole + 2, entry.alarm)

    # ---------------------------------------------------------- thresholds

    def set_thresholds(self, full_name: str, low: Optional[float],
                       high: Optional[float]):
        entry = self._entries.get(full_name)
        if entry:
            entry.low = low
            entry.high = high

    def get_thresholds(self, full_name: str):
        entry = self._entries.get(full_name)
        return (entry.low, entry.high) if entry else (None, None)

    def _show_context_menu(self, pos):
        items = self._tree.selectedItems()
        if not items:
            return
        name = items[0].data(COL_NAME, Qt.UserRole)
        if not name:
            return

        menu = QMenu(self)
        thr_action = menu.addAction("Edit thresholds...")
        reset_action = menu.addAction("Reset min/max")
        menu.addSeparator()
        remove_action = menu.addAction("Remove from watch")

        action = menu.exec(self._tree.viewport().mapToGlobal(pos))
        if action == remove_action:
            self.remove_signal(name)
        elif action == thr_action:
            entry = self._entries[name]
            dialog = _ThresholdDialog(name, entry.low, entry.high, self)
            if dialog.exec() == QDialog.Accepted:
                low, high = dialog.values()
                self.set_thresholds(name, low, high)
        elif action == reset_action:
            entry = self._entries[name]
            entry.run_min = None
            entry.run_max = None
