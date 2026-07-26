"""Log signal analyzer panel: pick signals from a loaded log, visually.

When a playback log is loaded, a background worker samples its messages
(strided sampling capped at ~100k frames so even 2M-frame logs analyze
in seconds) and lists every signal actually present: frame count
(estimated), min/max, unit and a sparkline preview. Double-click or
batch-plot selected rows to add them to the Graphic view.
"""

import logging
import threading
from typing import Dict, List, Optional

from PySide6.QtCore import Qt, QTimer, Signal, QObject
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QTreeWidget,
    QTreeWidgetItem, QHeaderView, QLabel, QProgressBar, QLineEdit
)

from .widgets.sparkline import SparklineDelegate

logger = logging.getLogger(__name__)

COL_SIGNAL = 0
COL_MSG = 1
COL_ID = 2
COL_FRAMES = 3
COL_MIN = 4
COL_MAX = 5
COL_UNIT = 6
COL_TREND = 7

_MAX_SAMPLES = 100_000
_SPARK_POINTS = 150


class _SigStats:
    __slots__ = ("msg", "can_id", "is_extended", "unit", "samples",
                 "min", "max", "values")

    def __init__(self, msg_name, can_id, is_extended, unit):
        self.msg = msg_name
        self.can_id = can_id
        self.is_extended = is_extended
        self.unit = unit
        self.samples = 0
        self.min: Optional[float] = None
        self.max: Optional[float] = None
        self.values: List[float] = []

    def add(self, value: float):
        self.samples += 1
        if self.min is None or value < self.min:
            self.min = value
        if self.max is None or value > self.max:
            self.max = value
        if len(self.values) < _SPARK_POINTS:
            self.values.append(value)


class _AnalyzerSignals(QObject):
    progress = Signal(int)            # 0..100
    finished = Signal(dict, int)      # {full_name: _SigStats}, stride
    cancelled = Signal()


