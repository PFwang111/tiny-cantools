"""Signal management sidebar for the Graphic view.

Shows one row per plotted signal: color swatch, name/unit, current value,
running min/max. Rows are checkable (visibility), and a context menu offers
remove / clear data / change color — the CANoe-style plot legend.
"""

import logging
from typing import Dict, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QBrush
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QTreeWidget, QTreeWidgetItem, QMenu, QColorDialog,
    QAbstractItemView, QHeaderView
)

logger = logging.getLogger(__name__)

COL_COLOR = 0
COL_NAME = 1
COL_CUR = 2
COL_MIN = 3
COL_MAX = 4


class PlotSidebar(QWidget):
    """Sidebar listing plotted signals with visibility/color management."""

    remove_requested = Signal(str)
    clear_requested = Signal(str)
    visibility_changed = Signal(str, bool)
    color_changed = Signal(str, QColor)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items: Dict[str, QTreeWidgetItem] = {}
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._tree = QTreeWidget()
        self._tree.setHeaderLabels(["", "Signal", "Cur", "Min", "Max"])
        self._tree.setRootIsDecorated(False)
        self._tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self._tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self._tree.customContextMenuRequested.connect(self._show_context_menu)
        self._tree.itemChanged.connect(self._on_item_changed)
        self._tree.itemDoubleClicked.connect(self._on_double_clicked)

        header = self._tree.header()
        header.setSectionResizeMode(COL_COLOR, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(COL_NAME, QHeaderView.Stretch)
        for col in (COL_CUR, COL_MIN, COL_MAX):
            header.setSectionResizeMode(col, QHeaderView.ResizeToContents)

        layout.addWidget(self._tree)
        self.setMinimumWidth(280)
        self.setMaximumWidth(420)

    def add_signal(self, name: str, unit: str, color: QColor):
        """Add a signal row."""
        if name in self._items:
            return

        item = QTreeWidgetItem()
        item.setData(COL_NAME, Qt.UserRole, name)
        item.setBackground(COL_COLOR, QBrush(color))
        # Show only the signal part (after last '.') to keep the column
        # readable; the full Message.Signal path stays in the tooltip.
        short_name = name.rsplit(".", 1)[-1]
        label = f"{short_name} [{unit}]" if unit else short_name
        item.setText(COL_NAME, label)
        item.setToolTip(COL_NAME, name)
        item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
        item.setCheckState(COL_NAME, Qt.Checked)
        for col in (COL_CUR, COL_MIN, COL_MAX):
            item.setText(col, "-")
            item.setTextAlignment(col, Qt.AlignRight | Qt.AlignVCenter)

        # Block signals while inserting to avoid a spurious itemChanged
        self._tree.blockSignals(True)
        self._tree.addTopLevelItem(item)
        self._tree.blockSignals(False)
        self._items[name] = item

    def remove_signal(self, name: str):
        item = self._items.pop(name, None)
        if item is not None:
            self._tree.blockSignals(True)
            self._tree.takeTopLevelItem(self._tree.indexOfTopLevelItem(item))
            self._tree.blockSignals(False)

    def set_color(self, name: str, color: QColor):
        item = self._items.get(name)
        if item is not None:
            item.setBackground(COL_COLOR, QBrush(color))

    def set_checked(self, name: str, checked: bool):
        """Update the visibility checkbox without emitting signals."""
        item = self._items.get(name)
        if item is not None:
            self._tree.blockSignals(True)
            item.setCheckState(COL_NAME, Qt.Checked if checked else Qt.Unchecked)
            self._tree.blockSignals(False)

    def set_unresolved(self, name: str, unresolved: bool = True):
        """Grey out a signal whose DBC is not loaded."""
        item = self._items.get(name)
        if item is not None:
            item.setDisabled(unresolved)

    def update_values(self, stats: Dict[str, tuple]):
        """Update Cur/Min/Max columns.

        stats: {name: (current, min, max)} — pass None for missing values.
        """
        self._tree.blockSignals(True)
        for name, (cur, mn, mx) in stats.items():
            item = self._items.get(name)
            if item is None:
                continue
            item.setText(COL_CUR, self._fmt(cur))
            item.setText(COL_MIN, self._fmt(mn))
            item.setText(COL_MAX, self._fmt(mx))
        self._tree.blockSignals(False)

    @staticmethod
    def _fmt(value) -> str:
        if value is None:
            return "-"
        if isinstance(value, (int, float)):
            abs_v = abs(value)
            if abs_v >= 1000:
                return f"{value:,.0f}"
            if abs_v >= 100:
                return f"{value:.0f}"
            if abs_v >= 10:
                return f"{value:.1f}"
            return f"{value:.2f}"
        return str(value)

    def clear_values(self):
        self._tree.blockSignals(True)
        for item in self._items.values():
            for col in (COL_CUR, COL_MIN, COL_MAX):
                item.setText(col, "-")
        self._tree.blockSignals(False)

    def _selected_name(self) -> Optional[str]:
        items = self._tree.selectedItems()
        if not items:
            return None
        return items[0].data(COL_NAME, Qt.UserRole)

    def _on_item_changed(self, item: QTreeWidgetItem, column: int):
        if column != COL_NAME:
            return
        name = item.data(COL_NAME, Qt.UserRole)
        if name:
            self.visibility_changed.emit(name, item.checkState(COL_NAME) == Qt.Checked)

    def _on_double_clicked(self, item: QTreeWidgetItem, column: int):
        if column == COL_COLOR:
            name = item.data(COL_NAME, Qt.UserRole)
            if name:
                self._change_color(name)

    def _change_color(self, name: str):
        color = QColorDialog.getColor(parent=self, title=f"Color for {name}")
        if color.isValid():
            self.color_changed.emit(name, color)

    def _show_context_menu(self, pos):
        name = self._selected_name()
        if not name:
            return

        menu = QMenu(self)
        color_action = menu.addAction("Change color...")
        clear_action = menu.addAction("Clear data")
        menu.addSeparator()
        remove_action = menu.addAction("Remove from plot")

        action = menu.exec(self._tree.viewport().mapToGlobal(pos))
        if action == remove_action:
            self.remove_requested.emit(name)
        elif action == clear_action:
            self.clear_requested.emit(name)
        elif action == color_action:
            self._change_color(name)
