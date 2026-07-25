"""ECU node simulator panel (SIM-001).

Pick DBC sender nodes, edit their signal values live, and run periodic
transmission. Expressions over other signals (safe eval) drive linked
signals. TX frames go to the CAN bus when connected and always appear in
the trace as TX frames, so simulation is demoable offline.
"""

import logging
from typing import Dict, Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QBrush
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QComboBox, QTreeWidget,
    QTreeWidgetItem, QHeaderView, QLabel, QSplitter, QMessageBox
)

from ..core.simulator import NodeSimulator, SimulatedMessage, FaultConfig

logger = logging.getLogger(__name__)

COL_VALUE = 2
COL_EXPR = 4


class SimulatorPanel(QWidget):
    """Dockable ECU node simulation panel."""

    def __init__(self, dbc_manager, simulator: NodeSimulator, parent=None):
        super().__init__(parent)
        self._dbc_manager = dbc_manager
        self._simulator = simulator
        self._setup_ui()
        self.refresh_nodes()

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh_tx_counts)
        self._timer.start(500)

    # ------------------------------------------------------------------ UI

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        # Node add row
        row = QHBoxLayout()
        row.addWidget(QLabel("Node:"))
        self._node_combo = QComboBox()
        row.addWidget(self._node_combo, 1)
        self._add_btn = QPushButton("Add")
        self._add_btn.clicked.connect(self._on_add_node)
        row.addWidget(self._add_btn)
        self._remove_btn = QPushButton("Remove")
        self._remove_btn.clicked.connect(self._on_remove_node)
        row.addWidget(self._remove_btn)
        layout.addLayout(row)

        # Control row
        ctrl = QHBoxLayout()
        self._start_btn = QPushButton("Start Simulation")
        self._start_btn.setCheckable(True)
        self._start_btn.toggled.connect(self._on_start_toggle)
        ctrl.addWidget(self._start_btn)
        self._tx_label = QLabel("TX: 0")
        ctrl.addWidget(self._tx_label)
        ctrl.addStretch()
        layout.addLayout(ctrl)

        # Tree: node -> message -> signal (value/expression editable)
        self._tree = QTreeWidget()
        self._tree.setHeaderLabels(
            ["Node/Msg/Signal", "Cycle", "Value", "Unit", "Expression", "TX"]
        )
        self._tree.setRootIsDecorated(True)
        header = self._tree.header()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for col in range(1, 6):
            header.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        self._tree.itemChanged.connect(self._on_item_changed)
        self._tree.itemDoubleClicked.connect(self._on_double_click)
        layout.addWidget(self._tree)

        hint = QLabel("Double-click Value to edit; Expression e.g. EEC1_EngSpd * 0.003")
        hint.setStyleSheet("color: #888;")
        layout.addWidget(hint)

    # ------------------------------------------------------------ node mgmt

    def refresh_nodes(self):
        """Rebuild the available-node combo from loaded DBCs."""
        self._node_combo.clear()
        if not hasattr(self._dbc_manager, "get_database_names"):
            return
        senders = set()
        for db_name in self._dbc_manager.get_database_names():
            db = self._dbc_manager.get_database(db_name)
            if not db:
                continue
            for msg in db.messages:
                for sender in msg.senders:
                    senders.add(sender)
        for sender in sorted(senders):
            self._node_combo.addItem(sender)

    def _on_add_node(self):
        node_name = self._node_combo.currentText()
        if not node_name:
            return
        sim_messages = []
        for db_name in self._dbc_manager.get_database_names():
            db = self._dbc_manager.get_database(db_name)
            if not db:
                continue
            for msg in db.messages:
                if node_name in msg.senders:
                    sim_messages.append(SimulatedMessage(msg))
        if not sim_messages:
            QMessageBox.information(
                self, "Add Node", f"Node '{node_name}' sends no messages."
            )
            return
        if self._simulator.add_node(node_name, sim_messages):
            self._add_node_to_tree(node_name, sim_messages)

    def _on_remove_node(self):
        item = self._tree.currentItem()
        if not item:
            return
        top = item
        while top.parent():
            top = top.parent()
        node_name = top.data(0, Qt.UserRole)
        if node_name:
            self._simulator.remove_node(node_name)
            self._tree.takeTopLevelItem(self._tree.indexOfTopLevelItem(top))

    def _add_node_to_tree(self, node_name: str, sim_messages):
        node_item = QTreeWidgetItem([node_name])
        node_item.setData(0, Qt.UserRole, node_name)
        node_item.setFlags(node_item.flags() | Qt.ItemIsUserCheckable)
        node_item.setCheckState(0, Qt.Checked)
        self._tree.addTopLevelItem(node_item)

        node = self._simulator.get_node(node_name)
        for sim_msg in sim_messages:
            msg_item = QTreeWidgetItem([sim_msg.name, f"{sim_msg.cycle_ms} ms", "", "", "", "0"])
            msg_item.setData(0, Qt.UserRole, f"{node_name}:{sim_msg.name}")
            msg_item.setFlags(msg_item.flags() | Qt.ItemIsUserCheckable)
            msg_item.setCheckState(0, Qt.Checked)
            node_item.addChild(msg_item)

            for sig in sim_msg.dbc_message.signals:
                value = sim_msg.signal_values[sig.name]
                unit = getattr(sig, "unit", "") or ""
                sig_item = QTreeWidgetItem(
                    [sig.name, "", f"{value:g}", unit, "", ""]
                )
                sig_item.setData(0, Qt.UserRole,
                                 f"{node_name}:{sim_msg.name}:{sig.name}")
                sig_item.setFlags(sig_item.flags() | Qt.ItemIsEditable)
                msg_item.addChild(sig_item)
        node_item.setExpanded(True)

    # ------------------------------------------------------------- editing

    def _on_double_click(self, item: QTreeWidgetItem, column: int):
        path = item.data(0, Qt.UserRole)
        if not path:
            return
        parts = str(path).split(":")
        if len(parts) == 3 and column in (COL_VALUE, COL_EXPR):
            self._tree.editItem(item, column)

    def _on_item_changed(self, item: QTreeWidgetItem, column: int):
        path = item.data(0, Qt.UserRole)
        if not path:
            return
        parts = str(path).split(":")

        if len(parts) == 1 and column == 0:
            # node enable checkbox
            node = self._simulator.get_node(parts[0])
            if node:
                node.enabled = item.checkState(0) == Qt.Checked
            return
        if len(parts) == 2 and column == 0:
            # message enable checkbox
            node = self._simulator.get_node(parts[0])
            if node and parts[1] in node.messages:
                node.messages[parts[1]].enabled = item.checkState(0) == Qt.Checked
            return
        if len(parts) != 3:
            return

        node_name, msg_name, sig_name = parts
        node = self._simulator.get_node(node_name)
        if not node or msg_name not in node.messages:
            return
        sim_msg = node.messages[msg_name]

        if column == COL_VALUE:
            try:
                sim_msg.set_signal(sig_name, float(item.text(COL_VALUE)))
                item.setForeground(COL_VALUE, QBrush())
            except ValueError:
                item.setForeground(COL_VALUE, QBrush(QColor(255, 90, 90)))
        elif column == COL_EXPR:
            expr = item.text(COL_EXPR).strip()
            sim_msg.set_expression(sig_name, expr or None)

    # ------------------------------------------------------------- control

    def _on_start_toggle(self, checked: bool):
        if checked:
            self._simulator.start()
            self._start_btn.setText("Stop Simulation")
        else:
            self._simulator.stop()
            self._start_btn.setText("Start Simulation")

    def _refresh_tx_counts(self):
        total = 0
        for i in range(self._tree.topLevelItemCount()):
            node_item = self._tree.topLevelItem(i)
            node_name = node_item.data(0, Qt.UserRole)
            node = self._simulator.get_node(node_name)
            if not node:
                continue
            for j in range(node_item.childCount()):
                msg_item = node_item.child(j)
                msg_name = str(msg_item.data(0, Qt.UserRole)).split(":")[-1]
                sim_msg = node.messages.get(msg_name)
                if sim_msg:
                    msg_item.setText(5, str(sim_msg.tx_count))
                    total += sim_msg.tx_count
        self._tx_label.setText(f"TX: {total}")

    def is_simulating(self) -> bool:
        return self._simulator.is_running()
