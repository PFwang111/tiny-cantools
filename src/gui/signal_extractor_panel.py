"""Signal Extractor Panel for CANalyzer - GUI for extracting DBC signals to CSV.

PySide6-dependent GUI panel. Integrates with MainWindow.
Uses the core SignalExtractor (pure Python, no Qt dependency).
"""

import logging
from pathlib import Path
from typing import List, Optional, Set

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QLineEdit, QTreeWidget, QTreeWidgetItem, QProgressBar,
    QFileDialog, QMessageBox, QGroupBox, QCheckBox,
    QAbstractItemView
)

from ..core.dbc_manager import DBCManager
from ..core.signal_extractor import SignalExtractor, ExtractConfig

logger = logging.getLogger(__name__)


class ExtractionWorker(QThread):
    """Background worker for signal extraction to keep GUI responsive."""

    progress = Signal(float, int, int)  # progress_pct, msg_count, row_count
    finished_success = Signal(dict)     # result dict
    finished_error = Signal(str)

    def __init__(self, config: ExtractConfig):
        super().__init__()
        self._config = config
        self._cancelled = False

    def run(self):
        try:
            extractor = SignalExtractor()
            result = extractor.extract(
                self._config,
                progress_callback=self._on_progress
            )
            if not self._cancelled:
                self.finished_success.emit(result)
        except Exception as e:
            logger.exception("Extraction failed")
            self.finished_error.emit(str(e))

    def _on_progress(self, progress_pct, msg_count, row_count):
        if not self._cancelled:
            self.progress.emit(progress_pct, msg_count, row_count)

    def cancel(self):
        self._cancelled = True


