"""Signal Extraction Dialog for CANalyzer - GUI for extracting DBC signals to CSV.

Uses PySide6. Depends on core.signal_extractor (pure Python, no Qt).
"""

import logging
from pathlib import Path
from typing import List, Optional, Tuple

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QProgressBar, QTextEdit, QFileDialog,
    QMessageBox, QGroupBox, QFormLayout, QSpinBox,
    QDoubleSpinBox, QCheckBox, QListWidget, QListWidgetItem,
    QAbstractItemView, QSplitter, QWidget
)

from ..core.signal_extractor import SignalExtractor, ExtractConfig
from ..core.dbc_manager import DBCManager

logger = logging.getLogger(__name__)


class ExtractionWorker(QThread):
    """Background worker thread for signal extraction (non-blocking GUI)."""

    progress = Signal(int, int, str)  # current, total, message
    finished_ok = Signal(int, int, list)  # msg_count, sig_count, errors
    finished_error = Signal(str)

    def __init__(self, config: ExtractConfig, parent=None):
        super().__init__(parent)
        self._config = config
        self._extractor = SignalExtractor()
        self._cancelled = False

    def run(self):
        try:
            # Attach progress callback that emits Qt signal
            self._config.progress_callback = self._on_progress
            result = self._extractor.extract(self._config)
            if not self._cancelled:
                if result.get('success'):
                    self.finished_ok.emit(
                        result.get('messages_processed', 0),
                        result.get('rows_written', 0),
                        []
                    )
                else:
                    errors = result.get('errors', [])
                    self.finished_error.emit(errors[0] if errors else "Extraction failed")
        except Exception as e:
            if not self._cancelled:
                self.finished_error.emit(str(e))

    def _on_progress(self, progress: float, msg_count: int, row_count: int):
        if not self._cancelled:
            self.progress.emit(int(progress), 100, f"Messages: {msg_count}, Rows: {row_count}")

    def cancel(self):
        self._cancelled = True
        self._extractor.cancel()
        self.wait(1000)


