"""Graphic View for CANalyzer - real-time signal plotting using PyQtGraph."""

import logging
from typing import Dict, List, Optional, Tuple
from collections import deque

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton,
    QLabel, QComboBox, QSpinBox, QTreeWidget, QTreeWidgetItem,
    QSplitter, QMessageBox, QLineEdit, QMenu
)

from ..core.message import CANMessage, SignalValue

logger = logging.getLogger(__name__)

# PyQtGraph configuration
pg.setConfigOptions(antialias=True, useOpenGL=False)


class SignalPlotItem:
    """Represents a plotted signal with its data and plot item."""

    def __init__(self, name: str, unit: str = "", color=None, max_points: int = 10000):
        self.name = name
        self.unit = unit
        self.max_points = max_points
        self.timestamps = deque(maxlen=max_points)
        self.values = deque(maxlen=max_points)
        self.color = color or pg.intColor(hash(name) % 100, 100)
        self.plot_data_item = None
        self.visible = True

    def add_point(self, timestamp: float, value: float):
        self.timestamps.append(timestamp)
        self.values.append(value)

    def clear(self):
        self.timestamps.clear()
        self.values.clear()

    def get_data(self) -> Tuple[np.ndarray, np.ndarray]:
        if not self.timestamps:
            return np.array([]), np.array([])
        return np.array(self.timestamps), np.array(self.values)


