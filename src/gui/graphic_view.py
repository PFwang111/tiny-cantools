"""Graphic View for CANalyzer - real-time signal plotting using PyQtGraph.

CANoe-style features:
- Signal management sidebar (visibility / colors / min-max-current readout)
- Deterministic color palette
- Crosshair with per-signal value readout
- Step rendering for discrete (bool/enum) signals
- Relative / absolute time base, fit-all, rectangle zoom
- Drag & drop of signals from the DBC browser
"""

import json
import logging
from datetime import datetime
from typing import Dict, List, Optional, Tuple
from collections import deque

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, QTimer, Signal, QEvent, QObject
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton,
    QLabel, QComboBox, QSpinBox, QSplitter, QStackedWidget, QScrollArea
)

from ..core.message import CANMessage
from .dbc_browser import SIGNALS_MIME_TYPE
from .widgets.plot_sidebar import PlotSidebar
from .widgets.crosshair import Crosshair
from .widgets.lane_plot import LanePlotWidget, apply_curve_opts
from .widgets.measure_cursors import MeasureCursors
from .widgets.plot_workspace import PlotWorkspace

logger = logging.getLogger(__name__)

# Deterministic 12-color palette (stable across runs, unlike hash()).
_PALETTE: List[QColor] = [pg.intColor(i, hues=12) for i in range(12)]

_EPOCH_THRESHOLD = 1e6  # timestamps above this are treated as wall-clock epoch