class SignalExtractorPanel(QWidget):
    """Panel for selecting signals and extracting them from CAN logs to CSV."""

    # Signal emitted when extraction completes successfully
    extraction_completed = Signal(str, int, int)  # csv_path, messages, rows

    def __init__(self, dbc_manager: DBCManager, parent=None):
        super().__init__(parent)
        self._dbc_manager = dbc_manager
        self._worker: Optional[ExtractionWorker] = None
        self._selected_signals: Set[str] = set()

        self._setup_ui()
        self._refresh_signal_list()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        # === File Selection Group ===
        file_group = QGroupBox("File Selection")
        file_layout = QVBoxLayout(file_group)

        # Log file
        log_layout = QHBoxLayout()
        log_layout.addWidget(QLabel("Log File:"))
        self._log_path_edit = QLineEdit()
        self._log_path_edit.setPlaceholderText("Select ASC or BLF file...")
        self._log_path_edit.setReadOnly(True)
        log_layout.addWidget(self._log_path_edit)

        self._browse_log_btn = QPushButton("Browse...")
        self._browse_log_btn.clicked.connect(self._browse_log_file)
        log_layout.addWidget(self._browse_log_btn)
        file_layout.addLayout(log_layout)

        # Output CSV
        csv_layout = QHBoxLayout()
        csv_layout.addWidget(QLabel("Output CSV:"))
        self._csv_path_edit = QLineEdit()
        self._csv_path_edit.setPlaceholderText("Select output CSV file...")
        self._csv_path_edit.setReadOnly(True)
        csv_layout.addWidget(self._csv_path_edit)

        self._browse_csv_btn = QPushButton("Browse...")
        self._browse_csv_btn.clicked.connect(self._browse_csv_file)
        csv_layout.addWidget(self._browse_csv_btn)
        file_layout.addLayout(csv_layout)

        layout.addWidget(file_group)

        # === Signal Selection Group ===
        signal_group = QGroupBox("Signal Selection")
        signal_layout = QVBoxLayout(signal_group)

        # Toolbar
        toolbar = QHBoxLayout()
        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("Search signals...")
        self._search_edit.textChanged.connect(self._filter_signals)
        toolbar.addWidget(self._search_edit)

        self._select_all_btn = QPushButton("Select All")
        self._select_all_btn.clicked.connect(self._select_all_signals)
        toolbar.addWidget(self._select_all_btn)

        self._deselect_all_btn = QPushButton("Deselect All")
        self._deselect_all_btn.clicked.connect(self._deselect_all_signals)
        toolbar.addWidget(self._deselect_all_btn)

        self._refresh_btn = QPushButton("Refresh")
        self._refresh_btn.clicked.connect(self._refresh_signal_list)
        toolbar.addWidget(self._refresh_btn)

        signal_layout.addLayout(toolbar)

        # Signal tree
        self._signal_tree = QTreeWidget()
        self._signal_tree.setHeaderLabels(["Signal", "Message", "Database", "Details"])
        self._signal_tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self._signal_tree.setColumnWidth(0, 180)
        self._signal_tree.setColumnWidth(1, 150)
        self._signal_tree.setColumnWidth(2, 100)
        self._signal_tree.setColumnWidth(3, 200)
        self._signal_tree.itemChanged.connect(self._on_signal_item_changed)
        signal_layout.addWidget(self._signal_tree)

        # Selection count
        self._selection_label = QLabel("0 signals selected")
        signal_layout.addWidget(self._selection_label)

        layout.addWidget(signal_group)

        # === Options Group ===
        options_group = QGroupBox("Output Options")
        options_layout = QHBoxLayout(options_group)

        self._opt_raw = QCheckBox("Include Raw Value")
        self._opt_raw.setChecked(True)
        options_layout.addWidget(self._opt_raw)

        self._opt_unit = QCheckBox("Include Unit")
        self._opt_unit.setChecked(True)
        options_layout.addWidget(self._opt_unit)

        self._opt_enum = QCheckBox("Include Enum Value")
        self._opt_enum.setChecked(True)
        options_layout.addWidget(self._opt_enum)

        self._opt_msg_name = QCheckBox("Include Message Name")
        self._opt_msg_name.setChecked(False)
        options_layout.addWidget(self._opt_msg_name)

        self._opt_can_id = QCheckBox("Include CAN ID")
        self._opt_can_id.setChecked(False)
        options_layout.addWidget(self._opt_can_id)

        options_layout.addStretch()
        layout.addWidget(options_group)

        # === Progress & Actions ===
        action_layout = QHBoxLayout()

        self._progress = QProgressBar()
        self._progress.setRange(0, 100)
        self._progress.setValue(0)
        self._progress.setTextVisible(True)
        action_layout.addWidget(self._progress, stretch=1)

        self._extract_btn = QPushButton("▶ Extract to CSV")
        self._extract_btn.setToolTip("Start signal extraction")
        self._extract_btn.clicked.connect(self._start_extraction)
        action_layout.addWidget(self._extract_btn)

        self._cancel_btn = QPushButton("⏹ Cancel")
        self._cancel_btn.setToolTip("Cancel ongoing extraction")
        self._cancel_btn.clicked.connect(self._cancel_extraction)
        self._cancel_btn.setEnabled(False)
        action_layout.addWidget(self._cancel_btn)

        layout.addLayout(action_layout)

        # Status
        self._status_label = QLabel("Ready")
        layout.addWidget(self._status_label)

        layout.addStretch()

    # === Signal List Management ===

    def _refresh_signal_list(self):
        """Populate signal tree from loaded DBC databases."""
        self._signal_tree.clear()
        self._selected_signals.clear()
        self._update_selection_label()

        # Get signals from the existing DBCManager
        signals = self._dbc_manager.get_all_signals()
        if not signals:
            item = QTreeWidgetItem(["No DBC loaded", "", "", "Load a DBC file to see signals"])
            item.setFlags(item.flags() & ~Qt.ItemIsUserCheckable)
            self._signal_tree.addTopLevelItem(item)
            return

        # Group by message
        msg_map: dict = {}
        for db_name, msg_name, sig in signals:
            key = (db_name, msg_name)
            if key not in msg_map:
                msg_map[key] = []
            msg_map[key].append(sig)

        for (db_name, msg_name), sigs in sorted(msg_map.items()):
            msg_item = QTreeWidgetItem([msg_name, "", db_name, f"{len(sigs)} signals"])
            msg_item.setFlags(msg_item.flags() & ~Qt.ItemIsUserCheckable)
            msg_item.setFont(0, QFont("Arial", 9, QFont.Bold))
            self._signal_tree.addTopLevelItem(msg_item)

            for sig in sorted(sigs, key=lambda s: s.name):
                full_name = f"{msg_name}.{sig.name}"
                unit = getattr(sig, 'unit', '') or ''
                scale = getattr(sig, 'scale', 1.0)
                offset = getattr(sig, 'offset', 0.0)
                min_v = getattr(sig, 'minimum', None)
                max_v = getattr(sig, 'maximum', None)
                range_str = f"[{min_v},{max_v}]" if min_v is not None and max_v is not None else ""
                detail = f"{sig.start}:{sig.length}bit, scale={scale}, offset={offset} {unit} {range_str}"

                sig_item = QTreeWidgetItem([sig.name, msg_name, db_name, detail])
                sig_item.setFlags(sig_item.flags() | Qt.ItemIsUserCheckable)
                sig_item.setCheckState(0, Qt.Unchecked)
                sig_item.setData(0, Qt.UserRole, full_name)
                msg_item.addChild(sig_item)

        self._signal_tree.expandAll()
        self._status_label.setText(f"{len(signals)} signals available from DBC")

    def _filter_signals(self, text: str):
        """Filter signal tree by search text."""
        text = text.lower()
        for i in range(self._signal_tree.topLevelItemCount()):
            msg_item = self._signal_tree.topLevelItem(i)
            msg_visible = False
            for j in range(msg_item.childCount()):
                sig_item = msg_item.child(j)
                sig_name = sig_item.text(0).lower()
                msg_name = sig_item.text(1).lower()
                db_name = sig_item.text(2).lower()
                match = text in sig_name or text in msg_name or text in db_name
                sig_item.setHidden(not match)
                if match:
                    msg_visible = True
            msg_item.setHidden(not msg_visible and text != "")

    def _on_signal_item_changed(self, item: QTreeWidgetItem, column: int):
        """Handle signal checkbox changes."""
        if column != 0:
            return
        full_name = item.data(0, Qt.UserRole)
        if not full_name:
            return

        if item.checkState(0) == Qt.Checked:
            self._selected_signals.add(full_name)
        else:
            self._selected_signals.discard(full_name)

        self._update_selection_label()

    def _update_selection_label(self):
        self._selection_label.setText(f"{len(self._selected_signals)} signal(s) selected")

    def _select_all_signals(self):
        """Select all visible signals."""
        for i in range(self._signal_tree.topLevelItemCount()):
            msg_item = self._signal_tree.topLevelItem(i)
            for j in range(msg_item.childCount()):
                sig_item = msg_item.child(j)
                if not sig_item.isHidden():
                    sig_item.setCheckState(0, Qt.Checked)

    def _deselect_all_signals(self):
        """Deselect all signals."""
        for i in range(self._signal_tree.topLevelItemCount()):
            msg_item = self._signal_tree.topLevelItem(i)
            for j in range(msg_item.childCount()):
                sig_item = msg_item.child(j)
                sig_item.setCheckState(0, Qt.Unchecked)

    # === File Browsing ===

    def _browse_log_file(self):
        filepath, _ = QFileDialog.getOpenFileName(
            self, "Select CAN Log File", "",
            "Log Files (*.asc *.blf);;ASC Files (*.asc);;BLF Files (*.blf);;All Files (*.*)"
        )
        if filepath:
            self._log_path_edit.setText(filepath)
            # Auto-suggest CSV output path
            if not self._csv_path_edit.text():
                csv_path = str(Path(filepath).with_suffix('.csv'))
                self._csv_path_edit.setText(csv_path)
            self._status_label.setText(f"Log file selected: {Path(filepath).name}")

    def _browse_csv_file(self):
        filepath, _ = QFileDialog.getSaveFileName(
            self, "Save CSV Output", "",
            "CSV Files (*.csv);;All Files (*.*)"
        )
        if filepath:
            if not filepath.lower().endswith('.csv'):
                filepath += '.csv'
            self._csv_path_edit.setText(filepath)

    # === Extraction ===

    def _start_extraction(self):
        """Start the signal extraction process."""
        log_path = self._log_path_edit.text().strip()
        csv_path = self._csv_path_edit.text().strip()
        selected = list(self._selected_signals)

        # Validation
        if not log_path:
            QMessageBox.warning(self, "Missing File", "Please select a CAN log file.")
            return
        if not csv_path:
            QMessageBox.warning(self, "Missing Output", "Please select an output CSV file.")
            return
        if not selected:
            QMessageBox.warning(self, "No Signals", "Please select at least one signal to extract.")
            return

        # Get DBC file path from the loaded DBCManager
        dbc_filepath = self._dbc_manager.get_first_database_path()
        if not dbc_filepath:
            QMessageBox.warning(self, "No DBC", "Please load a DBC file first.")
            return

        config = ExtractConfig(
            dbc_path=dbc_filepath,
            log_path=log_path,
            output_path=csv_path,
            signals=selected,
            include_raw=self._opt_raw.isChecked(),
            include_unit=self._opt_unit.isChecked(),
            include_enum=self._opt_enum.isChecked(),
            include_message_name=self._opt_msg_name.isChecked(),
            include_can_id=self._opt_can_id.isChecked(),
        )

        # Validate
        errors = config.validate()
        if errors:
            QMessageBox.warning(self, "Validation Error", "\n".join(errors))
            return

        # Start worker
        self._extract_btn.setEnabled(False)
        self._cancel_btn.setEnabled(True)
        self._progress.setValue(0)
        self._status_label.setText("Extracting...")

        self._worker = ExtractionWorker(config)
        self._worker.progress.connect(self._on_progress)
        self._worker.finished_success.connect(self._on_extraction_success)
        self._worker.finished_error.connect(self._on_extraction_error)
        self._worker.start()

    def _cancel_extraction(self):
        if self._worker:
            self._worker.cancel()
            self._status_label.setText("Cancelling...")

    def _on_progress(self, progress_pct: float, msg_count: int, row_count: int):
        pct = min(100, max(0, int(progress_pct)))
        self._progress.setValue(pct)
        self._status_label.setText(f"Processing... {msg_count} messages, {row_count} rows")

    def _on_extraction_success(self, result: dict):
        self._progress.setValue(100)
        self._extract_btn.setEnabled(True)
        self._cancel_btn.setEnabled(False)

        rows = result.get('rows_written', 0)
        msgs = result.get('messages_processed', 0)
        csv_path = self._csv_path_edit.text()

        self._status_label.setText(
            f"Done: {msgs} messages, {rows} signal rows extracted"
        )
        self.extraction_completed.emit(csv_path, msgs, rows)
        QMessageBox.information(
            self, "Extraction Complete",
            f"Successfully extracted {rows} signal rows from {msgs} messages.\n\n"
            f"Output: {csv_path}"
        )

    def _on_extraction_error(self, error: str):
        self._progress.setValue(0)
        self._extract_btn.setEnabled(True)
        self._cancel_btn.setEnabled(False)
        self._status_label.setText(f"Error: {error}")
        QMessageBox.critical(self, "Extraction Failed", f"Extraction failed:\n{error}")

    def on_dbc_loaded(self):
        """Called when a new DBC is loaded. Refresh signal list."""
        self._refresh_signal_list()

    def on_dbc_unloaded(self):
        """Called when a DBC is unloaded. Refresh signal list."""
        self._refresh_signal_list()
