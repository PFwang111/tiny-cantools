"""Virtual control panel (Phase 5.3): buttons/toggles/sliders bound to
simulated signals.

Users add controls bound to Node.Message.Signal of a running simulation;
operating a control writes the signal value through the NodeSimulator.
Configurations persist in the project file.
"""

import logging
from typing import Dict, List, Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QPushButton, QComboBox,
    QLabel, QSlider, QGroupBox, QDialog, QFormLayout, QDoubleSpinBox,
    QDialogButtonBox, QToolButton, QScrollArea
)

from ..core.simulator import NodeSimulator

logger = logging.getLogger(__name__)

CONTROL_TYPES = ("Button (momentary)", "Toggle", "Slider")


class _AddControlDialog(QDialog):
    """Configure a new signal-bound control."""

    def __init__(self, simulator: NodeSimulator, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add Control")
        self._simulator = simulator
        layout = QFormLayout(self)

        self._node = QComboBox()
        for node in simulator.get_nodes():
            self._node.addItem(node.name)
        layout.addRow("Node:", self._node)

        self._signal = QComboBox()
        layout.addRow("Signal:", self._signal)

        self._type = QComboBox()
        self._type.addItems(CONTROL_TYPES)
        layout.addRow("Type:", self._type)

        self._min = QDoubleSpinBox()
        self._min.setRange(-1e9, 1e9)
        self._min.setDecimals(3)
        self._min.setValue(0.0)
        layout.addRow("Min / off value:", self._min)

        self._max = QDoubleSpinBox()
        self._max.setRange(-1e9, 1e9)
        self._max.setDecimals(3)
        self._max.setValue(1.0)
        layout.addRow("Max / on value:", self._max)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

        self._node.currentTextChanged.connect(self._refresh_signals)
        self._refresh_signals(self._node.currentText())

    def _refresh_signals(self, node_name: str):
        self._signal.clear()
        node = self._simulator.get_node(node_name)
        if not node:
            return
        for msg in node.messages.values():
            for sig_name in msg.signal_values:
                self._signal.addItem(f"{msg.name}.{sig_name}")

    def config(self) -> Optional[dict]:
        node = self._node.currentText()
        sig = self._signal.currentText()
        if not node or not sig:
            return None
        return {
            "node": node,
            "signal": sig,  # "Msg.Signal"
            "type": self._type.currentText(),
            "min": self._min.value(),
            "max": self._max.value(),
        }


class ControlPanel(QWidget):
    """Dockable panel of signal-bound virtual controls."""

    MAX_COLS = 3

    def __init__(self, simulator: NodeSimulator, parent=None):
        super().__init__(parent)
        self._simulator = simulator
        self._controls: List[dict] = []
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        row = QHBoxLayout()
        add_btn = QPushButton("Add Control...")
        add_btn.clicked.connect(self._on_add_control)
        row.addWidget(add_btn)
        row.addStretch()
        self._hint = QLabel("Add a simulated node first (Node Simulator tab)")
        self._hint.setStyleSheet("color: #888;")
        row.addWidget(self._hint)
        layout.addLayout(row)

        self._grid_host = QWidget()
        self._grid = QGridLayout(self._grid_host)
        self._grid.setSpacing(6)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self._grid_host)
        layout.addWidget(scroll)

    # ------------------------------------------------------------- controls

    def _on_add_control(self):
        if not self._simulator.get_nodes():
            self._hint.setText("Add a simulated node first (Node Simulator tab)")
            return
        dialog = _AddControlDialog(self._simulator, self)
        if dialog.exec() == QDialog.Accepted:
            cfg = dialog.config()
            if cfg:
                self.add_control(cfg)

    def add_control(self, cfg: dict) -> bool:
        """Add a control from a config dict (see _AddControlDialog.config)."""
        widget = self._build_control(cfg)
        if widget is None:
            return False
        self._controls.append({"cfg": cfg, "widget": widget})
        self._relayout()
        return True

    def _build_control(self, cfg: dict) -> Optional[QWidget]:
        node = self._simulator.get_node(cfg["node"])
        if node is None:
            return None
        msg_name, sig_name = cfg["signal"].split(".", 1)
        sim_msg = node.messages.get(msg_name)
        if sim_msg is None or sig_name not in sim_msg.signal_values:
            return None

        box = QGroupBox(sig_name)
        box.setToolTip(f"{cfg['node']}.{cfg['signal']}")
        vbox = QVBoxLayout(box)
        vbox.setSpacing(2)

        # Remove button
        close = QToolButton()
        close.setText("✕")
        close.setAutoRaise(True)
        close.clicked.connect(lambda: self._remove_control(box))
        header = QHBoxLayout()
        header.addStretch()
        header.addWidget(close)
        vbox.addLayout(header)

        ctype = cfg["type"]
        lo, hi = float(cfg["min"]), float(cfg["max"])

        if ctype == "Toggle":
            toggle = QPushButton(f"off ({lo:g})")
            toggle.setCheckable(True)
            toggle.toggled.connect(
                lambda checked, b=toggle: self._on_toggle(cfg, b, checked, lo, hi)
            )
            vbox.addWidget(toggle)
        elif ctype == "Slider":
            value_label = QLabel(f"{lo:g}")
            value_label.setAlignment(Qt.AlignCenter)
            slider = QSlider(Qt.Horizontal)
            slider.setRange(0, 1000)
            slider.setValue(0)
            slider.valueChanged.connect(
                lambda v, lbl=value_label: self._on_slider(cfg, lbl, v, lo, hi)
            )
            vbox.addWidget(slider)
            vbox.addWidget(value_label)
        else:  # Button (momentary)
            button = QPushButton(f"press ({hi:g})")
            button.pressed.connect(lambda: self._write(cfg, hi))
            button.released.connect(lambda: self._write(cfg, lo))
            vbox.addWidget(button)

        box.setMinimumWidth(150)
        return box

    def _on_toggle(self, cfg, button, checked, lo, hi):
        value = hi if checked else lo
        if button is not None:
            button.setText(f"{'on' if checked else 'off'} ({value:g})")
        self._write(cfg, value)

    def _on_slider(self, cfg, label, raw, lo, hi):
        value = lo + (hi - lo) * raw / 1000.0
        label.setText(f"{value:.2f}")
        self._write(cfg, value)

    def _write(self, cfg: dict, value: float):
        node = self._simulator.get_node(cfg["node"])
        if node is None:
            return
        msg_name, sig_name = cfg["signal"].split(".", 1)
        sim_msg = node.messages.get(msg_name)
        if sim_msg:
            sim_msg.set_signal(sig_name, value)

    def _remove_control(self, widget: QWidget):
        self._controls = [c for c in self._controls if c["widget"] is not widget]
        widget.setParent(None)
        widget.deleteLater()
        self._relayout()

    def _relayout(self):
        for i, entry in enumerate(self._controls):
            self._grid.addWidget(
                entry["widget"], i // self.MAX_COLS, i % self.MAX_COLS
            )

    # ---------------------------------------------------------- persistence

    def get_config(self) -> List[dict]:
        return [c["cfg"] for c in self._controls]

    def apply_config(self, configs: List[dict]):
        for cfg in configs or []:
            try:
                self.add_control(cfg)
            except Exception as e:
                logger.warning(f"Failed to restore control {cfg}: {e}")