class GraphicView(QWidget):
    """Graphic view for plotting signal values over time."""

    signal_added = Signal(str)     # signal full name added
    signal_removed = Signal(str)   # signal full name removed

    def __init__(self, parent=None):
        super().__init__(parent)
        self._plots: Dict[str, SignalPlotItem] = {}
        self._paused = False
        self._follow_mode = True
        self._time_window = 10.0  # seconds to display
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        # Toolbar
        toolbar = QHBoxLayout()
        toolbar.setSpacing(4)

        self._pause_btn = QPushButton("⏸ Pause")
        self._pause_btn.setCheckable(True)
        self._pause_btn.toggled.connect(self._on_pause_toggle)
        toolbar.addWidget(self._pause_btn)

        self._clear_btn = QPushButton("🗑 Clear")
        self._clear_btn.clicked.connect(self._clear_all)
        toolbar.addWidget(self._clear_btn)

        self._follow_btn = QPushButton("📍 Follow")
        self._follow_btn.setCheckable(True)
        self._follow_btn.setChecked(True)
        self._follow_btn.toggled.connect(self._on_follow_toggle)
        toolbar.addWidget(self._follow_btn)

        toolbar.addWidget(QLabel("Window:"))
        self._window_spin = QSpinBox()
        self._window_spin.setRange(1, 300)
        self._window_spin.setValue(10)
        self._window_spin.setSuffix(" s")
        self._window_spin.valueChanged.connect(self._on_window_changed)
        toolbar.addWidget(self._window_spin)

        toolbar.addStretch()

        self._signal_count_label = QLabel("Signals: 0")
        toolbar.addWidget(self._signal_count_label)

        layout.addLayout(toolbar)

        # Plot widget
        self._plot_widget = pg.PlotWidget()
        self._plot_widget.setLabel('left', 'Value')
        self._plot_widget.setLabel('bottom', 'Time', 's')
        self._plot_widget.showGrid(x=True, y=True, alpha=0.3)
        self._plot_widget.setMenuEnabled(False)
        self._plot_widget.setMouseEnabled(x=True, y=True)
        self._plot_widget.enableAutoRange(axis='x', enable=False)
        self._plot_widget.enableAutoRange(axis='y', enable=True)
        self._plot_widget.setLimits(xMin=0)

        layout.addWidget(self._plot_widget)

        # Update timer
        self._update_timer = QTimer(self)
        self._update_timer.timeout.connect(self._update_plot)
        self._update_timer.start(50)  # 20 Hz update rate

    def add_signal(self, signal_name: str, unit: str = "", color=None):
        """Add a signal to plot."""
        if signal_name in self._plots:
            return False

        plot_item = SignalPlotItem(signal_name, unit, color)
        plot_item.plot_data_item = self._plot_widget.plot(
            pen=pg.mkPen(color=plot_item.color, width=2),
            name=f"{signal_name} ({unit})" if unit else signal_name
        )
        self._plots[signal_name] = plot_item
        self._update_signal_count()
        self.signal_added.emit(signal_name)
        logger.info(f"Added signal to plot: {signal_name}")
        return True

    def remove_signal(self, signal_name: str):
        """Remove a signal from plot."""
        if signal_name not in self._plots:
            return False

        plot_item = self._plots.pop(signal_name)
        if plot_item.plot_data_item:
            self._plot_widget.removeItem(plot_item.plot_data_item)
        self._update_signal_count()
        self.signal_removed.emit(signal_name)
        return True

    def update_signal(self, signal_name: str, timestamp: float, value: float):
        """Update a signal data point."""
        if self._paused or signal_name not in self._plots:
            return

        self._plots[signal_name].add_point(timestamp, value)

    def process_messages(self, msgs: list):
        """Process multiple CAN messages in a batch (much faster than process_message)."""
        if self._paused or not msgs:
            return
        for msg in msgs:
            for sig_name, sig_value in msg.signals.items():
                full_name = f"{msg.name}.{sig_name}"
                if full_name in self._plots:
                    self._plots[full_name].add_point(msg.timestamp, sig_value.physical_value)
                elif sig_name in self._plots:
                    self._plots[sig_name].add_point(msg.timestamp, sig_value.physical_value)

    def process_message(self, msg: CANMessage):
        """Process a single CAN message and update all matching signals."""
        if self._paused:
            return

        for sig_name, sig_value in msg.signals.items():
            full_name = f"{msg.name}.{sig_name}"
            if full_name in self._plots:
                self._plots[full_name].add_point(msg.timestamp, sig_value.physical_value)
            elif sig_name in self._plots:
                self._plots[sig_name].add_point(msg.timestamp, sig_value.physical_value)

    def clear_signal(self, signal_name: str):
        """Clear a signal's data."""
        if signal_name in self._plots:
            self._plots[signal_name].clear()

    def _clear_all(self):
        """Clear all plotted signals."""
        for plot_item in self._plots.values():
            plot_item.clear()
        self._plot_widget.clear()
        # Recreate plot items
        for plot_item in self._plots.values():
            plot_item.plot_data_item = self._plot_widget.plot(
                pen=pg.mkPen(color=plot_item.color, width=2),
                name=f"{plot_item.name} ({plot_item.unit})" if plot_item.unit else plot_item.name
            )

    def _update_plot(self):
        """Update plot display."""
        if not self._plots:
            return

        # Find time range
        all_timestamps = []
        for plot_item in self._plots.values():
            if plot_item.timestamps:
                all_timestamps.extend(plot_item.timestamps)

        if not all_timestamps:
            return

        max_time = max(all_timestamps)
        min_time = max(0, max_time - self._time_window)

        # Update each plot
        for plot_item in self._plots.values():
            if not plot_item.timestamps:
                continue

            t, v = plot_item.get_data()
            # Filter to time window
            mask = t >= min_time
            if mask.any():
                plot_item.plot_data_item.setData(t[mask], v[mask])

        # Update X axis range
        if self._follow_mode:
            self._plot_widget.setXRange(min_time, max_time + 0.5, padding=0)

    def _update_signal_count(self):
        self._signal_count_label.setText(f"Signals: {len(self._plots)}")

    def _on_pause_toggle(self, checked: bool):
        self._paused = checked
        self._pause_btn.setText("▶ Resume" if checked else "⏸ Pause")

    def _on_follow_toggle(self, checked: bool):
        self._follow_mode = checked

    def _on_window_changed(self, value: int):
        self._time_window = float(value)

    def get_plotted_signals(self) -> List[str]:
        return list(self._plots.keys())

    def set_paused(self, paused: bool):
        self._paused = paused
        self._pause_btn.setChecked(paused)

    @property
    def is_paused(self) -> bool:
        return self._paused