class _TimeAxis(pg.AxisItem):
    """Bottom axis supporting relative-seconds and absolute wall-clock modes.

    Plot data is always stored in seconds relative to the view's time base;
    in absolute mode tick labels are rendered as wall clock via epoch_base.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.mode = "relative"
        self.epoch_base: Optional[float] = None

    def configure(self, mode: str, epoch_base: Optional[float]):
        self.mode = mode
        self.epoch_base = epoch_base
        self.picture = None  # drop cached tick rendering
        self.update()

    def tickStrings(self, values, scale, spacing):
        if self.mode == "absolute" and self.epoch_base:
            strings = []
            for v in values:
                try:
                    dt = datetime.fromtimestamp(self.epoch_base + v)
                    strings.append(dt.strftime("%H:%M:%S"))
                except (OverflowError, OSError, ValueError):
                    strings.append("")
            return strings
        return super().tickStrings(values, scale, spacing)


class SignalPlotItem:
    """Represents a plotted signal with its data and plot item."""

    def __init__(self, name: str, unit: str = "", color: Optional[QColor] = None,
                 is_discrete: bool = False, y_min: Optional[float] = None,
                 y_max: Optional[float] = None, enum_labels: Optional[dict] = None,
                 max_points: int = 10000):
        self.name = name
        self.unit = unit
        self.max_points = max_points
        self.timestamps = deque(maxlen=max_points)
        self.values = deque(maxlen=max_points)
        # Playback overlay buffers (PLY-006): same signal, shadow source.
        # Timestamps are stored as-is (playback logs are 0-based), so the
        # shadow aligns with live data on the shared "seconds since start" axis.
        self.pb_timestamps = deque(maxlen=max_points)
        self.pb_values = deque(maxlen=max_points)
        self.color = color or _PALETTE[0]
        self.is_discrete = is_discrete
        self.y_min = y_min
        self.y_max = y_max
        self.enum_labels = enum_labels
        self.plot_data_item = None   # curve in overlay mode
        self.lane_curve = None       # curve in lanes mode
        self.shadow_curve = None     # playback shadow, overlay mode
        self.lane_shadow = None      # playback shadow, lanes mode
        self.tile_curve = None       # curve in free-workspace tile
        self.tile_id: Optional[int] = None  # owning tile (single-tile rule)
        self.visible = True
        # Running stats (cheap scalar updates on add_point)
        self.current: Optional[float] = None
        self.run_min: Optional[float] = None
        self.run_max: Optional[float] = None

    def add_point(self, timestamp: float, value: float):
        self.timestamps.append(timestamp)
        self.values.append(value)
        self.current = value
        if self.run_min is None or value < self.run_min:
            self.run_min = value
        if self.run_max is None or value > self.run_max:
            self.run_max = value

    def add_pb_point(self, timestamp: float, value: float):
        self.pb_timestamps.append(timestamp)
        self.pb_values.append(value)

    def clear(self):
        self.timestamps.clear()
        self.values.clear()
        self.pb_timestamps.clear()
        self.pb_values.clear()
        self.current = None
        self.run_min = None
        self.run_max = None

    def clear_playback(self):
        self.pb_timestamps.clear()
        self.pb_values.clear()

    def get_data(self) -> Tuple[np.ndarray, np.ndarray]:
        if not self.timestamps:
            return np.array([]), np.array([])
        return np.array(self.timestamps), np.array(self.values)

    def get_pb_data(self) -> Tuple[np.ndarray, np.ndarray]:
        if not self.pb_timestamps:
            return np.array([]), np.array([])
        return np.array(self.pb_timestamps), np.array(self.pb_values)

    def value_at(self, timestamp: float) -> Optional[float]:
        """Value at (nearest sample before) the given timestamp."""
        if not self.timestamps:
            return None
        t = np.asarray(self.timestamps)
        idx = int(np.searchsorted(t, timestamp, side="right")) - 1
        if idx < 0:
            return None
        return self.values[idx]


class _PlotDragFilter(QObject):
    """Forwards DBC-signal drag&drop events from the plot widget to the view."""

    def __init__(self, view: "GraphicView"):
        super().__init__(view)
        self._view = view

    def eventFilter(self, obj, event):
        event_type = event.type()
        if event_type in (QEvent.DragEnter, QEvent.DragMove):
            if event.mimeData().hasFormat(SIGNALS_MIME_TYPE):
                event.acceptProposedAction()
                return True
        elif event_type == QEvent.Drop:
            if event.mimeData().hasFormat(SIGNALS_MIME_TYPE):
                self._view.handle_mime_drop(event.mimeData())
                event.acceptProposedAction()
                return True
        return False


class GraphicView(QWidget):
    """Graphic view for plotting signal values over time."""

    signal_added = Signal(str)     # signal full name added
    signal_removed = Signal(str)   # signal full name removed
    signals_dropped = Signal(list)  # list of {"db", "msg", "signal"} dicts
    tile_assign_requested = Signal(int, list)  # tile_id, [{db,msg,signal}]

    def __init__(self, parent=None):
        super().__init__(parent)
        self._plots: Dict[str, SignalPlotItem] = {}
        self._color_pool: List[int] = list(range(len(_PALETTE)))
        self._paused = False
        self._follow_mode = True
        self._time_window = 10.0  # seconds to display
        self._setting_range = False  # guard for follow auto-disable
        self._t0: Optional[float] = None        # plot-relative time base
        self._epoch_base: Optional[float] = None  # wall-clock base for absolute mode
        self._last_timestamp: Optional[float] = None
        self._stats_tick = False
        self._last_readout = 0.0
        self._measure: Optional[MeasureCursors] = None
        self._overlay_active = False  # True while playback overlays live data
        self._pending_workspace: list = []
        self._setup_ui()

    # ------------------------------------------------------------------ UI

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        # Toolbar
        toolbar = QHBoxLayout()
        toolbar.setSpacing(4)

        self._pause_btn = QPushButton("Pause")
        self._pause_btn.setToolTip("Pause data acquisition")
        self._pause_btn.setCheckable(True)
        self._pause_btn.toggled.connect(self._on_pause_toggle)
        toolbar.addWidget(self._pause_btn)

        self._clear_btn = QPushButton("Clear")
        self._clear_btn.setToolTip("Clear all plotted data")
        self._clear_btn.clicked.connect(self.clear_data)
        toolbar.addWidget(self._clear_btn)

        self._follow_btn = QPushButton("Follow")
        self._follow_btn.setToolTip("Follow latest data (auto-scroll)")
        self._follow_btn.setCheckable(True)
        self._follow_btn.setChecked(True)
        self._follow_btn.toggled.connect(self._on_follow_toggle)
        toolbar.addWidget(self._follow_btn)

        self._zoom_btn = QPushButton("Zoom")
        self._zoom_btn.setCheckable(True)
        self._zoom_btn.setToolTip("Drag a rectangle to zoom (uncheck to pan)")
        self._zoom_btn.toggled.connect(self._on_zoom_toggle)
        toolbar.addWidget(self._zoom_btn)

        self._measure_btn = QPushButton("Meas")
        self._measure_btn.setCheckable(True)
        self._measure_btn.setToolTip("Dual measurement cursors (Δt / Δy)")
        self._measure_btn.toggled.connect(self._on_measure_toggle)
        toolbar.addWidget(self._measure_btn)

        self._fit_btn = QPushButton("Fit")
        self._fit_btn.setToolTip("Fit all data into view")
        self._fit_btn.clicked.connect(self._on_fit_all)
        toolbar.addWidget(self._fit_btn)

        self._lanes_btn = QPushButton("Lanes")
        self._lanes_btn.setCheckable(True)
        self._lanes_btn.setToolTip("Stacked per-signal lanes (CANoe style)")
        self._lanes_btn.toggled.connect(self._on_lanes_toggle)
        toolbar.addWidget(self._lanes_btn)

        self._free_btn = QPushButton("Free")
        self._free_btn.setCheckable(True)
        self._free_btn.setToolTip("Free-layout workspace: draggable plot tiles")
        self._free_btn.toggled.connect(self._on_free_toggle)
        toolbar.addWidget(self._free_btn)

        self._export_png_btn = QPushButton("PNG")
        self._export_png_btn.setToolTip("Export plot as PNG image")
        self._export_png_btn.clicked.connect(self.export_image)
        toolbar.addWidget(self._export_png_btn)

        self._export_csv_btn = QPushButton("CSV")
        self._export_csv_btn.setToolTip("Export plotted data as CSV")
        self._export_csv_btn.clicked.connect(self.export_csv)
        toolbar.addWidget(self._export_csv_btn)

        toolbar.addWidget(QLabel("Base:"))
        self._timebase_combo = QComboBox()
        self._timebase_combo.addItems(["Relative", "Absolute"])
        self._timebase_combo.setMinimumWidth(95)
        self._timebase_combo.currentTextChanged.connect(self._on_timebase_changed)
        toolbar.addWidget(self._timebase_combo)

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

        # Crosshair readout row
        self._readout_label = QLabel("")
        self._readout_label.setMinimumHeight(18)
        self._readout_label.setStyleSheet("color: #9aa0a6; font-family: monospace;")
        layout.addWidget(self._readout_label)

        # Splitter: signal sidebar | plot
        splitter = QSplitter(Qt.Horizontal)

        self._sidebar = PlotSidebar()
        self._sidebar.remove_requested.connect(self.remove_signal)
        self._sidebar.clear_requested.connect(self.clear_signal)
        self._sidebar.visibility_changed.connect(self.set_signal_visible)
        self._sidebar.color_changed.connect(self._on_sidebar_color_changed)
        splitter.addWidget(self._sidebar)

        self._time_axis = _TimeAxis(orientation="bottom")
        self._plot_widget = pg.PlotWidget(axisItems={"bottom": self._time_axis})
        self._plot_widget.setLabel("left", "Value")
        self._plot_widget.setLabel("bottom", "Time", "s")
        self._plot_widget.showGrid(x=True, y=True, alpha=0.3)
        self._plot_widget.setMenuEnabled(False)
        self._plot_widget.setMouseEnabled(x=True, y=True)
        self._plot_widget.enableAutoRange(axis="x", enable=False)
        self._plot_widget.enableAutoRange(axis="y", enable=True)
        self._plot_widget.setLimits(xMin=0)
        self._plot_widget.getAxis("left").enableAutoSIPrefix(False)
        self._plot_widget.getViewBox().sigRangeChanged.connect(self._on_range_changed)

        # Lanes mode: stacked per-signal plots in a scroll area
        self._lanes = LanePlotWidget(
            time_axis_factory=lambda: _TimeAxis(orientation="bottom")
        )
        self._lanes_container = QScrollArea()
        self._lanes_container.setWidgetResizable(True)
        self._lanes_container.setWidget(self._lanes)

        # Free mode: draggable plot tiles (QMdiArea workspace)
        self._workspace = PlotWorkspace()
        self._workspace.tile_signal_dropped.connect(self._on_ws_tile_drop)
        self._workspace.new_tile_dropped.connect(self._on_ws_new_tile)
        self._workspace.tile_closed.connect(self._on_ws_tile_closed)

        self._stack = QStackedWidget()
        self._stack.addWidget(self._plot_widget)      # overlay mode
        self._stack.addWidget(self._lanes_container)  # lanes mode
        self._stack.addWidget(self._workspace)        # free mode
        splitter.addWidget(self._stack)

        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([300, 900])
        layout.addWidget(splitter)

        # Crosshair (overlay mode); lanes mode coordinates its own vlines
        self._crosshair = Crosshair(self._plot_widget, on_move=self._on_cursor_move)
        self._lanes_proxy = pg.SignalProxy(
            self._lanes.scene().sigMouseMoved, rateLimit=60,
            slot=self._on_lanes_mouse_move,
        )

        # Drag & drop from DBC browser (plot widget + viewport + this widget)
        self.setAcceptDrops(True)
        self._drag_filter = _PlotDragFilter(self)
        self._plot_widget.installEventFilter(self._drag_filter)
        self._plot_widget.viewport().installEventFilter(self._drag_filter)

        # Update timer
        self._update_timer = QTimer(self)
        self._update_timer.timeout.connect(self._update_plot)
        self._update_timer.start(50)  # 20 Hz update rate

    # ------------------------------------------------------------ drag&drop

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(SIGNALS_MIME_TYPE):
            event.acceptProposedAction()

    def dropEvent(self, event):
        if event.mimeData().hasFormat(SIGNALS_MIME_TYPE):
            self.handle_mime_drop(event.mimeData())
            event.acceptProposedAction()

    def handle_mime_drop(self, mime_data):
        """Parse dropped DBC-signal mime data and emit signals_dropped."""
        try:
            raw = bytes(mime_data.data(SIGNALS_MIME_TYPE)).decode("utf-8")
            entries = json.loads(raw)
        except Exception as e:
            logger.warning(f"Failed to parse dropped signals: {e}")
            return
        if isinstance(entries, list) and entries:
            self.signals_dropped.emit(entries)

    # -------------------------------------------------------- signal admin

    def _alloc_color(self) -> QColor:
        if not self._color_pool:
            self._color_pool = list(range(len(_PALETTE)))
        return _PALETTE[self._color_pool.pop(0)]

    def _free_color(self, color: QColor):
        for idx, palette_color in enumerate(_PALETTE):
            if palette_color == color and idx not in self._color_pool:
                self._color_pool.append(idx)
                self._color_pool.sort()
                return

    def add_signal(self, signal_name: str, unit: str = "", color: Optional[QColor] = None,
                   is_discrete: bool = False, y_min: Optional[float] = None,
                   y_max: Optional[float] = None, enum_labels: Optional[dict] = None) -> bool:
        """Add a signal to plot."""
        if signal_name in self._plots:
            return False

        assigned = color or self._alloc_color()
        plot_item = SignalPlotItem(
            signal_name, unit, assigned, is_discrete=is_discrete,
            y_min=y_min, y_max=y_max, enum_labels=enum_labels,
        )
        plot_kwargs = dict(
            pen=pg.mkPen(color=assigned, width=2),
            name=f"{signal_name} ({unit})" if unit else signal_name,
        )
        if is_discrete:
            # CANoe-style: value holds until the next sample arrives
            plot_kwargs["stepMode"] = "right"
        plot_item.plot_data_item = self._plot_widget.plot(**plot_kwargs)
        apply_curve_opts(plot_item.plot_data_item)

        # Lanes mode curve (data is shared; curves just render the buffers)
        plot_item.lane_curve = self._lanes.add_signal(plot_item)
        self._connect_first_lane_vb()
        # Apply current time-axis config to the new lane's bottom axis
        for axis in self._lanes.bottom_axes():
            if isinstance(axis, _TimeAxis):
                axis.configure(self._time_axis.mode, self._epoch_base)

        self._plots[signal_name] = plot_item
        self._sidebar.add_signal(signal_name, unit, assigned)
        self._update_signal_count()
        self.signal_added.emit(signal_name)
        logger.info(f"Added signal to plot: {signal_name}")
        return True

    def add_signals_batch(self, entries: List[dict]) -> int:
        """Add multiple signals; entries are add_signal kwargs dicts."""
        added = 0
        for entry in entries:
            if self.add_signal(**entry):
                added += 1
        return added

    def _connect_first_lane_vb(self):
        """(Re)connect follow-auto-disable to the first lane's ViewBox."""
        lane_vb = self._lanes.first_view_box()
        if lane_vb is None or lane_vb is getattr(self, "_connected_lane_vb", None):
            return
        old = getattr(self, "_connected_lane_vb", None)
        if old is not None:
            try:
                old.sigRangeChanged.disconnect(self._on_range_changed)
            except (TypeError, RuntimeError):
                pass
        lane_vb.sigRangeChanged.connect(self._on_range_changed)
        self._connected_lane_vb = lane_vb

    def remove_signal(self, signal_name: str) -> bool:
        """Remove a signal from plot."""
        if signal_name not in self._plots:
            return False

        plot_item = self._plots.pop(signal_name)
        if plot_item.plot_data_item:
            self._plot_widget.removeItem(plot_item.plot_data_item)
        if plot_item.shadow_curve:
            self._plot_widget.removeItem(plot_item.shadow_curve)
        if plot_item.tile_id is not None:
            self._workspace.remove_signal_from_tile(plot_item.tile_id, signal_name)
        self._lanes.remove_signal(signal_name)
        self._connect_first_lane_vb()
        self._free_color(plot_item.color)
        self._sidebar.remove_signal(signal_name)
        self._update_signal_count()
        self.signal_removed.emit(signal_name)
        return True

    def set_signal_visible(self, signal_name: str, visible: bool):
        plot_item = self._plots.get(signal_name)
        if plot_item:
            plot_item.visible = visible
            for curve in (plot_item.plot_data_item, plot_item.lane_curve,
                          plot_item.shadow_curve, plot_item.lane_shadow,
                          plot_item.tile_curve):
                if curve is not None:
                    curve.setVisible(visible)

    def _on_sidebar_color_changed(self, signal_name: str, color: QColor):
        plot_item = self._plots.get(signal_name)
        if plot_item:
            self._free_color(plot_item.color)
            plot_item.color = color
            pen = pg.mkPen(color=color, width=2)
            if plot_item.plot_data_item:
                plot_item.plot_data_item.setPen(pen)
            if plot_item.tile_curve:
                plot_item.tile_curve.setPen(pen)
            self._lanes.set_pen(signal_name, color)
            self._sidebar.set_color(signal_name, color)

    # -------------------------------------------------------------- ingest

    def _ensure_time_base(self, msg: CANMessage):
        if self._t0 is not None:
            return
        self._t0 = msg.timestamp
        if msg.absolute_timestamp is not None:
            self._epoch_base = msg.absolute_timestamp
        elif msg.timestamp > _EPOCH_THRESHOLD:
            self._epoch_base = msg.timestamp
        else:
            self._epoch_base = None
        self._configure_time_axes(self._time_axis.mode)

    def process_messages(self, msgs: list, source: str = "live"):
        """Process multiple CAN messages in a batch (much faster than per-message).

        source="live" feeds the main curves; source="playback" feeds the
        dimmed overlay shadow curves (PLY-006) so playback can be compared
        against live data on the shared relative-time axis.
        """
        if self._paused or not msgs:
            return

        if source == "playback" and self._overlay_active:
            for msg in msgs:
                rel_t = msg.timestamp  # playback logs are already 0-based
                for sig_name, sig_value in msg.signals.items():
                    plot_item = self._plots.get(f"{msg.name}.{sig_name}") or self._plots.get(sig_name)
                    if plot_item is not None:
                        self._ensure_shadow(plot_item)
                        plot_item.add_pb_point(rel_t, sig_value.physical_value)
                if self._last_timestamp is None or rel_t > self._last_timestamp:
                    self._last_timestamp = rel_t
            return

        for msg in msgs:
            self._ensure_time_base(msg)
            rel_t = msg.timestamp - self._t0
            for sig_name, sig_value in msg.signals.items():
                plot_item = self._plots.get(f"{msg.name}.{sig_name}") or self._plots.get(sig_name)
                if plot_item is not None:
                    plot_item.add_point(rel_t, sig_value.physical_value)
            if self._last_timestamp is None or rel_t > self._last_timestamp:
                self._last_timestamp = rel_t

    def _ensure_shadow(self, plot_item: SignalPlotItem):
        """Lazily create the playback shadow curves for a signal."""
        if plot_item.shadow_curve is None:
            shadow_color = QColor(plot_item.color)
            shadow_color.setAlpha(110)
            plot_item.shadow_curve = self._plot_widget.plot(
                pen=pg.mkPen(shadow_color, width=1),
            )
            apply_curve_opts(plot_item.shadow_curve)
            plot_item.shadow_curve.setVisible(plot_item.visible)
        if plot_item.lane_shadow is None:
            plot_item.lane_shadow = self._lanes.add_shadow(
                plot_item.name, plot_item.color
            )
            if plot_item.lane_shadow is not None:
                plot_item.lane_shadow.setVisible(plot_item.visible)

    def process_message(self, msg: CANMessage):
        """Process a single CAN message and update all matching signals."""
        self.process_messages([msg])

    def update_signal(self, signal_name: str, timestamp: float, value: float):
        """Update a signal data point (external/manual feeds)."""
        if self._paused or signal_name not in self._plots:
            return
        if self._t0 is None:
            self._t0 = timestamp
            self._epoch_base = timestamp if timestamp > _EPOCH_THRESHOLD else None
        rel_t = timestamp - self._t0
        self._plots[signal_name].add_point(rel_t, value)
        if self._last_timestamp is None or rel_t > self._last_timestamp:
            self._last_timestamp = rel_t

    # -------------------------------------------------------------- clear

    def clear_signal(self, signal_name: str):
        """Clear a signal's data."""
        if signal_name in self._plots:
            self._plots[signal_name].clear()

    def clear_data(self):
        """Clear all plotted data (signals stay registered) and re-base time."""
        for plot_item in self._plots.values():
            plot_item.clear()
            if plot_item.plot_data_item:
                plot_item.plot_data_item.setData([], [])
            if plot_item.lane_curve:
                plot_item.lane_curve.setData([], [])
            if plot_item.shadow_curve:
                plot_item.shadow_curve.setData([], [])
            if plot_item.lane_shadow:
                plot_item.lane_shadow.setData([], [])
            if plot_item.tile_curve:
                plot_item.tile_curve.setData([], [])
        self._t0 = None
        self._epoch_base = None
        self._last_timestamp = None
        self._overlay_active = False
        self._sidebar.clear_values()
        self._readout_label.setText("")

    def begin_playback_overlay(self):
        """Start a playback overlay session: clear only shadow (playback)
        buffers so a new playback run can be compared against live data."""
        self._overlay_active = True
        for plot_item in self._plots.values():
            plot_item.clear_playback()
            if plot_item.shadow_curve:
                plot_item.shadow_curve.setData([], [])
            if plot_item.lane_shadow:
                plot_item.lane_shadow.setData([], [])

    def end_playback_overlay(self):
        """End overlay mode (shadow data stays for visual review)."""
        self._overlay_active = False

    def reset_time_base(self):
        """Re-base relative time on the next ingested message.

        Only meaningful when the plot holds no data; use clear_data() first
        if data exists.
        """
        if not any(p.timestamps for p in self._plots.values()):
            self._t0 = None
            self._epoch_base = None
            self._last_timestamp = None

    # ------------------------------------------------------------- render

    @property
    def _lanes_active(self) -> bool:
        return self._stack.currentWidget() == self._lanes_container

    @property
    def _free_active(self) -> bool:
        return self._stack.currentWidget() == self._workspace

    @property
    def _mode(self) -> str:
        if self._lanes_active:
            return "lanes"
        if self._free_active:
            return "free"
        return "overlay"

    def _active_curve(self, plot_item: SignalPlotItem):
        if self._lanes_active:
            return plot_item.lane_curve
        if self._free_active:
            return plot_item.tile_curve
        return plot_item.plot_data_item

    def _active_shadow(self, plot_item: SignalPlotItem):
        # Playback shadows render in overlay and lanes modes
        return plot_item.lane_shadow if self._lanes_active else plot_item.shadow_curve

    def _current_view_boxes(self) -> list:
        if self._lanes_active:
            vb = self._lanes.first_view_box()
            return [vb] if vb is not None else []
        if self._free_active:
            return [t.plot_widget.getViewBox() for t in self._workspace.tiles()]
        return [self._plot_widget.getViewBox()]

    def _set_x_range(self, minimum: float, maximum: float):
        self._setting_range = True
        try:
            if self._free_active:
                for tile in self._workspace.tiles():
                    tile.plot_widget.setXRange(minimum, maximum, padding=0)
            elif self._lanes_active:
                self._lanes.set_x_range(minimum, maximum)
            else:
                self._plot_widget.setXRange(minimum, maximum, padding=0)
        finally:
            self._setting_range = False

    def _update_plot(self):
        """Update plot display (20 Hz)."""
        if not self._plots or self._last_timestamp is None:
            return

        max_time = self._last_timestamp

        if self._follow_mode:
            # Follow mode: only upload the sliding time window
            min_time = max(0.0, max_time - self._time_window)
            for plot_item in self._plots.values():
                curve = self._active_curve(plot_item)
                if plot_item.timestamps and curve is not None:
                    t, v = plot_item.get_data()
                    mask = t >= min_time
                    if mask.any():
                        curve.setData(t[mask], v[mask], skipFiniteCheck=True)
                shadow = self._active_shadow(plot_item)
                if plot_item.pb_timestamps and shadow is not None:
                    t, v = plot_item.get_pb_data()
                    mask = t >= min_time
                    if mask.any():
                        shadow.setData(t[mask], v[mask], skipFiniteCheck=True)
            self._set_x_range(min_time, max_time + 0.5)
        else:
            # Free pan/zoom (incl. Fit All): upload full buffers so data
            # outside the follow window stays visible
            for plot_item in self._plots.values():
                curve = self._active_curve(plot_item)
                if plot_item.timestamps and curve is not None:
                    t, v = plot_item.get_data()
                    curve.setData(t, v, skipFiniteCheck=True)
                shadow = self._active_shadow(plot_item)
                if plot_item.pb_timestamps and shadow is not None:
                    t, v = plot_item.get_pb_data()
                    shadow.setData(t, v, skipFiniteCheck=True)

        if self._lanes_active:
            self._update_lane_y_ranges()

        # Sidebar stats at ~10 Hz to limit churn
        self._stats_tick = not self._stats_tick
        if self._stats_tick:
            stats = {
                name: (p.current, p.run_min, p.run_max)
                for name, p in self._plots.items()
            }
            self._sidebar.update_values(stats)

    def _update_lane_y_ranges(self):
        """Set each lane's Y range from DBC min/max or running stats.

        DBC range wins when available (CANoe default); otherwise the lane
        follows running min/max with 10% padding. Constant-value signals get
        a synthetic ±1 span so they stay visible. Updates are deduplicated
        to avoid per-tick range churn.
        """
        for plot_item in self._plots.values():
            if plot_item.run_min is None:
                continue
            y0 = plot_item.y_min if plot_item.y_min is not None else plot_item.run_min
            y1 = plot_item.y_max if plot_item.y_max is not None else plot_item.run_max
            y0, y1 = float(y0), float(y1)
            if y0 == y1:
                y0, y1 = y0 - 1.0, y1 + 1.0
            key = (round(y0, 6), round(y1, 6))
            if getattr(plot_item, "_lane_y_applied", None) == key:
                continue
            plot_item._lane_y_applied = key
            self._lanes.set_y_range(plot_item.name, y0, y1)

    # ------------------------------------------------------------ crosshair

    def _on_lanes_mouse_move(self, evt):
        """Mirror the cursor across all lanes and update the readout."""
        pos = evt[0]
        vb = self._lanes.first_view_box()
        if vb is None:
            return
        if not self._lanes.sceneBoundingRect().contains(pos):
            return
        x = vb.mapSceneToView(pos).x()
        self._lanes.set_cursor_x(x)
        self._on_cursor_move(x)

    def _on_cursor_move(self, x: float):
        """Update the per-signal readout for the cursor position (≤10 Hz)."""
        if self._measure is not None and self._measure.enabled:
            return  # measurement readout owns the label while active
        import time as _time
        now = _time.monotonic()
        if now - self._last_readout < 0.1:
            return
        self._last_readout = now

        parts = []
        for name, plot_item in self._plots.items():
            if not plot_item.visible:
                continue
            value = plot_item.value_at(x)
            if value is None:
                continue
            text = f"{name}: {value:.3f}"
            if plot_item.unit:
                text += f" {plot_item.unit}"
            parts.append(text)
        self._readout_label.setText("   |   ".join(parts))

    # --------------------------------------------------------- measurement

    def _on_measure_toggle(self, checked: bool):
        if self._measure is None:
            self._measure = MeasureCursors(
                self._plot_widget, on_change=self._on_measure_changed
            )
        self._measure.set_enabled(checked)
        self._lanes.set_measure_visible(checked)
        if checked:
            x1, x2 = self._measure.positions()
            self._lanes.set_measure_positions(x1, x2)
            self._on_measure_changed()
        else:
            self._readout_label.setText("")

    def _on_measure_changed(self):
        """Update lanes mirror + Δt/Δy readout when cursors move."""
        if self._measure is None or not self._measure.enabled:
            return
        x1, x2 = self._measure.positions()
        if self._lanes_active:
            self._lanes.set_measure_positions(x1, x2)

        dt = x2 - x1
        parts = [f"Δt = {dt:.3f} s"]
        for name, plot_item in self._plots.items():
            if not plot_item.visible:
                continue
            v1 = plot_item.value_at(x1)
            v2 = plot_item.value_at(x2)
            if v1 is None or v2 is None:
                continue
            short = name.rsplit(".", 1)[-1]
            text = f"{short} Δ = {v2 - v1:+.3f}"
            if plot_item.unit:
                text += f" {plot_item.unit}"
            parts.append(text)
        self._readout_label.setText("   |   ".join(parts))

    # -------------------------------------------------------------- events

    def _on_range_changed(self):
        # Manual pan/zoom disables follow mode (like CANoe)
        if not self._setting_range and self._follow_mode:
            self._follow_btn.setChecked(False)

    def _on_pause_toggle(self, checked: bool):
        self._paused = checked
        self._pause_btn.setText("Resume" if checked else "Pause")

    def _on_follow_toggle(self, checked: bool):
        self._follow_mode = checked

    def _on_zoom_toggle(self, checked: bool):
        mode = pg.ViewBox.RectMode if checked else pg.ViewBox.PanMode
        self._plot_widget.getViewBox().setMouseMode(mode)
        self._lanes.set_mouse_mode(mode)

    def _on_lanes_toggle(self, checked: bool):
        if checked and self._free_btn.isChecked():
            self._free_btn.setChecked(False)
        self._switch_mode("lanes" if checked else "overlay")

    def _on_free_toggle(self, checked: bool):
        if checked and self._lanes_btn.isChecked():
            self._lanes_btn.setChecked(False)
        self._switch_mode("free" if checked else "overlay")

    def _switch_mode(self, mode: str):
        """Switch between overlay / lanes / free rendering."""
        # Capture the outgoing mode's X range so the new mode keeps context
        old_range = None
        boxes = self._current_view_boxes()
        if boxes:
            old_range = boxes[0].viewRange()[0]

        widget = {
            "overlay": self._plot_widget,
            "lanes": self._lanes_container,
            "free": self._workspace,
        }[mode]
        self._stack.setCurrentWidget(widget)
        self._crosshair.set_visible(mode == "overlay")
        if mode != "lanes":
            self._lanes.set_cursor_x(None)

        # Newly shown mode has stale curves — upload everything once
        for plot_item in self._plots.values():
            curve = self._active_curve(plot_item)
            if plot_item.timestamps and curve is not None:
                t, v = plot_item.get_data()
                curve.setData(t, v, skipFiniteCheck=True)
            shadow = self._active_shadow(plot_item)
            if plot_item.pb_timestamps and shadow is not None:
                t, v = plot_item.get_pb_data()
                shadow.setData(t, v, skipFiniteCheck=True)

        if self._follow_mode and self._last_timestamp is not None:
            min_time = max(0.0, self._last_timestamp - self._time_window)
            self._set_x_range(min_time, self._last_timestamp + 0.5)
        elif old_range and old_range[1] > old_range[0]:
            self._set_x_range(old_range[0], old_range[1])

    # ---------------------------------------------------------- workspace

    def _on_ws_tile_drop(self, tile_id: int, entries: list):
        self.tile_assign_requested.emit(tile_id, entries)

    def _on_ws_new_tile(self, entries: list):
        tile = self._workspace.add_tile()
        self._hook_tile_vb(tile)
        self.tile_assign_requested.emit(tile.tile_id, entries)

    def _on_ws_tile_closed(self, tile_id: int):
        for plot_item in self._plots.values():
            if plot_item.tile_id == tile_id:
                plot_item.tile_id = None
                plot_item.tile_curve = None

    def _hook_tile_vb(self, tile):
        tile.plot_widget.getViewBox().sigRangeChanged.connect(self._on_range_changed)

    def assign_signal_to_tile(self, tile_id: int, signal_name: str) -> bool:
        """Assign a plotted signal to a workspace tile (single-tile rule)."""
        plot_item = self._plots.get(signal_name)
        tile = self._workspace.get_tile(tile_id)
        if plot_item is None or tile is None:
            return False
        if plot_item.tile_id == tile_id:
            return True
        if plot_item.tile_id is not None:
            self._workspace.remove_signal_from_tile(plot_item.tile_id, signal_name)
            plot_item.tile_curve = None
        if not self._workspace.add_signal_to_tile(tile_id, signal_name):
            return False

        plot_item.tile_id = tile_id
        curve_kwargs = {"pen": pg.mkPen(color=plot_item.color, width=2)}
        if plot_item.is_discrete:
            curve_kwargs["stepMode"] = "right"
        curve = tile.plot_widget.plot(**curve_kwargs)
        apply_curve_opts(curve)
        curve.setVisible(plot_item.visible)
        self._workspace.assign_curve(tile_id, signal_name, curve)
        plot_item.tile_curve = curve
        # Current data snapshot into the new tile curve
        if plot_item.timestamps:
            t, v = plot_item.get_data()
            curve.setData(t, v, skipFiniteCheck=True)
        return True

    def restore_workspace_layout(self, layout_config: list):
        """Recreate tiles from persisted layout and assign signals."""
        if not layout_config:
            return
        self._workspace.close_all()
        for entry in layout_config:
            geometry = entry.get("geometry")
            tile = self._workspace.add_tile(
                geometry=tuple(geometry) if geometry else None
            )
            self._hook_tile_vb(tile)
            for name in entry.get("signals", []):
                if name in self._plots:
                    self.assign_signal_to_tile(tile.tile_id, name)

    def get_workspace_layout(self) -> list:
        return self._workspace.get_layout_config()

    def restore_pending_workspace(self):
        """Apply the workspace layout saved by apply_view_config (once)."""
        cfg = self._pending_workspace
        if cfg:
            self._pending_workspace = []
            self.restore_workspace_layout(cfg)

    def _on_fit_all(self):
        if self._last_timestamp is None:
            return
        self._follow_btn.setChecked(False)
        self._set_x_range(0.0, self._last_timestamp + 0.5)

    def _on_timebase_changed(self, text: str):
        mode = "absolute" if text.lower().startswith("abs") else "relative"
        self._configure_time_axes(mode)
        self._plot_widget.setLabel(
            "bottom", "Time", "s" if mode == "relative" else None
        )

    def _configure_time_axes(self, mode: str):
        """Apply time-base mode + epoch to overlay and all lane bottom axes."""
        self._time_axis.configure(mode, self._epoch_base)
        for axis in self._lanes.bottom_axes():
            if isinstance(axis, _TimeAxis):
                axis.configure(mode, self._epoch_base)

    def set_time_range(self, start: float, end: float):
        """Frame an explicit time range (disables follow)."""
        self._follow_btn.setChecked(False)
        self._set_x_range(start, end)

    def _on_window_changed(self, value: int):
        self._time_window = float(value)

    def _update_signal_count(self):
        self._signal_count_label.setText(f"Signals: {len(self._plots)}")

    # --------------------------------------------------------------- misc

    def export_image(self):
        """Export the active plot (overlay or lanes) as a PNG image."""
        from pyqtgraph.exporters import ImageExporter
        from PySide6.QtWidgets import QFileDialog

        filepath, _ = QFileDialog.getSaveFileName(
            self, "Export Plot Image", "plot.png", "PNG Images (*.png)"
        )
        if not filepath:
            return
        target = self._lanes.ci if self._lanes_active else self._plot_widget.getPlotItem()
        exporter = ImageExporter(target)
        exporter.parameters()["width"] = 1600
        exporter.export(filepath)
        logger.info(f"Plot image exported: {filepath}")

    def export_csv(self):
        """Export plotted signal data as CSV (union of timestamps)."""
        import csv
        from PySide6.QtWidgets import QFileDialog

        signals = [(n, p) for n, p in self._plots.items() if p.timestamps]
        if not signals:
            return

        filepath, _ = QFileDialog.getSaveFileName(
            self, "Export Plot Data", "signals.csv", "CSV Files (*.csv)"
        )
        if not filepath:
            return

        all_t = np.unique(np.concatenate([np.asarray(p.timestamps) for _, p in signals]))
        series = [dict(zip(p.timestamps, p.values)) for _, p in signals]

        with open(filepath, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["timestamp"] + [n for n, _ in signals])
            for t in all_t:
                writer.writerow(
                    [f"{t:.6f}"] + [s.get(t, "") for s in series]
                )
        logger.info(f"Plot data exported: {filepath} ({len(all_t)} rows)")

    def get_config(self) -> dict:
        """Snapshot plot configuration for persistence."""
        return {
            "window": self._time_window,
            "follow": self._follow_mode,
            "mode": self._mode,
            "lanes": self._lanes_btn.isChecked(),  # backward compat
            "time_base": self._timebase_combo.currentText(),
            "workspace": self.get_workspace_layout(),
            "signals": [
                {
                    "name": p.name,
                    "unit": p.unit,
                    "color": p.color.name() if p.color else None,
                    "visible": p.visible,
                }
                for p in self._plots.values()
            ],
        }

    def apply_view_config(self, cfg: dict):
        """Restore view-level settings (window/follow/mode/time base)."""
        if not cfg:
            return
        try:
            self._window_spin.setValue(int(cfg.get("window", 10)))
        except (TypeError, ValueError):
            pass
        self._follow_btn.setChecked(bool(cfg.get("follow", True)))
        time_base = cfg.get("time_base")
        if time_base in ("Relative", "Absolute"):
            self._timebase_combo.setCurrentText(time_base)
        # Mode: new "mode" string wins; fall back to legacy "lanes" bool
        mode = cfg.get("mode")
        if mode not in ("overlay", "lanes", "free"):
            mode = "lanes" if cfg.get("lanes") else "overlay"
        self._lanes_btn.setChecked(mode == "lanes")
        self._free_btn.setChecked(mode == "free")
        self._pending_workspace = cfg.get("workspace", [])

    def get_plotted_signals(self) -> List[str]:
        return list(self._plots.keys())

    def get_signal_meta(self, signal_name: str) -> Optional[dict]:
        plot_item = self._plots.get(signal_name)
        if not plot_item:
            return None
        return {
            "name": plot_item.name,
            "unit": plot_item.unit,
            "visible": plot_item.visible,
            "color": plot_item.color.name() if plot_item.color else None,
            "is_discrete": plot_item.is_discrete,
        }

    def set_paused(self, paused: bool):
        self._paused = paused
        self._pause_btn.setChecked(paused)

    @property
    def is_paused(self) -> bool:
        return self._paused
