"""DBC Browser for CANalyzer - tree view for DBC database navigation."""

import json
import logging
from typing import Optional, List, Dict, Tuple

from PySide6.QtCore import Qt, Signal, QModelIndex, QMimeData
from PySide6.QtGui import QStandardItemModel, QStandardItem, QFont, QDrag
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QTreeView, QLineEdit, QHBoxLayout,
    QPushButton, QLabel, QMenu, QMessageBox, QAbstractItemView, QStyle
)

from ..core.dbc_manager import DBCManager

logger = logging.getLogger(__name__)

# Custom MIME type carrying a JSON list of {"db", "msg", "signal"} entries
SIGNALS_MIME_TYPE = "application/x-canalyzer-signals"


class _SignalTreeView(QTreeView):
    """QTreeView that drags selected DBC signals as JSON mime data."""

    def __init__(self, browser: "DBCBrowser", parent=None):
        super().__init__(parent)
        self._browser = browser

    def startDrag(self, supported_actions):
        signals = self._browser.get_selected_signals()
        if not signals:
            # Not dragging signal rows — fall back to default (no-op) behavior
            return

        payload = [
            {"db": db, "msg": msg, "signal": sig} for db, msg, sig in signals
        ]
        mime = QMimeData()
        mime.setData(SIGNALS_MIME_TYPE, json.dumps(payload).encode("utf-8"))
        mime.setText(", ".join(f"{m}.{s}" for _, m, s in signals))

        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.CopyAction)


