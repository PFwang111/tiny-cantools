"""Script panel (SCR-001): manage user scripts and view their logs."""

import logging
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QBrush
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QTreeWidget,
    QTreeWidgetItem, QHeaderView, QPlainTextEdit, QFileDialog, QLabel,
    QSplitter
)

from ..core.script_engine import ScriptEngine

logger = logging.getLogger(__name__)

COL_NAME = 0
COL_STATE = 1
COL_CALLBACKS = 2
COL_ERRORS = 3


class ScriptPanel(QWidget):
    """Dockable user-script manager: load/unload/enable + log view."""

    def __init__(self, engine: ScriptEngine, parent=None):
        super().__init__(parent)
        self._engine = engine
        self._setup_ui()
        self._connect_engine()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        toolbar = QHBoxLayout()
        load_btn = QPushButton("Load Script")
        load_btn.clicked.connect(self._on_load)
        toolbar.addWidget(load_btn)
        self._toggle_btn = QPushButton("Start/Stop")
        self._toggle_btn.clicked.connect(self._on_toggle)
        toolbar.addWidget(self._toggle_btn)
        self._unload_btn = QPushButton("Unload")
        self._unload_btn.clicked.connect(self._on_unload)
        toolbar.addWidget(self._unload_btn)
        toolbar.addStretch()
        clear_log_btn = QPushButton("Clear Log")
        clear_log_btn.clicked.connect(lambda: self._log.clear())
        toolbar.addWidget(clear_log_btn)
        layout.addLayout(toolbar)

        splitter = QSplitter(Qt.Vertical)

        self._tree = QTreeWidget()
        self._tree.setHeaderLabels(["Script", "State", "Callbacks", "Errors"])
        self._tree.setRootIsDecorated(False)
        header = self._tree.header()
        header.setSectionResizeMode(COL_NAME, QHeaderView.Stretch)
        for col in (COL_STATE, COL_CALLBACKS, COL_ERRORS):
            header.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        splitter.addWidget(self._tree)

        self._log = QPlainTextEdit()
        self._log.setReadOnly(True)
        self._log.setMaximumBlockCount(5000)
        splitter.addWidget(self._log)

        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        layout.addWidget(splitter)

    def _connect_engine(self):
        self._engine.on("script_log", self._append_log)
        self._engine.on("script_error", self._on_script_error)
        self._engine.on("script_state_changed", lambda name: self.refresh())

    # ------------------------------------------------------------ actions

    def _on_load(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Load Script", "", "Python Scripts (*.py);;All Files (*.*)"
        )
        if path:
            self._engine.load_script(path)
            self.refresh()

    def _on_toggle(self):
        handle = self._selected_handle()
        if handle:
            self._engine.set_enabled(handle.name, not handle.enabled)

    def _on_unload(self):
        handle = self._selected_handle()
        if handle:
            self._engine.unload_script(handle.name)
            self.refresh()

    def _selected_handle(self):
        items = self._tree.selectedItems()
        if not items:
            return None
        name = items[0].data(COL_NAME, Qt.UserRole)
        return self._engine.get_script(name)

    # ------------------------------------------------------------- display

    def refresh(self):
        self._tree.clear()
        for handle in self._engine.get_scripts():
            item = QTreeWidgetItem()
            item.setData(COL_NAME, Qt.UserRole, handle.name)
            item.setText(COL_NAME, handle.name)
            item.setToolTip(COL_NAME, handle.path)
            if handle.error_count and not handle.enabled:
                state = "ERROR (disabled)"
                item.setForeground(COL_STATE, QBrush(QColor(255, 90, 90)))
            elif handle.enabled:
                state = "running"
                item.setForeground(COL_STATE, QBrush(QColor(90, 200, 90)))
            else:
                state = "stopped"
                item.setForeground(COL_STATE, QBrush(QColor(200, 200, 90)))
            item.setText(COL_STATE, state)
            item.setText(COL_CALLBACKS, str(len(handle.callbacks)))
            item.setText(COL_ERRORS, str(handle.error_count or ""))
            if handle.last_error:
                item.setToolTip(COL_ERRORS, handle.last_error)
            self._tree.addTopLevelItem(item)

    def _append_log(self, name: str, text: str):
        for line in str(text).splitlines() or [""]:
            self._log.appendPlainText(f"[{name}] {line}")

    def _on_script_error(self, name: str, error: str):
        first = str(error).splitlines()[0] if error else "error"
        self._log.appendPlainText(f"[{name}] ERROR: {first}")
        self.refresh()