class LogAnalyzer(threading.Thread):
    """Background strided-sampling analyzer for a loaded log."""

    def __init__(self, messages: list, dbc_manager):
        super().__init__(daemon=True)
        self._messages = messages
        self._dbc = dbc_manager
        self._cancel = threading.Event()
        self.signals_qt = _AnalyzerSignals()

    def cancel(self):
        self._cancel.set()

    def run(self):
        total = len(self._messages)
        if total == 0:
            self.signals_qt.finished.emit({}, 1)
            return
        stride = max(1, total // _MAX_SAMPLES)
        stats: Dict[str, _SigStats] = {}

        for i in range(0, total, stride):
            if self._cancel.is_set():
                self.signals_qt.cancelled.emit()
                return
            msg = self._messages[i]
            decoded = self._dbc.decode_message(msg.arbitration_id, msg.data)
            if not decoded:
                continue
            msg_name = msg.name if msg.dbc_message else \
                (self._dbc.get_message_by_id(msg.arbitration_id).name
                 if self._dbc.get_message_by_id(msg.arbitration_id) else "Unknown")
            for sig_name, sig_value in decoded.items():
                full = f"{msg_name}.{sig_name}"
                entry = stats.get(full)
                if entry is None:
                    entry = _SigStats(msg_name, msg.arbitration_id,
                                      msg.is_extended_id, sig_value.unit)
                    stats[full] = entry
                entry.add(sig_value.physical_value)
            if i % (stride * 200) == 0:
                self.signals_qt.progress.emit(min(99, int(i / total * 100)))

        self.signals_qt.finished.emit(stats, stride)


class LogSignalsPanel(QWidget):
    """Dockable panel listing signals present in the loaded playback log."""

    plot_requested = Signal(list)       # list of "Msg.Signal" full names
    reanalyze_requested = Signal()      # user clicked Analyze Log

    def __init__(self, parent=None):
        super().__init__(parent)
        self._analyzer: Optional[LogAnalyzer] = None
        self._stats: Dict[str, _SigStats] = {}
        self._stride = 1
        self._setup_ui()
        self._set_idle("Load a playback log to analyze its signals")

    # ------------------------------------------------------------------ UI

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        toolbar = QHBoxLayout()
        self._analyze_btn = QPushButton("Analyze Log")
        self._analyze_btn.clicked.connect(self._on_analyze_clicked)
        toolbar.addWidget(self._analyze_btn)
        self._cancel_btn = QPushButton("Cancel")
        self._cancel_btn.setEnabled(False)
        self._cancel_btn.clicked.connect(self._on_cancel)
        toolbar.addWidget(self._cancel_btn)
        self._progress = QProgressBar()
        self._progress.setMaximumWidth(150)
        self._progress.setVisible(False)
        toolbar.addWidget(self._progress)
        toolbar.addStretch()
        self._plot_btn = QPushButton("Plot Selected")
        self._plot_btn.clicked.connect(self._on_plot_selected)
        toolbar.addWidget(self._plot_btn)
        layout.addLayout(toolbar)

        self._filter = QLineEdit()
        self._filter.setPlaceholderText("Filter signals...")
        self._filter.setClearButtonEnabled(True)
        self._filter.textChanged.connect(self._apply_filter)
        layout.addWidget(self._filter)

        self._tree = QTreeWidget()
        self._tree.setHeaderLabels(
            ["Signal", "Message", "ID", "Frames", "Min", "Max", "Unit", "Trend"]
        )
        self._tree.setRootIsDecorated(False)
        self._tree.setSelectionMode(QTreeWidget.ExtendedSelection)
        self._tree.setSortingEnabled(True)
        self._tree.itemDoubleClicked.connect(self._on_double_click)
        header = self._tree.header()
        header.setSectionResizeMode(COL_SIGNAL, QHeaderView.Stretch)
        for col in (COL_MSG, COL_ID, COL_FRAMES, COL_MIN, COL_MAX, COL_UNIT):
            header.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(COL_TREND, QHeaderView.Interactive)
        self._tree.setColumnWidth(COL_TREND, 130)
        self._tree.setItemDelegateForColumn(COL_TREND, SparklineDelegate(self._tree))
        layout.addWidget(self._tree)

        self._status = QLabel("")
        self._status.setStyleSheet("color: #888;")
        layout.addWidget(self._status)

    def _set_idle(self, text: str):
        self._status.setText(text)

    # ------------------------------------------------------------- analysis

    def analyze(self, messages: list, dbc_manager):
        """Start (or restart) background analysis of a loaded log."""
        self._on_cancel()
        if not messages:
            self._set_idle("No messages in the loaded log")
            return
        self._analyzer = LogAnalyzer(messages, dbc_manager)
        self._analyzer.signals_qt.progress.connect(self._on_progress)
        self._analyzer.signals_qt.finished.connect(self._on_finished)
        self._analyzer.signals_qt.cancelled.connect(self._on_cancelled)
        self._analyzer.start()

        self._analyze_btn.setEnabled(False)
        self._cancel_btn.setEnabled(True)
        self._progress.setVisible(True)
        self._progress.setValue(0)
        self._set_idle(f"Analyzing {len(messages)} frames...")

    def _on_analyze_clicked(self):
        """Manual re-analyze: MainWindow supplies the current log messages."""
        self.reanalyze_requested.emit()

    def _on_cancel(self):
        if self._analyzer and self._analyzer.is_alive():
            self._analyzer.cancel()

    def _on_progress(self, pct: int):
        self._progress.setValue(pct)

    def _on_finished(self, stats: dict, stride: int):
        self._stats = stats
        self._stride = stride
        self._progress.setValue(100)
        self._progress.setVisible(False)
        self._analyze_btn.setEnabled(True)
        self._cancel_btn.setEnabled(False)
        self._populate()
        est = "" if stride == 1 else f" (sampled 1/{stride}, counts estimated)"
        self._set_idle(f"{len(stats)} signals found{est} — double-click to plot")

    def _on_cancelled(self):
        self._progress.setVisible(False)
        self._analyze_btn.setEnabled(True)
        self._cancel_btn.setEnabled(False)
        self._set_idle("Analysis cancelled")

    # --------------------------------------------------------------- table

    def _populate(self):
        self._tree.setSortingEnabled(False)
        self._tree.clear()
        for full_name, entry in sorted(self._stats.items()):
            item = QTreeWidgetItem()
            item.setData(COL_SIGNAL, Qt.UserRole, full_name)
            item.setText(COL_SIGNAL, full_name.rsplit(".", 1)[-1])
            item.setToolTip(COL_SIGNAL, full_name)
            item.setText(COL_MSG, entry.msg)
            id_text = (f"0x{entry.can_id:08X}" if entry.is_extended
                       else f"0x{entry.can_id:03X}")
            item.setText(COL_ID, id_text)
            frames = entry.samples * self._stride
            item.setText(COL_FRAMES, f"~{frames}" if self._stride > 1 else str(frames))
            item.setText(COL_MIN, self._fmt(entry.min))
            item.setText(COL_MAX, self._fmt(entry.max))
            item.setText(COL_UNIT, entry.unit)
            for col in (COL_FRAMES, COL_MIN, COL_MAX):
                item.setTextAlignment(col, Qt.AlignRight | Qt.AlignVCenter)
            item.setData(COL_TREND, Qt.UserRole, list(entry.values))
            self._tree.addTopLevelItem(item)
        self._tree.setSortingEnabled(True)

    @staticmethod
    def _fmt(v) -> str:
        if v is None:
            return "-"
        if abs(v) >= 1000:
            return f"{v:,.0f}"
        if abs(v) >= 100:
            return f"{v:.0f}"
        if abs(v) >= 10:
            return f"{v:.1f}"
        return f"{v:.2f}"

    def _apply_filter(self, text: str):
        text = text.strip().lower()
        for i in range(self._tree.topLevelItemCount()):
            item = self._tree.topLevelItem(i)
            full = str(item.data(COL_SIGNAL, Qt.UserRole)).lower()
            item.setHidden(bool(text) and text not in full)

    # --------------------------------------------------------------- plot

    def _selected_full_names(self) -> List[str]:
        names = []
        for item in self._tree.selectedItems():
            full = item.data(COL_SIGNAL, Qt.UserRole)
            if full:
                names.append(full)
        return names

    def _on_plot_selected(self):
        names = self._selected_full_names()
        if names:
            self.plot_requested.emit(names)

    def _on_double_click(self, item: QTreeWidgetItem, column: int):
        full = item.data(COL_SIGNAL, Qt.UserRole)
        if full:
            self.plot_requested.emit([full])

    def has_log(self) -> bool:
        return bool(self._stats)