class SignalExtractionDialog(QDialog):
    """Dialog for configuring and running DBC signal extraction to CSV."""

    extraction_complete = Signal(str)  # output_filepath

    def __init__(self, dbc_manager: DBCManager, preselected_signals: List[Tuple[str, str, str]] = None,
                 parent=None):
        super().__init__(parent)
        self.setWindowTitle("Extract Signals to CSV")
        self.setMinimumSize(700, 550)
        self._dbc_manager = dbc_manager
        self._preselected = preselected_signals or []
        self._worker: Optional[ExtractionWorker] = None

        self._setup_ui()
        self._load_preselected_signals()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.setContentsMargins(12, 12, 12, 12)

        # === File Selection ===
        file_group = QGroupBox("Files")
        file_layout = QFormLayout(file_group)

        # DBC file
        dbc_layout = QHBoxLayout()
        self._dbc_edit = QLineEdit()
        self._dbc_edit.setPlaceholderText("Select DBC file...")
        dbc_layout.addWidget(self._dbc_edit)
        self._dbc_btn = QPushButton("Browse...")
        self._dbc_btn.clicked.connect(self._browse_dbc)
        dbc_layout.addWidget(self._dbc_btn)
        file_layout.addRow("DBC File:", dbc_layout)

        # Log file
        log_layout = QHBoxLayout()
        self._log_edit = QLineEdit()
        self._log_edit.setPlaceholderText("Select CAN log file (ASC or BLF)...")
        log_layout.addWidget(self._log_edit)
        self._log_btn = QPushButton("Browse...")
        self._log_btn.clicked.connect(self._browse_log)
        log_layout.addWidget(self._log_btn)
        file_layout.addRow("Log File:", log_layout)

        # Output file
        out_layout = QHBoxLayout()
        self._output_edit = QLineEdit()
        self._output_edit.setPlaceholderText("Select output CSV file...")
        out_layout.addWidget(self._output_edit)
        self._output_btn = QPushButton("Browse...")
        self._output_btn.clicked.connect(self._browse_output)
        out_layout.addWidget(self._output_btn)
        file_layout.addRow("Output CSV:", out_layout)

        layout.addWidget(file_group)

        # === Signal Selection ===
        splitter = QSplitter(Qt.Horizontal)

        # Left: available signals (from loaded DBCs)
        avail_widget = QWidget()
        avail_layout = QVBoxLayout(avail_widget)
        avail_layout.setContentsMargins(0, 0, 0, 0)
        avail_layout.addWidget(QLabel("Available Signals (from loaded DBCs):"))
        self._avail_list = QListWidget()
        self._avail_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self._avail_list.itemDoubleClicked.connect(self._add_selected_signal)
        avail_layout.addWidget(self._avail_list)
        self._load_available_signals()
        splitter.addWidget(avail_widget)

        # Middle: buttons
        btn_widget = QWidget()
        btn_layout = QVBoxLayout(btn_widget)
        btn_layout.setContentsMargins(4, 4, 4, 4)
        btn_layout.addStretch()
        self._add_btn = QPushButton("→")
        self._add_btn.setToolTip("Add selected signal(s)")
        self._add_btn.clicked.connect(self._add_selected_signal)
        btn_layout.addWidget(self._add_btn)
        self._add_all_btn = QPushButton("⇒")
        self._add_all_btn.setToolTip("Add all signals")
        self._add_all_btn.clicked.connect(self._add_all_signals)
        btn_layout.addWidget(self._add_all_btn)
        self._remove_btn = QPushButton("←")
        self._remove_btn.setToolTip("Remove selected signal(s)")
        self._remove_btn.clicked.connect(self._remove_selected_signal)
        btn_layout.addWidget(self._remove_btn)
        self._clear_btn = QPushButton("⇐")
        self._clear_btn.setToolTip("Clear all selected signals")
        self._clear_btn.clicked.connect(self._clear_selected_signals)
        btn_layout.addWidget(self._clear_btn)
        btn_layout.addStretch()
        splitter.addWidget(btn_widget)

        # Right: selected signals
        sel_widget = QWidget()
        sel_layout = QVBoxLayout(sel_widget)
        sel_layout.setContentsMargins(0, 0, 0, 0)
        sel_layout.addWidget(QLabel("Selected Signals (empty = extract all):"))
        self._sel_list = QListWidget()
        self._sel_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self._sel_list.itemDoubleClicked.connect(self._remove_selected_signal)
        sel_layout.addWidget(self._sel_list)
        splitter.addWidget(sel_widget)

        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(2, 2)
        layout.addWidget(splitter, stretch=1)

        # === Filters ===
        filter_group = QGroupBox("Filters")
        filter_layout = QHBoxLayout(filter_group)

        # Time range
        time_layout = QFormLayout()
        self._start_time_spin = QDoubleSpinBox()
        self._start_time_spin.setRange(0, 999999)
        self._start_time_spin.setDecimals(3)
        self._start_time_spin.setSuffix(" s")
        self._start_time_spin.setSpecialValueText("From start")
        self._start_time_spin.setValue(0)
        time_layout.addRow("Start time:", self._start_time_spin)

        self._end_time_spin = QDoubleSpinBox()
        self._end_time_spin.setRange(0, 999999)
        self._end_time_spin.setDecimals(3)
        self._end_time_spin.setSuffix(" s")
        self._end_time_spin.setSpecialValueText("To end")
        self._end_time_spin.setValue(0)
        time_layout.addRow("End time:", self._end_time_spin)
        filter_layout.addLayout(time_layout)

        # Channel filter
        ch_layout = QFormLayout()
        self._channel_spin = QSpinBox()
        self._channel_spin.setRange(-1, 99)
        self._channel_spin.setValue(-1)
        self._channel_spin.setSpecialValueText("All channels")
        ch_layout.addRow("Channel:", self._channel_spin)
        filter_layout.addLayout(ch_layout)

        filter_layout.addStretch()
        layout.addWidget(filter_group)

        # === Progress & Log ===
        self._progress = QProgressBar()
        self._progress.setRange(0, 100)
        self._progress.setValue(0)
        self._progress.setTextVisible(True)
        layout.addWidget(self._progress)

        self._log_edit_widget = QTextEdit()
        self._log_edit_widget.setReadOnly(True)
        self._log_edit_widget.setMaximumHeight(120)
        layout.addWidget(self._log_edit_widget)

        # === Buttons ===
        btn_bar = QHBoxLayout()
        btn_bar.addStretch()
        self._extract_btn = QPushButton("▶ Extract")
        self._extract_btn.setDefault(True)
        self._extract_btn.clicked.connect(self._on_extract)
        btn_bar.addWidget(self._extract_btn)

        self._cancel_btn = QPushButton("Cancel")
        self._cancel_btn.clicked.connect(self.reject)
        btn_bar.addWidget(self._cancel_btn)
        layout.addLayout(btn_bar)

    def _load_available_signals(self):
        """Populate available signals list from loaded DBC databases."""
        self._avail_list.clear()
        for db_name in self._dbc_manager.get_database_names():
            db = self._dbc_manager.get_database(db_name)
            if not db:
                continue
            for msg in db.messages:
                for sig in msg.signals:
                    display = f"{msg.name}.{sig.name}"
                    item = QListWidgetItem(display)
                    item.setData(Qt.UserRole, f"{msg.name}.{sig.name}")
                    item.setToolTip(f"Message: {msg.name}  |  Start: {sig.start}  |  Length: {sig.length}bit")
                    self._avail_list.addItem(item)

    def _load_preselected_signals(self):
        """Load preselected signals passed from DBC browser."""
        for db_name, msg_name, sig_name in self._preselected:
            display = f"{msg_name}.{sig_name}"
            item = QListWidgetItem(display)
            item.setData(Qt.UserRole, display)
            self._sel_list.addItem(item)

    def _browse_dbc(self):
        filepath, _ = QFileDialog.getOpenFileName(
            self, "Select DBC File", "", "DBC Files (*.dbc);;All Files (*.*)"
        )
        if filepath:
            self._dbc_edit.setText(filepath)
            # Also reload available signals if this DBC is not loaded yet
            if not self._dbc_manager.get_database_names():
                self._dbc_manager.load_database(filepath)
                self._load_available_signals()

    def _browse_log(self):
        filepath, _ = QFileDialog.getOpenFileName(
            self, "Select CAN Log File", "",
            "Log Files (*.asc *.blf);;ASC Files (*.asc);;BLF Files (*.blf);;All Files (*.*)"
        )
        if filepath:
            self._log_edit.setText(filepath)
            # Auto-suggest output filename
            if not self._output_edit.text():
                out = Path(filepath).with_suffix(".csv")
                self._output_edit.setText(str(out))

    def _browse_output(self):
        filepath, _ = QFileDialog.getSaveFileName(
            self, "Save CSV Output", "", "CSV Files (*.csv);;All Files (*.*)"
        )
        if filepath:
            if not filepath.lower().endswith(".csv"):
                filepath += ".csv"
            self._output_edit.setText(filepath)

    def _add_selected_signal(self):
        for item in self._avail_list.selectedItems():
            sig = item.data(Qt.UserRole)
            # Avoid duplicates
            exists = False
            for i in range(self._sel_list.count()):
                if self._sel_list.item(i).data(Qt.UserRole) == sig:
                    exists = True
                    break
            if not exists:
                new_item = QListWidgetItem(sig)
                new_item.setData(Qt.UserRole, sig)
                self._sel_list.addItem(new_item)

    def _add_all_signals(self):
        for i in range(self._avail_list.count()):
            item = self._avail_list.item(i)
            sig = item.data(Qt.UserRole)
            exists = False
            for j in range(self._sel_list.count()):
                if self._sel_list.item(j).data(Qt.UserRole) == sig:
                    exists = True
                    break
            if not exists:
                new_item = QListWidgetItem(sig)
                new_item.setData(Qt.UserRole, sig)
                self._sel_list.addItem(new_item)

    def _remove_selected_signal(self):
        for item in self._sel_list.selectedItems():
            self._sel_list.takeItem(self._sel_list.row(item))

    def _clear_selected_signals(self):
        self._sel_list.clear()

    def _get_selected_signals(self) -> List[str]:
        """Return list of 'Message.Signal' strings from selection list."""
        signals = []
        for i in range(self._sel_list.count()):
            item = self._sel_list.item(i)
            signals.append(item.data(Qt.UserRole))
        return signals

    def _on_extract(self):
        # Validate inputs
        dbc_file = self._dbc_edit.text().strip()
        log_file = self._log_edit.text().strip()
        output_file = self._output_edit.text().strip()

        if not dbc_file or not Path(dbc_file).exists():
            QMessageBox.warning(self, "Input Error", "Please select a valid DBC file.")
            return
        if not log_file or not Path(log_file).exists():
            QMessageBox.warning(self, "Input Error", "Please select a valid log file.")
            return
        if not output_file:
            QMessageBox.warning(self, "Input Error", "Please specify an output CSV file.")
            return

        # Build config
        config = ExtractConfig(
            dbc_path=dbc_file,
            log_path=log_file,
            output_path=output_file,
            signals=self._get_selected_signals(),
            all_signals=(self._sel_list.count() == 0),
            time_format='relative',
        )

        # Disable UI during extraction
        self._extract_btn.setEnabled(False)
        self._cancel_btn.setText("Abort")
        self._cancel_btn.clicked.disconnect()
        self._cancel_btn.clicked.connect(self._on_abort)
        self._log_edit_widget.clear()
        self._progress.setValue(0)

        # Start worker thread
        self._worker = ExtractionWorker(config, self)
        self._worker.progress.connect(self._on_worker_progress)
        self._worker.finished_ok.connect(self._on_worker_finished)
        self._worker.finished_error.connect(self._on_worker_error)
        self._worker.start()

    def _on_worker_progress(self, current: int, total: int, message: str):
        self._progress.setValue(current)
        self._log_edit_widget.append(message)

    def _on_worker_finished(self, msg_count: int, sig_count: int, errors: List[str]):
        self._extract_btn.setEnabled(True)
        self._cancel_btn.setText("Close")
        self._cancel_btn.clicked.disconnect()
        self._cancel_btn.clicked.connect(self.accept)
        self._progress.setValue(100)

        summary = f"Extraction complete!\n\nMessages processed: {msg_count}\nSignals extracted: {sig_count}"
        if errors:
            summary += f"\nWarnings: {len(errors)}"
        self._log_edit_widget.append(summary)

        output_file = self._output_edit.text().strip()
        self.extraction_complete.emit(output_file)

        QMessageBox.information(self, "Extraction Complete", summary)

    def _on_worker_error(self, error: str):
        self._extract_btn.setEnabled(True)
        self._cancel_btn.setText("Close")
        self._cancel_btn.clicked.disconnect()
        self._cancel_btn.clicked.connect(self.reject)
        self._progress.setValue(0)
        self._log_edit_widget.append(f"ERROR: {error}")
        QMessageBox.critical(self, "Extraction Failed", f"Extraction failed:\n{error}")

    def _on_abort(self):
        if self._worker and self._worker.isRunning():
            self._log_edit_widget.append("Aborting...")
            self._worker.cancel()
            self._worker.wait(2000)
        self._extract_btn.setEnabled(True)
        self._cancel_btn.setText("Close")
        self._cancel_btn.clicked.disconnect()
        self._cancel_btn.clicked.connect(self.reject)

    def closeEvent(self, event):
        if self._worker and self._worker.isRunning():
            self._worker.cancel()
            self._worker.wait(2000)
        event.accept()
