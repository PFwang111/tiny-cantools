"""Test Automation Panel - GUI for defining and running validation scenarios."""

import logging
from typing import Optional

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QGroupBox,
    QLabel, QLineEdit, QPushButton, QComboBox, QSpinBox, QDoubleSpinBox,
    QTableWidget, QTableWidgetItem, QHeaderView, QTextEdit,
    QSplitter, QMessageBox, QFileDialog, QProgressBar, QCheckBox,
    QDialog, QDialogButtonBox
)
from PySide6.QtCore import Qt, Signal, QThread

from src.test_orchestrator import TestOrchestrator, TestScenario, ValidationRule
from src.validator.validation_engine import ValidationResult

logger = logging.getLogger(__name__)


class TestScenarioDialog(QDialog):
    """Dialog for editing test scenario parameters."""
    
    def __init__(self, parent=None, scenario=None):
        super().__init__(parent)
        self.setWindowTitle("Test Scenario Configuration")
        self.setMinimumWidth(500)
        self._scenario = scenario
        self._setup_ui()
        
    def _setup_ui(self):
        layout = QVBoxLayout(self)
        
        # Scenario info
        form = QFormLayout()
        self._name = QLineEdit(self._scenario.name if self._scenario else "CCVS1_Speed_Test")
        self._description = QLineEdit(self._scenario.description if self._scenario else "")
        self._dbc_path = QLineEdit(self._scenario.dbc_file if self._scenario else "")
        self._btn_browse_dbc = QPushButton("Browse...")
        self._btn_browse_dbc.clicked.connect(self._browse_dbc)
        
        dbc_layout = QHBoxLayout()
        dbc_layout.addWidget(self._dbc_path)
        dbc_layout.addWidget(self._btn_browse_dbc)
        
        form.addRow("Name:", self._name)
        form.addRow("Description:", self._description)
        form.addRow("DBC File:", dbc_layout)
        layout.addLayout(form)
        
        # Bridge settings
        bridge_group = QGroupBox("Bridge Configuration")
        bridge_form = QFormLayout()
        self._bridge_type = QComboBox()
        self._bridge_type.addItems(["CyberRT (Apollo)", "ROS1", "ROS2", "CyberRT Stub"])
        self._bridge_channel = QLineEdit("/drivers/chassis")
        self._bridge_field = QLineEdit("speed_mps")
        
        bridge_form.addRow("Type:", self._bridge_type)
        bridge_form.addRow("Channel/Topic:", self._bridge_channel)
        bridge_form.addRow("Field:", self._bridge_field)
        bridge_group.setLayout(bridge_form)
        layout.addWidget(bridge_group)
        
        # Timing settings
        timing_group = QGroupBox("Timing")
        timing_form = QFormLayout()
        self._pre_delay = QDoubleSpinBox()
        self._pre_delay.setRange(0, 60)
        self._pre_delay.setValue(1.0)
        self._post_delay = QDoubleSpinBox()
        self._post_delay.setRange(0, 60)
        self._post_delay.setValue(3.0)
        self._send_interval = QDoubleSpinBox()
        self._send_interval.setRange(0.01, 10)
        self._send_interval.setValue(0.1)
        
        timing_form.addRow("Pre-delay (s):", self._pre_delay)
        timing_form.addRow("Post-delay (s):", self._post_delay)
        timing_form.addRow("Send interval (s):", self._send_interval)
        timing_group.setLayout(timing_form)
        layout.addWidget(timing_group)
        
        # Buttons
        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
    
    def _browse_dbc(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select DBC File", "", "DBC Files (*.dbc)")
        if path:
            self._dbc_path.setText(path)
    
    def get_scenario(self) -> TestScenario:
        """Return configured scenario."""
        bridge_type_map = {
            0: "cyberrt",
            1: "ros1",
            2: "ros2",
            3: "cyberrt_stub"
        }
        
        return TestScenario(
            name=self._name.text(),
            description=self._description.text(),
            dbc_file=self._dbc_path.text() or None,
            bridge_type=bridge_type_map.get(self._bridge_type.currentIndex(), "cyberrt"),
            listen_channel=self._bridge_channel.text(),
            listen_field=self._bridge_field.text(),
            pre_delay_sec=self._pre_delay.value(),
            post_delay_sec=self._post_delay.value(),
            send_interval_sec=self._send_interval.value()
        )


class TestRuleDialog(QDialog):
    """Dialog for editing validation rules."""
    
    def __init__(self, parent=None, rule=None):
        super().__init__(parent)
        self.setWindowTitle("Validation Rule")
        self.setMinimumWidth(500)
        self._rule = rule
        self._setup_ui()
        
    def _setup_ui(self):
        layout = QVBoxLayout(self)
        
        form = QFormLayout()
        self._name = QLineEdit(self._rule.name if self._rule else "VehicleSpeed_Mapping")
        self._description = QLineEdit(self._rule.description if self._rule else "")
        
        # CAN side
        self._can_id = QLineEdit(hex(self._rule.can_id) if self._rule and self._rule.can_id else "0x18FEF100")
        self._can_signal = QLineEdit(self._rule.can_signal if self._rule else "VehicleSpeed")
        self._can_transform = QLineEdit(self._rule.can_transform if self._rule else "x * 0.01")
        
        # Bridge side
        self._bridge_channel = QLineEdit(self._rule.bridge_channel if self._rule else "/drivers/chassis")
        self._bridge_field = QLineEdit(self._rule.bridge_field if self._rule else "speed_mps")
        
        # Validation criteria
        self._relation = QComboBox()
        self._relation.addItems(["equal", "proportional", "offset", "formula"])
        if self._rule:
            self._relation.setCurrentText(self._rule.expected_relation)
        
        self._formula = QLineEdit(self._rule.formula if self._rule else "abs(x * 0.277778 - y) < 0.1")
        self._tolerance_abs = QDoubleSpinBox()
        self._tolerance_abs.setRange(0, 1000)
        self._tolerance_abs.setValue(self._rule.tolerance_abs if self._rule else 0.1)
        self._tolerance_rel = QDoubleSpinBox()
        self._tolerance_rel.setRange(0, 1)
        self._tolerance_rel.setDecimals(3)
        self._tolerance_rel.setValue(self._rule.tolerance_rel if self._rule else 0.05)
        self._timeout = QDoubleSpinBox()
        self._timeout.setRange(0.1, 60)
        self._timeout.setValue(self._rule.timeout_sec if self._rule else 5.0)
        
        form.addRow("Rule Name:", self._name)
        form.addRow("Description:", self._description)
        form.addRow("CAN ID (hex):", self._can_id)
        form.addRow("CAN Signal:", self._can_signal)
        form.addRow("CAN Transform:", self._can_transform)
        form.addRow("Bridge Channel:", self._bridge_channel)
        form.addRow("Bridge Field:", self._bridge_field)
        form.addRow("Relation:", self._relation)
        form.addRow("Formula:", self._formula)
        form.addRow("Tolerance (abs):", self._tolerance_abs)
        form.addRow("Tolerance (rel):", self._tolerance_rel)
        form.addRow("Timeout (s):", self._timeout)
        
        layout.addLayout(form)
        
        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
    
    def get_rule(self) -> ValidationRule:
        """Return configured rule."""
        can_id = int(self._can_id.text(), 16) if self._can_id.text().startswith("0x") else \
                 int(self._can_id.text())
        
        return ValidationRule(
            name=self._name.text(),
            description=self._description.text(),
            can_id=can_id,
            can_signal=self._can_signal.text(),
            can_transform=self._can_transform.text() or None,
            bridge_channel=self._bridge_channel.text(),
            bridge_field=self._bridge_field.text(),
            expected_relation=self._relation.currentText(),
            formula=self._formula.text() or None,
            tolerance_abs=self._tolerance_abs.value(),
            tolerance_rel=self._tolerance_rel.value(),
            timeout_sec=self._timeout.value()
        )


class TestPanel(QWidget):
    """Test automation panel for GUI integration.
    
    Provides:
    - Scenario configuration (CAN bridge, timing, DBC)
    - Validation rule editor (CAN-to-Cyber/ROS mapping)
    - Test data points table (input values)
    - Real-time execution with progress
    - Results display and CSV export
    """
    
    # Signals for thread-safe GUI updates
    progress_signal = Signal(str, str)
    result_signal = Signal(str, str, str)  # rule_name, result, details
    test_complete_signal = Signal(dict)
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self._orchestrator: Optional[TestOrchestrator] = None
        self._scenario: Optional[TestScenario] = None
        self._rules: list[ValidationRule] = []
        self._setup_ui()
        
        # Connect signals
        self.progress_signal.connect(self._on_progress_update)
        self.result_signal.connect(self._on_result_update)
        self.test_complete_signal.connect(self._on_test_complete)
        
    def _setup_ui(self):
        layout = QVBoxLayout(self)
        
        # === Scenario Configuration ===
        scenario_group = QGroupBox("Test Scenario")
        scenario_layout = QHBoxLayout()
        
        self._scenario_label = QLabel("No scenario configured")
        self._btn_config_scenario = QPushButton("Configure Scenario")
        self._btn_config_scenario.clicked.connect(self._config_scenario)
        
        scenario_layout.addWidget(self._scenario_label)
        scenario_layout.addStretch()
        scenario_layout.addWidget(self._btn_config_scenario)
        scenario_group.setLayout(scenario_layout)
        layout.addWidget(scenario_group)
        
        # === Validation Rules ===
        rules_group = QGroupBox("Validation Rules")
        rules_layout = QVBoxLayout()
        
        self._rules_table = QTableWidget()
        self._rules_table.setColumnCount(6)
        self._rules_table.setHorizontalHeaderLabels([
            "Name", "CAN Signal", "Bridge Channel", "Field", "Relation", "Tolerance"
        ])
        self._rules_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self._rules_table.setSelectionBehavior(QTableWidget.SelectRows)
        self._rules_table.setSelectionMode(QTableWidget.SingleSelection)
        
        rules_btn_layout = QHBoxLayout()
        self._btn_add_rule = QPushButton("Add Rule")
        self._btn_edit_rule = QPushButton("Edit Rule")
        self._btn_remove_rule = QPushButton("Remove Rule")
        self._btn_add_rule.clicked.connect(self._add_rule)
        self._btn_edit_rule.clicked.connect(self._edit_rule)
        self._btn_remove_rule.clicked.connect(self._remove_rule)
        
        rules_btn_layout.addWidget(self._btn_add_rule)
        rules_btn_layout.addWidget(self._btn_edit_rule)
        rules_btn_layout.addWidget(self._btn_remove_rule)
        rules_btn_layout.addStretch()
        
        rules_layout.addWidget(self._rules_table)
        rules_layout.addLayout(rules_btn_layout)
        rules_group.setLayout(rules_layout)
        layout.addWidget(rules_group)
        
        # === Test Data Points ===
        data_group = QGroupBox("Test Data Points (CAN Input Values)")
        data_layout = QVBoxLayout()
        
        self._data_table = QTableWidget()
        self._data_table.setColumnCount(3)
        self._data_table.setHorizontalHeaderLabels([
            "CAN Value", "Expected Bridge Value", "Description"
        ])
        self._data_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        
        # Add default rows
        self._add_data_row("3600", "10.0", "36 km/h -> 10 m/s")
        self._add_data_row("7200", "20.0", "72 km/h -> 20 m/s")
        self._add_data_row("0", "0.0", "0 km/h")
        
        data_btn_layout = QHBoxLayout()
        self._btn_add_data = QPushButton("Add Data Point")
        self._btn_remove_data = QPushButton("Remove Data Point")
        self._btn_add_data.clicked.connect(self._add_data_dialog)
        self._btn_remove_data.clicked.connect(self._remove_data_row)
        
        data_btn_layout.addWidget(self._btn_add_data)
        data_btn_layout.addWidget(self._btn_remove_data)
        data_btn_layout.addStretch()
        
        data_layout.addWidget(self._data_table)
        data_layout.addLayout(data_btn_layout)
        data_group.setLayout(data_layout)
        layout.addWidget(data_group)
        
        # === Execution Controls ===
        exec_group = QGroupBox("Execution")
        exec_layout = QVBoxLayout()
        
        self._progress_bar = QProgressBar()
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(0)
        self._progress_bar.setTextVisible(True)
        
        btn_layout = QHBoxLayout()
        self._btn_run = QPushButton("Run Test")
        self._btn_run.setStyleSheet("QPushButton { background-color: #4CAF50; color: white; font-weight: bold; }")
        self._btn_stop = QPushButton("Stop")
        self._btn_stop.setEnabled(False)
        self._btn_export = QPushButton("Export Report")
        self._btn_export.setEnabled(False)
        
        self._btn_run.clicked.connect(self._run_test)
        self._btn_stop.clicked.connect(self._stop_test)
        self._btn_export.clicked.connect(self._export_report)
        
        btn_layout.addWidget(self._btn_run)
        btn_layout.addWidget(self._btn_stop)
        btn_layout.addWidget(self._btn_export)
        btn_layout.addStretch()
        
        exec_layout.addWidget(self._progress_bar)
        exec_layout.addLayout(btn_layout)
        exec_group.setLayout(exec_layout)
        layout.addWidget(exec_group)
        
        # === Results ===
        results_group = QGroupBox("Test Results")
        results_layout = QVBoxLayout()
        
        self._results_text = QTextEdit()
        self._results_text.setReadOnly(True)
        self._results_text.setPlaceholderText("Results will appear here after test execution...")
        
        results_layout.addWidget(self._results_text)
        results_group.setLayout(results_layout)
        layout.addWidget(results_group)
        
    def _add_data_row(self, can_val: str, expected: str, desc: str):
        """Add a row to the data table."""
        row = self._data_table.rowCount()
        self._data_table.insertRow(row)
        self._data_table.setItem(row, 0, QTableWidgetItem(can_val))
        self._data_table.setItem(row, 1, QTableWidgetItem(expected))
        self._data_table.setItem(row, 2, QTableWidgetItem(desc))
    
    def _add_data_dialog(self):
        """Add a new data point row."""
        self._add_data_row("0", "0.0", "")
        self._data_table.scrollToBottom()
    
    def _remove_data_row(self):
        """Remove selected data row."""
        row = self._data_table.currentRow()
        if row >= 0:
            self._data_table.removeRow(row)
    
    def _config_scenario(self):
        """Open scenario configuration dialog."""
        dialog = TestScenarioDialog(self, self._scenario)
        if dialog.exec() == QDialog.Accepted:
            self._scenario = dialog.get_scenario()
            self._scenario_label.setText(
                f"{self._scenario.name} ({self._scenario.bridge_type} -> {self._scenario.listen_channel})"
            )
    
    def _add_rule(self):
        """Add a new validation rule."""
        dialog = TestRuleDialog(self)
        if dialog.exec() == QDialog.Accepted:
            rule = dialog.get_rule()
            self._rules.append(rule)
            self._refresh_rules_table()
    
    def _edit_rule(self):
        """Edit selected rule."""
        row = self._rules_table.currentRow()
        if 0 <= row < len(self._rules):
            dialog = TestRuleDialog(self, self._rules[row])
            if dialog.exec() == QDialog.Accepted:
                self._rules[row] = dialog.get_rule()
                self._refresh_rules_table()
    
    def _remove_rule(self):
        """Remove selected rule."""
        row = self._rules_table.currentRow()
        if 0 <= row < len(self._rules):
            self._rules.pop(row)
            self._refresh_rules_table()
    
    def _refresh_rules_table(self):
        """Refresh rules table display."""
        self._rules_table.setRowCount(len(self._rules))
        for i, rule in enumerate(self._rules):
            self._rules_table.setItem(i, 0, QTableWidgetItem(rule.name))
            self._rules_table.setItem(i, 1, QTableWidgetItem(rule.can_signal or "-"))
            self._rules_table.setItem(i, 2, QTableWidgetItem(rule.bridge_channel))
            self._rules_table.setItem(i, 3, QTableWidgetItem(rule.bridge_field))
            self._rules_table.setItem(i, 4, QTableWidgetItem(rule.expected_relation))
            self._rules_table.setItem(i, 5, QTableWidgetItem(
                f"±{rule.tolerance_abs} / ±{rule.tolerance_rel*100:.0f}%"
            ))
    
    def _run_test(self):
        """Execute test scenario."""
        if not self._scenario:
            QMessageBox.warning(self, "No Scenario", "Please configure a test scenario first.")
            return
        
        if not self._rules:
            QMessageBox.warning(self, "No Rules", "Please add at least one validation rule.")
            return
        
        # Build CAN messages from data table
        can_messages = []
        for row in range(self._data_table.rowCount()):
            can_val = self._data_table.item(row, 0).text()
            try:
                can_val = float(can_val)
            except ValueError:
                can_val = int(can_val, 16) if can_val.startswith("0x") else int(can_val)
            
            # Use first rule's CAN ID and signal
            if self._rules:
                rule = self._rules[0]
                msg_def = {
                    "id": rule.can_id,
                    "signals": {rule.can_signal: can_val},
                    "repeat": 1,
                    "interval": 0.0
                }
                can_messages.append(msg_def)
        
        self._scenario.can_messages = can_messages
        
        # Setup orchestrator
        self._orchestrator = TestOrchestrator()
        
        # Progress callback (will be called from worker thread, so we emit signals)
        def progress_cb(stage, msg):
            self.progress_signal.emit(stage, msg)
        
        self._orchestrator.set_progress_callback(progress_cb)
        
        # Setup CAN
        if not self._orchestrator.setup_can(
            interface="socketcan",
            channel="vcan0",
            dbc_file=self._scenario.dbc_file,
            use_virtual=True
        ):
            QMessageBox.critical(self, "CAN Error", 
                                 "Failed to setup CAN interface. Make sure vcan0 is available.")
            return
        
        # Setup bridge
        prefer_stub = self._scenario.bridge_type.endswith("_stub")
        bridge_type = self._scenario.bridge_type.replace("_stub", "")
        if not self._orchestrator.setup_bridge(bridge_type, prefer_stub=prefer_stub):
            QMessageBox.warning(self, "Bridge Warning", 
                                "Using stub bridge (real middleware not available).")
        
        # Add rules
        for rule in self._rules:
            self._orchestrator.add_validation_rule(rule)
        
        # Run in background thread
        self._btn_run.setEnabled(False)
        self._btn_stop.setEnabled(True)
        self._btn_export.setEnabled(False)
        self._results_text.clear()
        self._progress_bar.setValue(0)
        
        self._worker = TestWorker(self._orchestrator, self._scenario)
        self._worker.progress.connect(self._on_worker_progress)
        self._worker.result.connect(self._on_worker_result)
        self._worker.finished.connect(self._on_worker_finished)
        self._worker.start()
    
    def _on_worker_progress(self, stage: str, msg: str):
        """Handle worker progress updates."""
        self.progress_signal.emit(stage, msg)
    
    def _on_worker_result(self, rule_name: str, result: str, details: str):
        """Handle worker result updates."""
        self.result_signal.emit(rule_name, result, details)
    
    def _on_worker_finished(self, report: dict):
        """Handle worker completion."""
        self.test_complete_signal.emit(report)
    
    def _on_progress_update(self, stage: str, msg: str):
        """Thread-safe progress update."""
        self._results_text.append(f"[{stage}] {msg}")
        
        # Update progress bar based on stage
        stage_progress = {
            "setup": 10, "pre_delay": 20, "send": 50, 
            "wait": 70, "report": 90, "complete": 100
        }
        self._progress_bar.setValue(stage_progress.get(stage, 0))
    
    def _on_result_update(self, rule_name: str, result: str, details: str):
        """Thread-safe result update."""
        icon = "✅" if result == "PASS" else "❌" if result == "FAIL" else "⏱️"
        self._results_text.append(f"{icon} {rule_name}: {result} - {details}")
    
    def _on_test_complete(self, report: dict):
        """Handle test completion."""
        summary = report.get('summary', {})
        self._results_text.append("\n" + "=" * 50)
        self._results_text.append(f"TEST COMPLETE: {summary.get('passed', 0)}/{summary.get('total', 0)} passed ({summary.get('pass_rate', 0):.1f}%)")
        
        self._btn_run.setEnabled(True)
        self._btn_stop.setEnabled(False)
        self._btn_export.setEnabled(True)
        self._progress_bar.setValue(100)
    
    def _stop_test(self):
        """Stop running test."""
        if self._orchestrator:
            self._orchestrator.stop()
        if hasattr(self, '_worker') and self._worker.isRunning():
            self._worker.terminate()
        self._btn_run.setEnabled(True)
        self._btn_stop.setEnabled(False)
    
    def _export_report(self):
        """Export test report to CSV."""
        if not self._orchestrator:
            return
        
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Report", "test_report.csv", "CSV Files (*.csv);;JSON Files (*.json)"
        )
        if path:
            fmt = "csv" if path.endswith(".csv") else "json"
            if self._orchestrator.export_report(path, fmt):
                QMessageBox.information(self, "Export Success", f"Report exported to:\n{path}")
            else:
                QMessageBox.critical(self, "Export Failed", "Failed to export report.")
    
    def cleanup(self):
        """Clean up resources."""
        if hasattr(self, '_worker') and self._worker.isRunning():
            self._worker.terminate()
            self._worker.wait(1000)
        if self._orchestrator:
            self._orchestrator.cleanup()


class TestWorker(QThread):
    """Background worker for test execution."""
    
    progress = Signal(str, str)
    result = Signal(str, str, str)
    finished = Signal(dict)
    
    def __init__(self, orchestrator: TestOrchestrator, scenario: TestScenario):
        super().__init__()
        self._orchestrator = orchestrator
        self._scenario = scenario
        
    def run(self):
        """Execute test in background thread."""
        # Connect orchestrator progress to signals
        def progress_cb(stage, msg):
            self.progress.emit(stage, msg)
        
        self._orchestrator.set_progress_callback(progress_cb)
        
        # Set up result callback
        def result_cb(record):
            self.result.emit(
                record.rule_name,
                record.result.value,
                f"CAN={record.can_value}, Bridge={record.bridge_value}"
            )
        
        self._orchestrator.get_validator().set_result_callback(result_cb)
        
        # Run test
        report = self._orchestrator.run_scenario(self._scenario)
        self.finished.emit(report)
