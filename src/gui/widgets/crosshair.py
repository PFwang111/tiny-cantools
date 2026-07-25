"""Crosshair cursor for pyqtgraph plot widgets.

A vertical + horizontal InfiniteLine pair following the mouse, with a
rate-limited callback delivering the cursor's X position in data
coordinates so the view can show per-signal value readouts.
"""

import logging
from typing import Callable, Optional

import pyqtgraph as pg
from PySide6.QtCore import Qt

logger = logging.getLogger(__name__)


class Crosshair:
    """Mouse-following crosshair attached to a pg.PlotWidget."""

    def __init__(self, plot_widget: pg.PlotWidget,
                 on_move: Optional[Callable[[float], None]] = None):
        self._plot_widget = plot_widget
        self._on_move = on_move

        pen = pg.mkPen(color=(200, 200, 200, 160), width=1, style=Qt.DashLine)
        self._vline = pg.InfiniteLine(angle=90, movable=False, pen=pen)
        self._hline = pg.InfiniteLine(angle=0, movable=False, pen=pen)
        self._vline.setZValue(100)
        self._hline.setZValue(100)

        plot_item = plot_widget.getPlotItem()
        plot_item.addItem(self._vline, ignoreBounds=True)
        plot_item.addItem(self._hline, ignoreBounds=True)

        self._proxy = pg.SignalProxy(
            plot_widget.scene().sigMouseMoved,
            rateLimit=60,
            slot=self._mouse_moved,
        )

    def _mouse_moved(self, evt):
        pos = evt[0]
        plot_item = self._plot_widget.getPlotItem()
        if not plot_item.sceneBoundingRect().contains(pos):
            return
        view_point = plot_item.vb.mapSceneToView(pos)
        x, y = view_point.x(), view_point.y()
        self._vline.setPos(x)
        self._hline.setPos(y)
        if self._on_move:
            self._on_move(x)

    def set_visible(self, visible: bool):
        self._vline.setVisible(visible)
        self._hline.setVisible(visible)

    def cursor_x(self) -> Optional[float]:
        return self._vline.value() if self._vline.isVisible() else None
