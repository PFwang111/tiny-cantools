"""Free-layout plot workspace: draggable, resizable plot tiles (QMdiArea).

Each PlotTile is a floating sub-window holding its own group of signal
curves (a mini overlay plot). Signals can be dropped from the DBC browser
onto a tile — or onto empty workspace space to create a new tile. Tiles
share the GraphicView's SignalPlotItem data model; the workspace only
renders it. Layout (tile geometry + signal assignment) persists in the
graphic config.
"""

import logging
from typing import Dict, List, Optional

import pyqtgraph as pg
from PySide6.QtCore import Qt, Signal, QEvent, QObject
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QMdiArea,
    QMdiSubWindow, QLabel
)

from ..dbc_browser import SIGNALS_MIME_TYPE
from .lane_plot import apply_curve_opts

logger = logging.getLogger(__name__)


class _TileDropFilter(QObject):
    """Forwards DBC-signal drops on a tile to the workspace."""

    def __init__(self, tile: "PlotTile"):
        super().__init__(tile)
        self._tile = tile

    def eventFilter(self, obj, event):
        event_type = event.type()
        if event_type in (QEvent.DragEnter, QEvent.DragMove):
            if event.mimeData().hasFormat(SIGNALS_MIME_TYPE):
                event.acceptProposedAction()
                return True
        elif event_type == QEvent.Drop:
            if event.mimeData().hasFormat(SIGNALS_MIME_TYPE):
                self._tile.workspace.handle_drop(event.mimeData(), self._tile.tile_id)
                event.acceptProposedAction()
                return True
        return False


class PlotTile(QMdiSubWindow):
    """One floating plot window with its own signal group."""

    def __init__(self, workspace: "PlotWorkspace", tile_id: int):
        super().__init__()
        self.workspace = workspace
        self.tile_id = tile_id

        self.plot_widget = pg.PlotWidget()
        self.plot_widget.showGrid(x=True, y=True, alpha=0.3)
        self.plot_widget.setMenuEnabled(False)
        self.plot_widget.setMouseEnabled(x=True, y=True)
        self.plot_widget.enableAutoRange(axis="x", enable=False)
        self.plot_widget.enableAutoRange(axis="y", enable=True)
        self.plot_widget.setLimits(xMin=0)
        self.plot_widget.getAxis("left").enableAutoSIPrefix(False)
        self.plot_widget.setLabel("bottom", "Time", "s")
        self.setWidget(self.plot_widget)

        self.signal_names: List[str] = []
        self.curves: Dict[str, pg.PlotDataItem] = {}

        self.setWindowTitle(f"Plot {tile_id}")
        self.resize(420, 280)

        self._drop_filter = _TileDropFilter(self)
        self.plot_widget.installEventFilter(self._drop_filter)
        self.plot_widget.viewport().installEventFilter(self._drop_filter)

    def closeEvent(self, event):
        self.workspace.remove_tile(self.tile_id)
        super().closeEvent(event)


