"""Playback timeline widget (PLY-004).

A thin bar under the trace showing the loaded log's time extent as a
message-density histogram, with a draggable region (LinearRegionItem)
that selects a time range — used to seek playback and frame the plot.
"""

import logging
from typing import List, Optional

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QWidget, QVBoxLayout

from ...core.message import CANMessage

logger = logging.getLogger(__name__)


class TimelineWidget(QWidget):
    """Message-density timeline with draggable time-range selection."""

    range_changed = Signal(float, float)  # selected (start, end) in seconds

    def __init__(self, parent=None):
        super().__init__(parent)
        self._t_min = 0.0
        self._t_max = 0.0
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 0, 4, 0)
        layout.setSpacing(0)

        self._plot = pg.PlotWidget()
        self._plot.setMenuEnabled(False)
        self._plot.setMouseEnabled(x=True, y=False)
        self._plot.hideAxis("left")
        self._plot.showGrid(x=True, alpha=0.2)
        self._plot.getAxis("bottom").setHeight(18)
        self.setMaximumHeight(56)
        self.setMinimumHeight(40)

        self._region = pg.LinearRegionItem(
            brush=pg.mkBrush(13, 90, 158, 60),
            pen=pg.mkPen(color=(80, 150, 220), width=1),
            movable=True,
        )
        self._region.sigRegionChangeFinished.connect(self._on_region_changed)
        self._region.setZValue(10)
        self._plot.addItem(self._region, ignoreBounds=True)

        layout.addWidget(self._plot)

    def set_messages(self, msgs: List[CANMessage]):
        """(Re)build the density histogram from loaded log messages."""
        if not msgs:
            return
        times = np.array([m.timestamp for m in msgs])
        self._t_min = float(times.min())
        self._t_max = float(times.max())

        # Remove old histogram items (keep the region item)
        for item in list(self._plot.items()):
            if isinstance(item, pg.BarGraphItem):
                self._plot.removeItem(item)

        bins = int(min(240, max(40, len(msgs) / 10)))
        if self._t_max > self._t_min:
            counts, edges = np.histogram(times, bins=bins)
            centers = (edges[:-1] + edges[1:]) / 2.0
            width = float(edges[1] - edges[0]) * 0.9
            hist = pg.BarGraphItem(
                x=centers, height=counts, width=width,
                brush=pg.mkBrush(100, 160, 255, 110),
                pen=None,
            )
            self._plot.addItem(hist, ignoreBounds=True)

        self._region.blockSignals(True)
        self._region.setRegion((self._t_min, self._t_max))
        self._region.setBounds((self._t_min, self._t_max))
        self._region.blockSignals(False)
        self._plot.setXRange(self._t_min, self._t_max, padding=0.02)
        self._plot.enableAutoRange(axis="y", enable=True)

    def set_region(self, start: float, end: float):
        """Set the selection programmatically (no signal emitted)."""
        self._region.blockSignals(True)
        self._region.setRegion((start, end))
        self._region.blockSignals(False)

    def region(self):
        return self._region.getRegion()

    def extent(self):
        """Full time extent of the loaded log."""
        return (self._t_min, self._t_max)

    def clear(self):
        for item in list(self._plot.items()):
            if isinstance(item, pg.BarGraphItem):
                self._plot.removeItem(item)
        self._t_min = self._t_max = 0.0

    def _on_region_changed(self):
        start, end = self._region.getRegion()
        self.range_changed.emit(float(start), float(end))
