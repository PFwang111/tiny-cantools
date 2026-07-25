"""ECU node simulator panel (SIM-001).

Pick DBC sender nodes, edit their signal values live, and run periodic
transmission. Expressions over other signals (safe eval) drive linked
signals. TX frames go to the CAN bus when connected and always appear in
the trace as TX frames, so simulation is demoable offline.

Fault injection (Phase 5.2): right-click a message row to drop / freeze /
randomize / bit-flip its frames at a configurable rate.
"""

import logging
from typing import Dict, Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QBrush
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QComboBox, QTreeWidget,
    QTreeWidgetItem, QHeaderView, QLabel, QSplitter, QMessageBox, QDialog,
    QFormLayout, QDoubleSpinBox, QSpinBox, QDialogButtonBox, QMenu
)

from ..core.simulator import NodeSimulator, SimulatedMessage, FaultConfig

logger = logging.getLogger(__name__)

COL_VALUE = 2
COL_EXPR = 4


class _FaultDialog(QDialog):
    """Configure fault injection for one simulated message."""

    def __init__(self, msg_name: str, fault: Optional[FaultConfig], parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Fault Injection: {msg_name}")
        layout = QFormLayout(self)

        self._mode = QComboBox()
        self._mode.addItems(list(FaultConfig.MODES))
        if fault:
            self._mode.setCurrentText(fault.mode)
        layout.addRow("Mode:", self._mode)

        self._rate = QDoubleSpinBox()
        self._rate.setRange(0.0, 100.0)
        self._rate.setSuffix(" %")
        self._rate.setValue((fault.rate * 100.0) if fault else 100.0)
        layout.addRow("Rate:", self._rate)

        self._bit = QSpinBox()
        self._bit.setRange(0, 511)
        self._bit.setValue(fault.bit if fault else 0)
        layout.addRow("Bit (bitflip):", self._bit)

        self._cycle_factor = QDoubleSpinBox()
        self._cycle_factor.setRange(0.1, 100.0)
        self._cycle_factor.setValue(fault.cycle_factor if fault else 2.0)
        layout.addRow("Cycle factor:", self._cycle_factor)

        self._duration = QDoubleSpinBox()
        self._duration.setRange(0.0, 3600.0)
        self._duration.setSuffix(" s")
        self._duration.setSpecialValueText("Until cleared")
        self._duration.setValue(fault.duration_s if fault else 0.0)
        layout.addRow("Duration:", self._duration)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def fault(self) -> FaultConfig:
        return FaultConfig(
            mode=self._mode.currentText(),
            rate=self._rate.value() / 100.0,
            bit=self._bit.value(),
            cycle_factor=self._cycle_factor.value(),
            duration_s=self._duration.value(),
        )


class _RuleDialog(QDialog):
    """Add an event-response rule (SIM-005)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add Event Rule")
        from PySide6.QtWidgets import QLineEdit
        layout = QFormLayout(self)

        self._trigger_id = QLineEdit("0x18FF2624")
        layout.addRow("Trigger ID (hex):", self._trigger_id)

        self._condition = QLineEdit("")
        self._condition.setPlaceholderText("optional, e.g. Autopilot_Button == 1")
        layout.addRow("Condition:", self._condition)

        self._action = QComboBox()
        self._action.addItems(["set", "send"])
        layout.addRow("Action:", self._action)

        self._target = QLineEdit("")
        self._target.setPlaceholderText("Node.Msg.Signal (for set)")
        layout.addRow("Target:", self._target)

        self._value = QDoubleSpinBox()
        self._value.setRange(-1e9, 1e9)
        self._value.setDecimals(3)
        self._value.setValue(1.0)
        layout.addRow("Value:", self._value)

        self._send_id = QLineEdit("0x18FFE4A0")
        layout.addRow("Send ID (hex):", self._send_id)

        self._send_data = QLineEdit("01 00 00 00 00 00 00 00")
        layout.addRow("Send data (hex):", self._send_data)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def rule(self):
        from ..core.simulator import EventRule
        trigger = int(self._trigger_id.text().strip(), 16)
        send_id = int(self._send_id.text().strip(), 16)
        data = bytes(int(b, 16) for b in self._send_data.text().split() if b)
        return EventRule(
            trigger_id=trigger,
            condition=self._condition.text().strip(),
            action=self._action.currentText(),
            target=self._target.text().strip(),
            value=self._value.value(),
            send_id=send_id,
            send_data=data,
            send_extended=send_id > 0x7FF,
        )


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
        self._tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self._tree.customContextMenuRequested.connect(self._show_context_menu)
        layout.addWidget(self._tree)

        hint = QLabel("Double-click Value to edit; Expression e.g. EEC1_EngSpd * 0.003; right-click msg for faults")
        hint.setStyleSheet("color: #888;")
        layout.addWidget(hint)

        # Event rules (SIM-005) + write history (SIM-004)
        bottom = QHBoxLayout()

        rules_box = QVBoxLayout()
        rules_header = QHBoxLayout()
        rules_header.addWidget(QLabel("Event Rules:"))
        add_rule_btn = QPushButton("Add")
        add_rule_btn.clicked.connect(self._on_add_rule)
        rules_header.addWidget(add_rule_btn)
        remove_rule_btn = QPushButton("Remove")
        remove_rule_btn.clicked.connect(self._on_remove_rule)
        rules_header.addWidget(remove_rule_btn)
        rules_header.addStretch()
        rules_box.addLayout(rules_header)
        self._rules_tree = QTreeWidget()
        self._rules_tree.setHeaderLabels(["Trigger", "Condition", "Action", "Target", "Fired"])
        self._rules_tree.setRootIsDecorated(False)
        self._rules_tree.setMaximumHeight(110)
        rules_box.addWidget(self._rules_tree)
        bottom.addLayout(rules_box, 1)

        history_box = QVBoxLayout()
        history_box.addWidget(QLabel("Signal Write History:"))
        self._history = QTreeWidget()
        self._history.setHeaderLabels(["Time", "Write"])
        self._history.setRootIsDecorated(False)
        self._history.setMaximumHeight(110)
        history_box.addWidget(self._history)
        bottom.addLayout(history_box, 1)

        layout.addLayout(bottom)

        self._simulator.on("signal_written", self._on_signal_written)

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

    # -------------------------------------------------------- fault inject

    def _show_context_menu(self, pos):
        item = self._tree.itemAt(pos)
        if not item:
            return
        parts = str(item.data(0, Qt.UserRole) or "").split(":")
        if len(parts) != 2:  # only message rows carry faults
            return
        node = self._simulator.get_node(parts[0])
        if not node or parts[1] not in node.messages:
            return
        sim_msg = node.messages[parts[1]]

        menu = QMenu(self)
        fault_action = menu.addAction("Inject fault...")
        clear_action = menu.addAction("Clear fault")
        clear_action.setEnabled(sim_msg.fault is not None)
        action = menu.exec(self._tree.viewport().mapToGlobal(pos))

        if action == fault_action:
            dialog = _FaultDialog(sim_msg.name, sim_msg.fault, self)
            if dialog.exec() == QDialog.Accepted:
                sim_msg.fault = dialog.fault()
                sim_msg._frozen_data = None
                self._mark_fault(item, sim_msg)
        elif action == clear_action:
            sim_msg.fault = None
            sim_msg._frozen_data = None
            self._mark_fault(item, sim_msg)

    def _mark_fault(self, item: QTreeWidgetItem, sim_msg: SimulatedMessage):
        """Visual indicator for faulted message rows."""
        if sim_msg.fault is not None:
            item.setText(5, f"{sim_msg.tx_count} FAULT")
            item.setForeground(0, QBrush(QColor(255, 120, 120)))
            item.setToolTip(0, f"Fault: {sim_msg.fault.mode} "
                               f"@ {sim_msg.fault.rate * 100:.0f}%")
        else:
            item.setText(5, str(sim_msg.tx_count))
            item.setForeground(0, QBrush())
            item.setToolTip(0, "")

    # ------------------------------------------------------- event rules

    def _on_add_rule(self):
        dialog = _RuleDialog(self)
        if dialog.exec() != QDialog.Accepted:
            return
        try:
            rule = dialog.rule()
        except ValueError as e:
            QMessageBox.warning(self, "Add Rule", f"Invalid input: {e}")
            return
        self._simulator.add_rule(rule)
        self._refresh_rules()

    def _on_remove_rule(self):
        items = self._rules_tree.selectedItems()
        if not items:
            return
        index = self._rules_tree.indexOfTopLevelItem(items[0])
        self._simulator.remove_rule(index)
        self._refresh_rules()

    def _refresh_rules(self):
        self._rules_tree.clear()
        for rule in self._simulator.get_rules():
            target = rule.target if rule.action == "set" else \
                f"0x{rule.send_id:X} [{len(rule.send_data)}B]"
            item = QTreeWidgetItem([
                f"0x{rule.trigger_id:X}",
                rule.condition or "(always)",
                rule.action,
                target,
                str(rule.fire_count),
            ])
            self._rules_tree.addTopLevelItem(item)

    def _on_signal_written(self, node: str, msg: str, signal: str, value: float):
        """SIM-004: append to the write history view (ring of 50)."""
        import time as _time
        item = QTreeWidgetItem([
            _time.strftime("%H:%M:%S"),
            f"{node}.{msg}.{signal} = {value:g}",
        ])
        self._history.insertTopLevelItem(0, item)
        while self._history.topLevelItemCount() > 50:
            self._history.takeTopLevelItem(self._history.topLevelItemCount() - 1)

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