class PlotWorkspace(QWidget):
    """QMdiArea-based free-layout plot workspace."""

    tile_signal_dropped = Signal(int, list)  # tile_id, [{db,msg,signal}]
    new_tile_dropped = Signal(list)          # dropped on empty area
    tile_closed = Signal(int)
    manual_range_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._tiles: Dict[int, PlotTile] = {}
        self._next_id = 1
        self._setup_ui()

    # ------------------------------------------------------------------ UI

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(2)

        toolbar = QHBoxLayout()
        new_btn = QPushButton("New Tile")
        new_btn.clicked.connect(lambda: self.add_tile())
        toolbar.addWidget(new_btn)
        tile_btn = QPushButton("Tile")
        tile_btn.clicked.connect(lambda: self._mdi.tileSubWindows())
        toolbar.addWidget(tile_btn)
        cascade_btn = QPushButton("Cascade")
        cascade_btn.clicked.connect(lambda: self._mdi.cascadeSubWindows())
        toolbar.addWidget(cascade_btn)
        close_all_btn = QPushButton("Close All")
        close_all_btn.clicked.connect(self.close_all)
        toolbar.addWidget(close_all_btn)
        toolbar.addStretch()
        hint = QLabel("Drop signals on a tile — or on empty space for a new tile")
        hint.setStyleSheet("color: #888;")
        toolbar.addWidget(hint)
        layout.addLayout(toolbar)

        self._mdi = QMdiArea()
        self._mdi.setActivationOrder(QMdiArea.ActivationHistoryOrder)
        self._mdi.setAcceptDrops(True)
        self._empty_drop = _WorkspaceDropFilter(self)
        self._mdi.installEventFilter(self._empty_drop)
        self._mdi.viewport().installEventFilter(self._empty_drop)
        layout.addWidget(self._mdi)

    # ------------------------------------------------------------- tiles

    def add_tile(self, signals: Optional[List[str]] = None,
                 geometry: Optional[tuple] = None) -> PlotTile:
        tile = PlotTile(self, self._next_id)
        self._next_id += 1
        self._tiles[tile.tile_id] = tile
        self._mdi.addSubWindow(tile)
        if geometry:
            tile.setGeometry(*geometry)
        tile.show()
        for name in signals or []:
            self.add_signal_to_tile(tile.tile_id, name)
        self._update_title(tile)
        return tile

    def remove_tile(self, tile_id: int):
        tile = self._tiles.pop(tile_id, None)
        if tile is not None:
            self.tile_closed.emit(tile_id)

    def close_all(self):
        for tile_id in list(self._tiles.keys()):
            tile = self._tiles.get(tile_id)
            if tile:
                tile.close()
        self._tiles.clear()

    def get_tile(self, tile_id: int) -> Optional[PlotTile]:
        return self._tiles.get(tile_id)

    def tiles(self) -> List[PlotTile]:
        return list(self._tiles.values())

    # ------------------------------------------------------------ signals

    def add_signal_to_tile(self, tile_id: int, signal_name: str) -> bool:
        tile = self._tiles.get(tile_id)
        if tile is None or signal_name in tile.signal_names:
            return False
        tile.signal_names.append(signal_name)
        self._update_title(tile)
        return True

    def remove_signal_from_tile(self, tile_id: int, signal_name: str):
        tile = self._tiles.get(tile_id)
        if tile is None or signal_name not in tile.signal_names:
            return
        tile.signal_names.remove(signal_name)
        curve = tile.curves.pop(signal_name, None)
        if curve is not None:
            tile.plot_widget.removeItem(curve)
        self._update_title(tile)
        if not tile.signal_names:
            tile.close()

    def assign_curve(self, tile_id: int, signal_name: str,
                     curve: pg.PlotDataItem):
        tile = self._tiles.get(tile_id)
        if tile:
            tile.curves[signal_name] = curve

    def handle_drop(self, mime_data, tile_id: Optional[int]):
        """Route a signal drop to a tile (or create one on empty space)."""
        import json
        try:
            raw = bytes(mime_data.data(SIGNALS_MIME_TYPE)).decode("utf-8")
            entries = json.loads(raw)
        except Exception as e:
            logger.warning(f"Failed to parse dropped signals: {e}")
            return
        if not isinstance(entries, list) or not entries:
            return
        if tile_id is None:
            self.new_tile_dropped.emit(entries)
        else:
            self.tile_signal_dropped.emit(tile_id, entries)

    def _update_title(self, tile: PlotTile):
        if tile.signal_names:
            short = [n.rsplit(".", 1)[-1] for n in tile.signal_names[:3]]
            suffix = "…" if len(tile.signal_names) > 3 else ""
            tile.setWindowTitle(f"Plot {tile.tile_id}: {', '.join(short)}{suffix}")
        else:
            tile.setWindowTitle(f"Plot {tile.tile_id} (empty)")

    # ---------------------------------------------------------- persistence

    def get_layout_config(self) -> List[dict]:
        config = []
        for tile in self._tiles.values():
            g = tile.geometry()
            config.append({
                "signals": list(tile.signal_names),
                "geometry": [g.x(), g.y(), g.width(), g.height()],
            })
        return config

    def apply_layout_config(self, config: List[dict]):
        self.close_all()
        for entry in config or []:
            geometry = entry.get("geometry")
            self.add_tile(
                signals=entry.get("signals", []),
                geometry=tuple(geometry) if geometry else None,
            )


class _WorkspaceDropFilter(QObject):
    """Drops on empty workspace area create a new tile."""

    def __init__(self, workspace: PlotWorkspace):
        super().__init__(workspace)
        self._workspace = workspace

    def eventFilter(self, obj, event):
        event_type = event.type()
        if event_type in (QEvent.DragEnter, QEvent.DragMove):
            if event.mimeData().hasFormat(SIGNALS_MIME_TYPE):
                event.acceptProposedAction()
                return True
        elif event_type == QEvent.Drop:
            if event.mimeData().hasFormat(SIGNALS_MIME_TYPE):
                self._workspace.handle_drop(event.mimeData(), None)
                event.acceptProposedAction()
                return True
        return False
