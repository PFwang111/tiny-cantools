"""Dual measurement cursors for the Graphic view.

Two draggable vertical lines on the overlay plot; the view mirrors their
positions into lanes mode and renders Δt / per-signal Δy readouts.
"""

import logging
from typing import Callable, Optional, Tuple

import pyqtgraph as pg
from PySide6.QtCore import Qt

logger = logging.getLogger(__name__)


class MeasureCursors:
    """A pair of draggable measurement lines attached to a PlotWidget."""

    def __init__(self, plot_widget: pg.PlotWidget,
                 on_change: Optional[Callable[[], None]] = None):
        self._plot_widget = plot_widget
        self._on_change = on_change
        self._enabled = False

        pen1 = pg.mkPen(color=(255, 200, 60, 220), width=1, style=Qt.DashLine)
        pen2 = pg.mkPen(color=(60, 220, 255, 220), width=1, style=Qt.DashLine)
        self._line1 = pg.InfiniteLine(angle=90, movable=True, pen=pen1)
        self._line2 = pg.InfiniteLine(angle=90, movable=True, pen=pen2)
        for line in (self._line1, self._line2):
            line.setZValue(110)
            line.setVisible(False)
            line.sigPositionChanged.connect(self._notify)
            plot_widget.getPlotItem().addItem(line, ignoreBounds=True)

    def set_enabled(self, enabled: bool):
        self._enabled = enabled
        if enabled:
            # Place at 1/3 and 2/3 of the current view range
            x_range = self._plot_widget.getViewBox().viewRange()[0]
            span = x_range[1] - x_range[0]
            if span <= 0:
                span = 1.0
            self._line1.setValue(x_range[0] + span / 3.0)
            self._line2.setValue(x_range[0] + span * 2.0 / 3.0)
        self._line1.setVisible(enabled)
        self._line2.setVisible(enabled)
        if enabled:
            self._notify()

    def positions(self) -> Tuple[float, float]:
        """Cursor positions sorted ascending."""
        x1, x2 = self._line1.value(), self._line2.value()
        return (min(x1, x2), max(x1, x2))

    def set_positions(self, x1: float, x2: float):
        self._line1.blockSignals(True)
        self._line2.blockSignals(True)
        self._line1.setValue(x1)
        self._line2.setValue(x2)
        self._line1.blockSignals(False)
        self._line2.blockSignals(False)

    @property
    def enabled(self) -> bool:
        return self._enabled

    def _notify(self, *args):
        if self._enabled and self._on_change:
            self._on_change()
