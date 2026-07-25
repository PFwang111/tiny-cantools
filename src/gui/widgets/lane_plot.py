"""Stacked-lane plot widget for the Graphic view (CANoe-style lanes).

One pg.PlotItem per signal, stacked vertically with linked X axes. Each
lane auto-scales its own Y axis and shows the signal name + unit as the
left axis label. Discrete/enum signals can use an EnumAxisItem rendering
value-table strings on the Y axis.
"""

import logging
from typing import Dict, List, Optional

import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor

logger = logging.getLogger(__name__)

MIN_LANE_HEIGHT = 80


def apply_curve_opts(curve):
    """Apply performance options to a PlotDataItem.

    Peak downsampling preserves spikes (right for CAN signals); clipToView
    avoids rendering offscreen points. Uses explicit setters — passing these
    as plot() kwargs is unreliable across pyqtgraph versions.
    """
    curve.setClipToView(True)
    curve.setDownsampling(auto=True, method="peak")


class EnumAxisItem(pg.AxisItem):
    """Left axis that renders enum value-table strings for integer ticks."""

    def __init__(self, labels: Dict[int, str], *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._labels = labels or {}

    def tickStrings(self, values, scale, spacing):
        strings = []
        for v in values:
            if float(v).is_integer() and int(v) in self._labels:
                strings.append(str(self._labels[int(v)]))
            else:
                strings.append("")
        return strings


class LanePlotWidget(pg.GraphicsLayoutWidget):
    """Vertically stacked per-signal lanes with linked X axis."""

    def __init__(self, time_axis_factory=None, parent=None):
        """
        time_axis_factory: callable() -> pg.AxisItem for the bottom axis of
        each lane (only the last lane's bottom axis stays visible).
        """
        super().__init__(parent)
        self._time_axis_factory = time_axis_factory
        self._lanes: Dict[str, dict] = {}   # name -> {plot, curve, vline, m1, m2}
        self._order: List[str] = []
        self._measure_visible = False
        self.ci.layout.setContentsMargins(0, 0, 0, 0)
        self.ci.layout.setSpacing(0)

    # ------------------------------------------------------------- lanes

    def add_signal(self, item, time_axis_configure=None) -> pg.PlotDataItem:
        """Add a lane for a SignalPlotItem-like object.

        Expects attributes: name, unit, color, is_discrete, enum_labels.
        Returns the lane's curve (PlotDataItem).
        """
        name = item.name
        if name in self._lanes:
            return self._lanes[name]["curve"]

        axis_items = {}
        if getattr(item, "enum_labels", None):
            axis_items["left"] = EnumAxisItem(item.enum_labels, orientation="left")
        if self._time_axis_factory is not None:
            axis_items["bottom"] = self._time_axis_factory()

        plot = self.addPlot(row=len(self._order), col=0,
                            axisItems=axis_items or None)
        plot.showGrid(x=True, y=True, alpha=0.3)
        # Lane name as small vertical left-axis label (fits ~80 px lanes)
        short_name = name.rsplit(".", 1)[-1]
        plot.setLabel("left", short_name, units=item.unit or None,
                      **{"font-size": "8pt"})
        plot.setMenuEnabled(False)
        plot.setMouseEnabled(x=True, y=True)
        plot.enableAutoRange(axis="x", enable=False)
        plot.enableAutoRange(axis="y", enable=False)  # managed by set_y_range
        plot.setLimits(xMin=0)
        plot.setYRange(0.0, 1.0, padding=0.05)
        # CAN tools show raw values, not 2/4/6 (x10^3) style
        plot.getAxis("left").enableAutoSIPrefix(False)

        if self._order:
            plot.setXLink(self._lanes[self._order[0]]["plot"])

        plot_kwargs = {"pen": pg.mkPen(color=item.color, width=2)}
        if item.is_discrete:
            plot_kwargs["stepMode"] = "right"
        curve = plot.plot(**plot_kwargs)
        apply_curve_opts(curve)

        # Crosshair line for this lane (coordinated by set_cursor_x)
        vline = pg.InfiniteLine(angle=90, movable=False,
                                pen=pg.mkPen(color=(200, 200, 200, 160),
                                             width=1, style=Qt.DashLine))
        vline.setZValue(100)
        vline.setVisible(False)
        plot.addItem(vline, ignoreBounds=True)

        # Measurement line pair for this lane (mirrored from overlay cursors)
        m1 = pg.InfiniteLine(angle=90, movable=False,
                             pen=pg.mkPen(color=(255, 200, 60, 220),
                                          width=1, style=Qt.DashLine))
        m2 = pg.InfiniteLine(angle=90, movable=False,
                             pen=pg.mkPen(color=(60, 220, 255, 220),
                                          width=1, style=Qt.DashLine))
        for line in (m1, m2):
            line.setZValue(110)
            line.setVisible(self._measure_visible)
            plot.addItem(line, ignoreBounds=True)

        self._lanes[name] = {"plot": plot, "curve": curve, "vline": vline,
                             "m1": m1, "m2": m2}
        self._order.append(name)
        self._relayout()
        return curve

    def remove_signal(self, name: str):
        lane = self._lanes.pop(name, None)
        if lane is None:
            return
        self._order.remove(name)
        self.removeItem(lane["plot"])
        self._relayout()

    def clear(self):
        for name in list(self._order):
            self.remove_signal(name)

    def _relayout(self):
        """Re-stack lanes into rows; only the last lane shows the X axis."""
        for row, name in enumerate(self._order):
            lane = self._lanes[name]
            plot = lane["plot"]
            # Move plot to its row (removeItem + re-add at grid position)
            self.ci.removeItem(plot)
            self.ci.addItem(plot, row, 0)
            if row == len(self._order) - 1:
                plot.showAxis("bottom")
            else:
                plot.hideAxis("bottom")
        n = max(1, len(self._order))
        self.setMinimumHeight(n * MIN_LANE_HEIGHT)

    # ------------------------------------------------------------ curves

    def curve(self, name: str) -> Optional[pg.PlotDataItem]:
        lane = self._lanes.get(name)
        return lane["curve"] if lane else None

    def add_shadow(self, name: str, color: QColor) -> Optional[pg.PlotDataItem]:
        """Add a dimmed playback-overlay curve to an existing lane."""
        lane = self._lanes.get(name)
        if lane is None:
            return None
        if lane.get("shadow") is not None:
            return lane["shadow"]
        pen_color = QColor(color)
        pen_color.setAlpha(110)
        shadow = lane["plot"].plot(pen=pg.mkPen(pen_color, width=1))
        apply_curve_opts(shadow)
        lane["shadow"] = shadow
        return shadow

    def shadow(self, name: str) -> Optional[pg.PlotDataItem]:
        lane = self._lanes.get(name)
        return lane.get("shadow") if lane else None

    def set_pen(self, name: str, color: QColor):
        lane = self._lanes.get(name)
        if lane:
            lane["curve"].setPen(pg.mkPen(color=color, width=2))

    def set_y_range(self, name: str, y_min: float, y_max: float):
        lane = self._lanes.get(name)
        if lane:
            lane["plot"].setYRange(y_min, y_max, padding=0.05)

    def set_visible(self, name: str, visible: bool):
        lane = self._lanes.get(name)
        if lane:
            lane["curve"].setVisible(visible)

    # ---------------------------------------------------------------- view

    def first_view_box(self):
        if not self._order:
            return None
        return self._lanes[self._order[0]]["plot"].getViewBox()

    def set_x_range(self, minimum: float, maximum: float):
        vb = self.first_view_box()
        if vb is not None:
            vb.setXRange(minimum, maximum, padding=0)

    def set_mouse_mode(self, mode):
        for lane in self._lanes.values():
            lane["plot"].getViewBox().setMouseMode(mode)

    def bottom_axes(self) -> List[pg.AxisItem]:
        return [self._lanes[n]["plot"].getAxis("bottom") for n in self._order]

    # ----------------------------------------------------------- crosshair

    def set_cursor_x(self, x: Optional[float]):
        """Move all lane crosshair lines together (or hide them)."""
        for lane in self._lanes.values():
            vline = lane["vline"]
            if x is None:
                vline.setVisible(False)
            else:
                vline.setVisible(True)
                vline.setPos(x)

    # --------------------------------------------------------- measurement

    def set_measure_visible(self, visible: bool):
        self._measure_visible = visible
        for lane in self._lanes.values():
            lane["m1"].setVisible(visible)
            lane["m2"].setVisible(visible)

    def set_measure_positions(self, x1: float, x2: float):
        """Mirror the overlay measurement cursors across all lanes."""
        for lane in self._lanes.values():
            lane["m1"].setPos(x1)
            lane["m2"].setPos(x2)
