"""Bus statistics panel (TRC-005).

Per-ID table (count, rate, average cycle) plus a summary row (total
frames, error frames, bus load estimate). Fed per decoded message from
MainWindow; display refreshes at 2 Hz.
"""

import logging
import time
from collections import deque
from typing import Dict, List, Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QBrush
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QTreeWidget, QTreeWidgetItem,
    QHeaderView, QPushButton
)

from ..core.message import CANMessage

logger = logging.getLogger(__name__)

_RATE_WINDOW_S = 2.0


class _IdStats:
    __slots__ = ("name", "count", "errors", "last_ts", "cycle_sum",
                 "cycle_n", "times", "is_extended")

    def __init__(self):
        self.name = ""
        self.count = 0
        self.errors = 0
        self.last_ts: Optional[float] = None
        self.cycle_sum = 0.0
        self.cycle_n = 0
        self.times = deque(maxlen=2000)  # recent arrival times (monotonic)
        self.is_extended = False


class StatsPanel(QWidget):
    """Dockable bus statistics view."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._stats: Dict[int, _IdStats] = {}
        self._total = 0
        self._error_total = 0
        self._bitrate: Optional[int] = None
        self._setup_ui()

        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._refresh)
        self._refresh_timer.start(500)

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        top = QHBoxLayout()
        self._summary_label = QLabel("Total: 0 | Errors: 0 | Load: -")
        top.addWidget(self._summary_label)
        top.addStretch()
        reset_btn = QPushButton("Reset")
        reset_btn.clicked.connect(self.reset)
        top.addWidget(reset_btn)
        layout.addLayout(top)

        self._tree = QTreeWidget()
        self._tree.setHeaderLabels(["ID", "Name", "Count", "Err", "Rate/s", "Cycle ms"])
        self._tree.setRootIsDecorated(False)
        header = self._tree.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        for col in range(2, 6):
            header.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        layout.addWidget(self._tree)

    # -------------------------------------------------------------- ingest

    def process_message(self, msg: CANMessage):
        """Account one message (called per decoded frame)."""
        entry = self._stats.get(msg.arbitration_id)
        if entry is None:
            entry = _IdStats()
            entry.is_extended = msg.is_extended_id
            self._stats[msg.arbitration_id] = entry

        if msg.dbc_message is not None:
            entry.name = msg.name

        now = time.monotonic()
        entry.times.append(now)
        entry.count += 1
        self._total += 1

        if msg.is_error_frame:
            entry.errors += 1
            self._error_total += 1

        # Cycle from message timestamps (monotonic per ID in both live and
        # playback domains), not from processing time. Also stamp the trace
        # column so it fills for playback too (CANCore only does live).
        if entry.last_ts is not None:
            dt = msg.timestamp - entry.last_ts
            if dt > 0:
                entry.cycle_sum += dt
                entry.cycle_n += 1
                msg.cycle_time = dt * 1000.0
        entry.last_ts = msg.timestamp

    def reset(self):
        self._stats.clear()
        self._total = 0
        self._error_total = 0
        self._tree.clear()
        self._summary_label.setText("Total: 0 | Errors: 0 | Load: -")

    # ------------------------------------------------------------- refresh

    def _refresh(self):
        now = time.monotonic()

        # Total rate over the sliding window
        rate_total = 0
        for entry in self._stats.values():
            while entry.times and now - entry.times[0] > _RATE_WINDOW_S:
                entry.times.popleft()
            rate_total += len(entry.times)

        self._summary_label.setText(
            f"Total: {self._total} | Errors: {self._error_total} | "
            f"Rate: {rate_total / _RATE_WINDOW_S:.0f} msg/s"
        )

        # Sync rows
        existing = {
            int(self._tree.topLevelItem(i).data(0, Qt.UserRole)): self._tree.topLevelItem(i)
            for i in range(self._tree.topLevelItemCount())
        }
        for can_id, entry in sorted(self._stats.items()):
            item = existing.get(can_id)
            if item is None:
                item = QTreeWidgetItem()
                item.setData(0, Qt.UserRole, can_id)
                id_text = (f"0x{can_id:08X}" if entry.is_extended
                           else f"0x{can_id:03X}")
                item.setText(0, id_text)
                for col in range(2, 6):
                    item.setTextAlignment(col, Qt.AlignRight | Qt.AlignVCenter)
                self._tree.addTopLevelItem(item)

            item.setText(1, entry.name or "-")
            item.setText(2, str(entry.count))
            item.setText(3, str(entry.errors) if entry.errors else "")
            rate = len(entry.times) / _RATE_WINDOW_S
            item.setText(4, f"{rate:.1f}")
            cycle = (entry.cycle_sum / entry.cycle_n * 1000.0
                     if entry.cycle_n else None)
            item.setText(5, f"{cycle:.1f}" if cycle is not None else "-")
            if entry.errors:
                item.setForeground(3, QBrush(QColor(255, 90, 90)))