class DBCBrowser(QWidget):
    """DBC browser widget showing database tree structure."""

    signal_selected = Signal(str, str, str)  # db_name, msg_name, signal_name
    message_selected = Signal(str, str)      # db_name, msg_name
    signal_dragged = Signal(str, str, str)   # db_name, msg_name, signal_name
    signals_plot_requested = Signal(list)    # list of (db_name, msg_name, sig_name)
    signals_watch_requested = Signal(list)   # list of (db_name, msg_name, sig_name)

    def __init__(self, dbc_manager: DBCManager, parent=None):
        super().__init__(parent)
        self._dbc_manager = dbc_manager
        self._setup_ui()
        self._connect_signals()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        # Toolbar
        toolbar = QHBoxLayout()
        toolbar.setSpacing(4)

        self._load_btn = QPushButton(self.style().standardIcon(QStyle.SP_DialogOpenButton), "Load DBC")
        self._load_btn.clicked.connect(self._load_dbc)
        toolbar.addWidget(self._load_btn)

        self._unload_btn = QPushButton(self.style().standardIcon(QStyle.SP_TrashIcon), "Unload")
        self._unload_btn.clicked.connect(self._unload_selected)
        toolbar.addWidget(self._unload_btn)

        toolbar.addStretch()
        layout.addLayout(toolbar)

        # Search
        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("Search messages or signals...")
        self._search_edit.textChanged.connect(self._on_search)
        layout.addWidget(self._search_edit)

        # Tree
        self._tree = _SignalTreeView(self)
        self._model = QStandardItemModel()
        self._model.setHorizontalHeaderLabels(["Name", "ID/Type", "Details"])
        self._tree.setModel(self._model)
        self._tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self._tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self._tree.customContextMenuRequested.connect(self._show_context_menu)
        self._tree.clicked.connect(self._on_item_clicked)
        self._tree.setDragEnabled(True)

        layout.addWidget(self._tree)

        # Status
        self._status_label = QLabel("No DBC loaded")
        layout.addWidget(self._status_label)

    def _connect_signals(self):
        self._dbc_manager.database_loaded.connect(self._on_database_loaded)
        self._dbc_manager.database_unloaded.connect(self._on_database_unloaded)
        self._dbc_manager.database_error.connect(self._on_database_error)

    def _load_dbc(self):
        from PySide6.QtWidgets import QFileDialog
        filepath, _ = QFileDialog.getOpenFileName(
            self, "Load DBC File", "", "DBC Files (*.dbc);;All Files (*.*)"
        )
        if filepath:
            name = self._dbc_manager.load_database(filepath)
            if name:
                self._status_label.setText(f"Loaded: {name}")

    def _unload_selected(self):
        indexes = self._tree.selectionModel().selectedIndexes()
        if not indexes:
            return

        item = self._model.itemFromIndex(indexes[0])
        if not item:
            return

        # Find database item
        db_item = item
        while db_item.parent():
            db_item = db_item.parent()

        db_name = db_item.text()
        self._dbc_manager.unload_database(db_name)

    def _on_database_loaded(self, name: str):
        self._build_tree()
        self._status_label.setText(f"Loaded {len(self._dbc_manager.get_database_names())} database(s)")

    def _on_database_unloaded(self, name: str):
        self._build_tree()
        count = len(self._dbc_manager.get_database_names())
        self._status_label.setText(f"Loaded {count} database(s)" if count > 0 else "No DBC loaded")

    def _on_database_error(self, name: str, error: str):
        QMessageBox.critical(self, "DBC Error", f"Failed to load {name}:\n{error}")

    def _build_tree(self):
        self._model.clear()
        self._model.setHorizontalHeaderLabels(["Name", "ID/Type", "Details"])

        for db_name in self._dbc_manager.get_database_names():
            db = self._dbc_manager.get_database(db_name)
            if not db:
                continue

            db_item = QStandardItem(db_name)
            db_item.setEditable(False)
            db_item.setFont(QFont("Arial", 10, QFont.Bold))
            db_item.setData(db_name, Qt.UserRole)

            db_id_item = QStandardItem(f"{len(db.messages)} msgs")
            db_id_item.setEditable(False)

            db_detail = QStandardItem("")
            db_detail.setEditable(False)

            self._model.appendRow([db_item, db_id_item, db_detail])

            # Nodes
            node_map = {}
            for msg in db.messages:
                node_name = msg.senders[0] if msg.senders else "Unknown"
                if node_name not in node_map:
                    node_item = QStandardItem(node_name)
                    node_item.setEditable(False)
                    node_item.setData(node_name, Qt.UserRole)
                    node_id = QStandardItem("")
                    node_id.setEditable(False)
                    node_detail = QStandardItem("")
                    node_detail.setEditable(False)
                    db_item.appendRow([node_item, node_id, node_detail])
                    node_map[node_name] = node_item

                # Message
                msg_item = QStandardItem(msg.name)
                msg_item.setEditable(False)
                msg_item.setData(f"{db_name}:{msg.name}", Qt.UserRole)

                id_text = f"0x{msg.frame_id:08X}" if msg.is_extended_frame else f"0x{msg.frame_id:03X}"
                msg_id = QStandardItem(id_text)
                msg_id.setEditable(False)

                msg_detail = QStandardItem(f"DLC={msg.length}, {len(msg.signals)} signals")
                msg_detail.setEditable(False)

                node_map[node_name].appendRow([msg_item, msg_id, msg_detail])

                # Signals
                for sig in msg.signals:
                    sig_item = QStandardItem(sig.name)
                    sig_item.setEditable(False)
                    sig_item.setData(f"{db_name}:{msg.name}:{sig.name}", Qt.UserRole)

                    sig_type = ""
                    if sig.is_float:
                        sig_type = "float"
                    elif sig.is_multiplexer:
                        sig_type = "mux"
                    sig_id = QStandardItem(sig_type)
                    sig_id.setEditable(False)

                    unit = getattr(sig, 'unit', '') or ''
                    scale = getattr(sig, 'scale', 1.0)
                    offset = getattr(sig, 'offset', 0.0)
                    min_v = getattr(sig, 'minimum', None)
                    max_v = getattr(sig, 'maximum', None)
                    range_str = f"[{min_v},{max_v}]" if min_v is not None and max_v is not None else ""
                    detail = f"{sig.start}:{sig.length}bit, scale={scale}, offset={offset} {unit} {range_str}"
                    sig_detail = QStandardItem(detail)
                    sig_detail.setEditable(False)

                    msg_item.appendRow([sig_item, sig_id, sig_detail])

        self._tree.expandAll()

    def _on_search(self, text: str):
        text = text.lower()
        if not text:
            self._tree.expandAll()
            for row in range(self._model.rowCount()):
                self._tree.setRowHidden(row, QModelIndex(), False)
            return

        # Simple filter - hide rows not matching
        # For now, just expand all to show matching items
        self._tree.expandAll()

    def _on_item_clicked(self, index: QModelIndex):
        item = self._model.itemFromIndex(index)
        if not item:
            return

        data = item.data(Qt.UserRole)
        if not data:
            return

        if isinstance(data, str):
            parts = data.split(':')
            if len(parts) == 3:  # db:msg:signal
                self.signal_selected.emit(parts[0], parts[1], parts[2])
            elif len(parts) == 2:  # db:msg
                self.message_selected.emit(parts[0], parts[1])

    def _show_context_menu(self, pos):
        index = self._tree.indexAt(pos)
        if not index.isValid():
            return

        item = self._model.itemFromIndex(index)
        if not item:
            return

        data = item.data(Qt.UserRole)
        if not data or ':' not in str(data):
            return

        menu = QMenu(self)
        parts = str(data).split(':')

        if len(parts) == 3:  # Signal
            plot_action = menu.addAction("Plot signal")
            watch_action = menu.addAction("Watch signal")
            selected = self.get_selected_signals()
            plot_multi_action = None
            watch_multi_action = None
            if len(selected) > 1:
                plot_multi_action = menu.addAction(
                    f"Plot {len(selected)} selected signals"
                )
                watch_multi_action = menu.addAction(
                    f"Watch {len(selected)} selected signals"
                )
            send_action = menu.addAction("Send signal")
            action = menu.exec(self._tree.viewport().mapToGlobal(pos))
            if action == plot_action:
                self.signal_dragged.emit(parts[0], parts[1], parts[2])
            elif action == watch_action:
                self.signals_watch_requested.emit([tuple(parts)])
            elif plot_multi_action is not None and action == plot_multi_action:
                self.signals_plot_requested.emit(selected)
            elif watch_multi_action is not None and action == watch_multi_action:
                self.signals_watch_requested.emit(selected)
            elif action == send_action:
                self._send_signal(parts[0], parts[1], parts[2])
        elif len(parts) == 2:  # Message
            send_action = menu.addAction("Send message")
            action = menu.exec(self._tree.viewport().mapToGlobal(pos))
            if action == send_action:
                self._send_message(parts[0], parts[1])

    def _send_signal(self, db_name: str, msg_name: str, sig_name: str):
        logger.info(f"Send signal: {db_name}.{msg_name}.{sig_name}")
        # TODO: Open send dialog

    def _send_message(self, db_name: str, msg_name: str):
        logger.info(f"Send message: {db_name}.{msg_name}")
        # TODO: Open send dialog

    def get_selected_signal(self) -> Optional[tuple]:
        """Get selected signal info (db_name, msg_name, sig_name)."""
        indexes = self._tree.selectionModel().selectedIndexes()
        if not indexes:
            return None

        item = self._model.itemFromIndex(indexes[0])
        if not item:
            return None

        data = item.data(Qt.UserRole)
        if data and isinstance(data, str):
            parts = data.split(':')
            if len(parts) == 3:
                return tuple(parts)
        return None

    def get_dbc_manager(self) -> DBCManager:
        return self._dbc_manager

    def get_selected_signals(self) -> List[Tuple[str, str, str]]:
        """Get all selected signals (db_name, msg_name, sig_name).

        Returns list of tuples for all selected signal items in the tree.
        """
        indexes = self._tree.selectionModel().selectedIndexes()
        if not indexes:
            return []

        signals = []
        seen = set()
        for index in indexes:
            item = self._model.itemFromIndex(index)
            if not item:
                continue

            data = item.data(Qt.UserRole)
            if data and isinstance(data, str):
                parts = data.split(':')
                if len(parts) == 3:
                    key = tuple(parts)
                    if key not in seen:
                        seen.add(key)
                        signals.append(key)

        return signals
