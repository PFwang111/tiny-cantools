"""Main Window for CANalyzer - integrates all components."""

import logging
import time
from collections import deque
from typing import Optional
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QSettings, QDir, Signal
from PySide6.QtGui import QAction, QIcon, QKeySequence, QFont
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QSplitter,
    QDockWidget, QLabel, QPushButton, QToolBar, QStatusBar,
    QMenuBar, QFileDialog, QMessageBox, QApplication, QProgressBar, QStyle,
    QDialog
)

from .adapters import QtCANCore, QtDBCManager, QtLogManager, QtFilterManager
from ..core.message import CANMessage, Direction, ConnectionState

from .trace_view import TraceView
from .dbc_browser import DBCBrowser
from .connection_dialog import ConnectionDialog
from .graphic_view import GraphicView
from .send_panel import SendPanel
from .test_panel import TestPanel
from .signal_extraction_dialog import SignalExtractionDialog
from .signal_extractor_panel import SignalExtractorPanel
from .widgets.timeline_widget import TimelineWidget
from .watch_panel import WatchPanel
from .stats_panel import StatsPanel
from .script_panel import ScriptPanel
from ..core.script_engine import ScriptEngine
from .simulator_panel import SimulatorPanel
from ..core.simulator import NodeSimulator
from .control_panel import ControlPanel
from .log_signals_panel import LogSignalsPanel
from ..core.message import Direction

logger = logging.getLogger(__name__)


class PlaybackOptionsDialog(QDialog):
    """Playback settings: speed, loop, loop count and loop interval (PLY-003)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Playback Options")
        from PySide6.QtWidgets import (
            QFormLayout, QDoubleSpinBox, QSpinBox, QCheckBox, QDialogButtonBox
        )
        layout = QFormLayout(self)
        settings = QSettings("CANalyzer", "CANalyzer")

        self._speed = QDoubleSpinBox()
        self._speed.setRange(0.1, 100.0)
        self._speed.setSingleStep(0.5)
        self._speed.setValue(settings.value("playback/speed", 1.0, type=float))
        layout.addRow("Speed (x):", self._speed)

        self._loop = QCheckBox("Loop playback")
        self._loop.setChecked(settings.value("playback/loop", False, type=bool))
        layout.addRow(self._loop)

        self._loop_count = QSpinBox()
        self._loop_count.setRange(0, 9999)
        self._loop_count.setSpecialValueText("Infinite")
        self._loop_count.setValue(settings.value("playback/loopCount", 0, type=int))
        layout.addRow("Loop count:", self._loop_count)

        self._loop_interval = QDoubleSpinBox()
        self._loop_interval.setRange(0.0, 60.0)
        self._loop_interval.setSingleStep(0.5)
        self._loop_interval.setSuffix(" s")
        self._loop_interval.setValue(
            settings.value("playback/loopInterval", 0.0, type=float)
        )
        layout.addRow("Loop interval:", self._loop_interval)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def accept(self):
        settings = QSettings("CANalyzer", "CANalyzer")
        settings.setValue("playback/speed", self._speed.value())
        settings.setValue("playback/loop", self._loop.isChecked())
        settings.setValue("playback/loopCount", self._loop_count.value())
        settings.setValue("playback/loopInterval", self._loop_interval.value())
        super().accept()


class ChannelMappingDialog(QDialog):
    """Log-channel -> display-channel mapping editor (PLY-005)."""

    def __init__(self, mapping: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Channel Mapping (playback)")
        from PySide6.QtWidgets import (
            QVBoxLayout, QHBoxLayout, QTableWidget, QSpinBox, QTableWidgetItem,
            QDialogButtonBox, QLabel
        )
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "Map log file channels to display channels (0-based, applied on playback):"
        ))

        self._table = QTableWidget()
        self._table.setColumnCount(2)
        self._table.setHorizontalHeaderLabels(["Log CH", "Display CH"])
        layout.addWidget(self._table)

        for log_ch, disp_ch in sorted(mapping.items()):
            self._append_row(log_ch, disp_ch)

        btns = QHBoxLayout()
        from PySide6.QtWidgets import QPushButton as _PB
        add_btn = _PB("Add mapping")
        add_btn.clicked.connect(lambda: self._append_row(0, 0))
        btns.addWidget(add_btn)
        remove_btn = _PB("Remove selected")
        remove_btn.clicked.connect(self._remove_selected)
        btns.addWidget(remove_btn)
        btns.addStretch()
        layout.addLayout(btns)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(320, 300)

    def _append_row(self, log_ch: int, disp_ch: int):
        from PySide6.QtWidgets import QSpinBox
        row = self._table.rowCount()
        self._table.insertRow(row)
        log_spin = QSpinBox()
        log_spin.setRange(0, 63)
        log_spin.setValue(log_ch)
        disp_spin = QSpinBox()
        disp_spin.setRange(0, 63)
        disp_spin.setValue(disp_ch)
        self._table.setCellWidget(row, 0, log_spin)
        self._table.setCellWidget(row, 1, disp_spin)

    def _remove_selected(self):
        for index in sorted(
            {i.row() for i in self._table.selectedIndexes()}, reverse=True
        ):
            self._table.removeRow(index)

    def mapping(self) -> dict:
        result = {}
        for row in range(self._table.rowCount()):
            log_spin = self._table.cellWidget(row, 0)
            disp_spin = self._table.cellWidget(row, 1)
            if log_spin and disp_spin:
                result[log_spin.value()] = disp_spin.value()
        return result


class MainWindow(QMainWindow):
    """Main window of CANalyzer application."""

    # Qt-side relay for simulator TX batches (simulator emits from its own
    # thread; this signal is queued to the GUI thread automatically)
    _sim_tx_relay = Signal(object)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("CANalyzer - CAN Bus Analysis Tool")
        self.setMinimumSize(1200, 800)

        # Core components
        self._can_core = QtCANCore(self)
        self._dbc_manager = QtDBCManager(self)
        self._log_manager = QtLogManager(self)
        self._filter_manager = QtFilterManager(self)

        # Live RX batching: messages queue up per-frame, GUI updates in 50ms
        # batches (same pattern as playback) to avoid per-message UI churn.
        self._live_queue = []
        self._live_timer = QTimer(self)
        self._live_timer.timeout.connect(self._on_live_batch)
        self._live_timer.start(50)

        # Bus load estimation (GUI-side): (monotonic_time, approx_bits)
        self._load_samples = deque()
        self._current_bitrate: Optional[int] = None

        # Current project file path (PRJ-001)
        self._project_path: Optional[str] = None

        # UI Components
        self._trace_view = TraceView(self)
        self._dbc_browser = DBCBrowser(self._dbc_manager, self)

        self._setup_ui()
        self._setup_menus()
        self._setup_toolbar()
        self._setup_statusbar()
        self._connect_signals()
        self._load_settings()

    def _setup_ui(self):
        """Setup main window layout."""
        central = QWidget()
        self.setCentralWidget(central)
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)

        # DBC Browser dock
        dbc_dock = QDockWidget("DBC Databases", self)
        dbc_dock.setObjectName("dbcDatabasesDock")
        dbc_dock.setWidget(self._dbc_browser)
        dbc_dock.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        self.addDockWidget(Qt.LeftDockWidgetArea, dbc_dock)

        # Send Panel dock
        self._send_panel = SendPanel(self._dbc_manager, self)
        send_dock = QDockWidget("Send Panel", self)
        send_dock.setObjectName("sendPanelDock")
        send_dock.setWidget(self._send_panel)
        send_dock.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        self.addDockWidget(Qt.RightDockWidgetArea, send_dock)

        # Test Automation Panel dock
        self._test_panel = TestPanel(self)
        test_dock = QDockWidget("Test Automation", self)
        test_dock.setObjectName("testAutomationDock")
        test_dock.setWidget(self._test_panel)
        test_dock.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        self.addDockWidget(Qt.RightDockWidgetArea, test_dock)

        # Signal Extractor Panel dock
        self._signal_extractor_panel = SignalExtractorPanel(self._dbc_manager, self)
        extractor_dock = QDockWidget("Signal Extractor", self)
        extractor_dock.setObjectName("signalExtractorDock")
        extractor_dock.setWidget(self._signal_extractor_panel)
        extractor_dock.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        self.addDockWidget(Qt.RightDockWidgetArea, extractor_dock)
        
        # Signal Watch Panel dock
        self._watch_panel = WatchPanel(self)
        watch_dock = QDockWidget("Signal Watch", self)
        watch_dock.setObjectName("signalWatchDock")
        watch_dock.setWidget(self._watch_panel)
        watch_dock.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        self.addDockWidget(Qt.RightDockWidgetArea, watch_dock)

        # Bus Statistics dock
        self._stats_panel = StatsPanel(self)
        stats_dock = QDockWidget("Bus Statistics", self)
        stats_dock.setObjectName("busStatisticsDock")
        stats_dock.setWidget(self._stats_panel)
        stats_dock.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        self.addDockWidget(Qt.RightDockWidgetArea, stats_dock)

        # User Scripts dock (SCR-001)
        self._script_engine = ScriptEngine(dbc_manager=self._dbc_manager)
        self._script_engine.on("send_requested", self._on_script_send)
        self._script_panel = ScriptPanel(self._script_engine, self)
        script_dock = QDockWidget("Scripts", self)
        script_dock.setObjectName("scriptsDock")
        script_dock.setWidget(self._script_panel)
        script_dock.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        self.addDockWidget(Qt.RightDockWidgetArea, script_dock)

        # ECU Node Simulator dock (SIM-001)
        self._simulator = NodeSimulator(channel=0)
        self._simulator.on("tx_batch", self._sim_tx_relay.emit)
        self._sim_tx_relay.connect(self._on_simulator_tx_batch)
        self._simulator_panel = SimulatorPanel(
            self._dbc_manager, self._simulator, self
        )
        sim_dock = QDockWidget("Node Simulator", self)
        sim_dock.setObjectName("nodeSimulatorDock")
        sim_dock.setWidget(self._simulator_panel)
        sim_dock.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        self.addDockWidget(Qt.RightDockWidgetArea, sim_dock)

        # Virtual Control Panel dock (Phase 5.3)
        self._control_panel = ControlPanel(self._simulator, self)
        control_dock = QDockWidget("Controls", self)
        control_dock.setObjectName("controlsDock")
        control_dock.setWidget(self._control_panel)
        control_dock.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        self.addDockWidget(Qt.RightDockWidgetArea, control_dock)

        # Log Signals analyzer dock (playback signal picker)
        self._log_signals_panel = LogSignalsPanel(self)
        log_sig_dock = QDockWidget("Log Signals", self)
        log_sig_dock.setObjectName("logSignalsDock")
        log_sig_dock.setWidget(self._log_signals_panel)
        log_sig_dock.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        self.addDockWidget(Qt.RightDockWidgetArea, log_sig_dock)

        # Tabify all right-side docks
        self.tabifyDockWidget(send_dock, test_dock)
        self.tabifyDockWidget(test_dock, extractor_dock)
        self.tabifyDockWidget(extractor_dock, watch_dock)
        self.tabifyDockWidget(watch_dock, stats_dock)
        self.tabifyDockWidget(stats_dock, script_dock)
        self.tabifyDockWidget(script_dock, sim_dock)
        self.tabifyDockWidget(sim_dock, control_dock)
        self.tabifyDockWidget(control_dock, log_sig_dock)
        send_dock.raise_()

        # Main area - splitter with Trace, Timeline and Graphic views
        self._main_splitter = QSplitter(Qt.Vertical)
        self._main_splitter.addWidget(self._trace_view)

        self._timeline = TimelineWidget(self)
        self._timeline.setVisible(False)
        self._main_splitter.addWidget(self._timeline)

        self._graphic_view = GraphicView(self)
        self._main_splitter.addWidget(self._graphic_view)
        self._main_splitter.setStretchFactor(0, 2)
        self._main_splitter.setStretchFactor(1, 0)
        self._main_splitter.setStretchFactor(2, 1)
        
        layout.addWidget(self._main_splitter)

    def _setup_menus(self):
        """Setup menu bar."""
        menubar = self.menuBar()

        # File menu
        file_menu = menubar.addMenu("&File")

        load_dbc_action = QAction("&Load DBC...", self)
        load_dbc_action.setShortcut(QKeySequence.Open)
        load_dbc_action.triggered.connect(self._on_load_dbc)
        file_menu.addAction(load_dbc_action)

        file_menu.addSeparator()

        start_rec_action = QAction("Start &Recording...", self)
        start_rec_action.setShortcut("Ctrl+R")
        start_rec_action.triggered.connect(self._on_start_recording)
        file_menu.addAction(start_rec_action)

        stop_rec_action = QAction("Sto&p Recording", self)
        stop_rec_action.setShortcut("Ctrl+Shift+R")
        stop_rec_action.triggered.connect(self._on_stop_recording)
        file_menu.addAction(stop_rec_action)

        file_menu.addSeparator()

        load_playback_action = QAction("&Playback Log...", self)
        load_playback_action.setShortcut("Ctrl+P")
        load_playback_action.triggered.connect(self._on_load_playback)
        file_menu.addAction(load_playback_action)

        stop_playback_action = QAction("Stop Play&back", self)
        stop_playback_action.setShortcut("Ctrl+Shift+P")
        stop_playback_action.triggered.connect(self._on_stop_playback)
        file_menu.addAction(stop_playback_action)

        playback_options_action = QAction("Playback &Options...", self)
        playback_options_action.triggered.connect(self._on_playback_options)
        file_menu.addAction(playback_options_action)

        file_menu.addSeparator()

        open_project_action = QAction("&Open Project...", self)
        open_project_action.setShortcut("Ctrl+Shift+O")
        open_project_action.triggered.connect(self._on_open_project)
        file_menu.addAction(open_project_action)

        save_project_action = QAction("&Save Project", self)
        save_project_action.setShortcut("Ctrl+S")
        save_project_action.triggered.connect(self._on_save_project)
        file_menu.addAction(save_project_action)

        save_project_as_action = QAction("Save Project &As...", self)
        save_project_as_action.triggered.connect(self._on_save_project_as)
        file_menu.addAction(save_project_as_action)

        self._recent_menu = file_menu.addMenu("Recent Projects")
        self._recent_menu.aboutToShow.connect(self._populate_recent_menu)

        file_menu.addSeparator()

        exit_action = QAction("E&xit", self)
        exit_action.setShortcut(QKeySequence.Quit)
        exit_action.triggered.connect(self.close)
        file_menu.addAction(exit_action)

        # Connection menu
        conn_menu = menubar.addMenu("&Connection")

        connect_action = QAction("&Connect...", self)
        connect_action.setShortcut("Ctrl+K")
        connect_action.triggered.connect(self._on_connect)
        conn_menu.addAction(connect_action)

        disconnect_action = QAction("&Disconnect", self)
        disconnect_action.setShortcut("Ctrl+D")
        disconnect_action.triggered.connect(self._on_disconnect)
        conn_menu.addAction(disconnect_action)

        # View menu
        view_menu = menubar.addMenu("&View")

        clear_trace_action = QAction("&Clear Trace", self)
        clear_trace_action.setShortcut("Ctrl+L")
        clear_trace_action.triggered.connect(self._trace_view.clear)
        view_menu.addAction(clear_trace_action)

        view_menu.addSeparator()

        self._opengl_action = QAction("OpenGL &Acceleration (restart required)", self)
        self._opengl_action.setCheckable(True)
        self._opengl_action.setChecked(
            QSettings().value("graphic/useOpenGL", False, type=bool)
        )
        self._opengl_action.toggled.connect(self._on_opengl_toggled)
        view_menu.addAction(self._opengl_action)

        self._dark_theme_action = QAction("&Dark Theme", self)
        self._dark_theme_action.setCheckable(True)
        self._dark_theme_action.setChecked(
            QSettings().value("ui/darkTheme", True, type=bool)
        )
        self._dark_theme_action.toggled.connect(self._on_dark_theme_toggled)
        view_menu.addAction(self._dark_theme_action)

        # Tools menu
        tools_menu = menubar.addMenu("&Tools")

        channel_map_action = QAction("&Channel Mapping...", self)
        channel_map_action.triggered.connect(self._on_channel_mapping)
        tools_menu.addAction(channel_map_action)

        tools_menu.addSeparator()

        extract_signals_action = QAction("Extract &Signals to CSV...", self)
        extract_signals_action.setShortcut("Ctrl+E")
        extract_signals_action.triggered.connect(self._on_extract_signals)
        tools_menu.addAction(extract_signals_action)

        tools_menu.addSeparator()

        focus_extractor_action = QAction("Show Signal Extractor Panel", self)
        focus_extractor_action.triggered.connect(self._focus_extractor_panel)
        tools_menu.addAction(focus_extractor_action)

        # Help menu
        help_menu = menubar.addMenu("&Help")

        about_action = QAction("&About", self)
        about_action.triggered.connect(self._on_about)
        help_menu.addAction(about_action)

    def _setup_toolbar(self):
        """Setup tool bar."""
        toolbar = QToolBar("Main Toolbar")
        toolbar.setObjectName("mainToolBar")
        toolbar.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.addToolBar(toolbar)
        style = self.style()

        self._connect_btn = QAction(
            style.standardIcon(QStyle.SP_DriveNetIcon), "Connect", self)
        self._connect_btn.setToolTip("Connect to CAN bus (Ctrl+K)")
        self._connect_btn.setCheckable(True)
        self._connect_btn.triggered.connect(self._on_connect_toggle)
        toolbar.addAction(self._connect_btn)

        self._disconnect_btn = QAction(
            style.standardIcon(QStyle.SP_DialogCloseButton), "Disconnect", self)
        self._disconnect_btn.setToolTip("Disconnect from CAN bus")
        self._disconnect_btn.triggered.connect(self._on_disconnect)
        self._disconnect_btn.setEnabled(False)
        toolbar.addAction(self._disconnect_btn)

        toolbar.addSeparator()

        self._record_btn = QAction(
            style.standardIcon(QStyle.SP_DialogSaveButton), "Record", self)
        self._record_btn.setToolTip("Start recording (Ctrl+R)")
        self._record_btn.setCheckable(True)
        self._record_btn.triggered.connect(self._on_record_toggle)
        toolbar.addAction(self._record_btn)

        toolbar.addSeparator()

        self._play_btn = QAction(
            style.standardIcon(QStyle.SP_MediaPlay), "Play", self)
        self._play_btn.setToolTip("Playback log file (Ctrl+P)")
        self._play_btn.triggered.connect(self._on_load_playback)
        toolbar.addAction(self._play_btn)

        self._stop_play_btn = QAction(
            style.standardIcon(QStyle.SP_MediaStop), "Stop", self)
        self._stop_play_btn.setToolTip("Stop playback")
        self._stop_play_btn.triggered.connect(self._on_stop_playback)
        self._stop_play_btn.setEnabled(False)
        toolbar.addAction(self._stop_play_btn)

        self._pause_play_btn = QAction(
            style.standardIcon(QStyle.SP_MediaPause), "Pause", self)
        self._pause_play_btn.setToolTip("Pause/resume playback")
        self._pause_play_btn.setCheckable(True)
        self._pause_play_btn.toggled.connect(self._on_playback_pause_toggle)
        self._pause_play_btn.setEnabled(False)
        toolbar.addAction(self._pause_play_btn)

        self._step_play_btn = QAction(
            style.standardIcon(QStyle.SP_MediaSkipForward), "Step", self)
        self._step_play_btn.setToolTip("Single-step one frame (while paused)")
        self._step_play_btn.triggered.connect(self._on_playback_step)
        self._step_play_btn.setEnabled(False)
        toolbar.addAction(self._step_play_btn)

        toolbar.addSeparator()

        clear_action = QAction(
            style.standardIcon(QStyle.SP_TrashIcon), "Clear", self)
        clear_action.setToolTip("Clear trace view")
        clear_action.triggered.connect(self._trace_view.clear)
        toolbar.addAction(clear_action)

    def _setup_statusbar(self):
        """Setup status bar."""
        self._statusbar = QStatusBar()
        self.setStatusBar(self._statusbar)

        self._conn_status = QLabel("Disconnected")
        self._conn_status.setStyleSheet("color: red; font-weight: bold;")
        self._statusbar.addWidget(self._conn_status)

        self._statusbar.addWidget(QLabel(" | "))

        self._bitrate_label = QLabel("-")
        self._statusbar.addWidget(self._bitrate_label)

        self._statusbar.addWidget(QLabel(" | "))

        self._rx_label = QLabel("RX: 0")
        self._statusbar.addWidget(self._rx_label)

        self._statusbar.addWidget(QLabel(" | "))

        self._tx_label = QLabel("TX: 0")
        self._statusbar.addWidget(self._tx_label)

        self._statusbar.addWidget(QLabel(" | "))

        self._load_label = QLabel("Load: -")
        self._statusbar.addWidget(self._load_label)

        self._statusbar.addWidget(QLabel(" | "))

        self._rec_label = QLabel("")
        self._statusbar.addWidget(self._rec_label)

        self._statusbar.addWidget(QLabel(" | "))

        self._dbc_label = QLabel("DBC: 0")
        self._statusbar.addWidget(self._dbc_label)

        # Progress bar for playback
        self._progress = QProgressBar()
        self._progress.setMaximumWidth(150)
        self._progress.setVisible(False)
        self._statusbar.addPermanentWidget(self._progress)

        # Status update timer
        self._status_timer = QTimer(self)
        self._status_timer.timeout.connect(self._update_status)
        self._status_timer.start(250)

    def _connect_signals(self):
        """Connect core signals to UI handlers."""
        # CAN Core signals
        self._can_core.message_received.connect(self._on_message_received)
        self._can_core.message_sent.connect(self._on_message_sent)
        self._can_core.state_changed.connect(self._on_state_changed)
        self._can_core.error_occurred.connect(self._on_error)
        self._can_core.stats_updated.connect(self._on_stats_updated)

        # Log Manager signals
        self._log_manager.recording_started.connect(self._on_recording_started)
        self._log_manager.recording_stopped.connect(self._on_recording_stopped)
        self._log_manager.playback_started.connect(self._on_playback_started)
        self._log_manager.playback_stopped.connect(self._on_playback_stopped)
        self._log_manager.playback_progress.connect(self._on_playback_progress)
        self._log_manager.playback_finished.connect(self._on_playback_finished)

        # DBC Manager signals
        self._dbc_manager.database_loaded.connect(self._on_dbc_loaded)
        self._dbc_manager.database_unloaded.connect(self._on_dbc_unloaded)

        # Trace View signals
        self._trace_view.send_requested.connect(self._on_send_from_trace)
        self._trace_view.message_double_clicked.connect(self._on_message_details)

        # Send Panel signals
        self._send_panel.message_send_requested.connect(self._on_send_message)

        # DBC Browser signals
        self._dbc_browser.signal_dragged.connect(self._on_signal_dragged_to_graphic)
        self._dbc_browser.signals_plot_requested.connect(self._on_signals_plot_requested)
        self._dbc_browser.signals_watch_requested.connect(self._on_signals_watch_requested)

        # Graphic View drag & drop
        self._graphic_view.signals_dropped.connect(self._on_signals_dropped)
        self._graphic_view.tile_assign_requested.connect(self._on_tile_assign)

        # Watch Panel alarms
        self._watch_panel.alarm_raised.connect(self._on_watch_alarm)

        # Log Signals panel
        self._log_signals_panel.plot_requested.connect(self._on_log_signals_plot)
        self._log_signals_panel.reanalyze_requested.connect(self._analyze_current_log)

        # Timeline range selection
        self._timeline.range_changed.connect(self._on_timeline_range)

        # Signal Extractor panel
        self._signal_extractor_panel.extraction_completed.connect(self._on_extraction_completed)

    def _prepare_message(self, msg: CANMessage) -> bool:
        """Decode, filter and record a single message.

        Returns True if the message passed the filter and should be shown.
        Recording stays per-message for log integrity.
        """
        # Apply DBC decoding
        signals = self._dbc_manager.decode_message(msg.arbitration_id, msg.data)
        if signals:
            msg.signals = signals
            msg.dbc_message = self._dbc_manager.get_message_by_id(msg.arbitration_id)

        # Bus statistics count all decoded traffic (pre-filter)
        self._stats_panel.process_message(msg)

        # Route to user scripts (SCR-001, pre-filter so scripts see everything)
        self._script_engine.process_message(msg)

        # Event-response rules (SIM-005)
        self._simulator.process_rx(msg)

        # Apply filter
        if not self._filter_manager.apply_filter(msg):
            return False

        # Record if active
        if self._log_manager.is_recording():
            self._log_manager.write_message(msg)

        # Bus-load accounting: ~47+8*dlc bits per classical frame (incl.
        # stuff/IFS approximation), slightly more for CAN FD
        overhead = 67 if msg.is_fd else 47
        self._load_samples.append((time.monotonic(), overhead + 8 * msg.dlc))

        return True

    def _on_message_received(self, msg: CANMessage):
        """Handle received CAN message: prepare per-frame, queue for batch UI."""
        if self._prepare_message(msg):
            self._live_queue.append(msg)

    def _on_live_batch(self):
        """Drain the live RX queue and update views in one batch (20 Hz)."""
        if not self._live_queue:
            return
        batch = self._live_queue
        self._live_queue = []
        self._graphic_view.process_messages(batch)
        self._trace_view.add_messages(batch)
        self._watch_panel.process_messages(batch)

    def _on_message_sent(self, msg: CANMessage):
        """Handle sent CAN message."""
        self._trace_view.add_message(msg)

    def _on_state_changed(self, state: ConnectionState):
        """Handle connection state change."""
        if state == ConnectionState.CONNECTED:
            self._conn_status.setText("Connected")
            self._conn_status.setStyleSheet("color: green; font-weight: bold;")
            self._connect_btn.setChecked(True)
            self._connect_btn.setText("Connected")
            self._connect_btn.setEnabled(False)
            self._disconnect_btn.setEnabled(True)
        elif state == ConnectionState.DISCONNECTED:
            self._conn_status.setText("Disconnected")
            self._conn_status.setStyleSheet("color: red; font-weight: bold;")
            self._connect_btn.setChecked(False)
            self._connect_btn.setText("Connect")
            self._connect_btn.setEnabled(True)
            self._disconnect_btn.setEnabled(False)
            self._bitrate_label.setText("-")
        elif state == ConnectionState.ERROR:
            self._conn_status.setText("Error")
            self._conn_status.setStyleSheet("color: orange; font-weight: bold;")
            self._connect_btn.setChecked(False)
            self._connect_btn.setText("Connect")
            self._connect_btn.setEnabled(True)

    def _on_stats_updated(self, rx_count: int, tx_count: int):
        self._rx_label.setText(f"RX: {rx_count}")
        self._tx_label.setText(f"TX: {tx_count}")

    def _on_error(self, error: str):
        logger.error(error)
        self._statusbar.showMessage(f"Error: {error}", 5000)

    def _on_connect_toggle(self):
        if self._can_core.is_connected:
            self._on_disconnect()
        else:
            self._on_connect()

    def _on_connect(self):
        dialog = ConnectionDialog(self)
        if dialog.exec() != ConnectionDialog.Accepted:
            self._connect_btn.setChecked(False)
            return

        settings = dialog.get_settings()
        success = self._can_core.connect(
            interface=settings['interface'],
            channel=settings['channel'],
            bitrate=settings['bitrate'],
            fd=settings['fd'],
            data_bitrate=settings['data_bitrate']
        )

        if success:
            self._current_bitrate = settings['bitrate']
            self._bitrate_label.setText(f"{settings['bitrate'] // 1000} kbps")
            if settings['fd']:
                self._bitrate_label.setText(
                    f"{settings['bitrate'] // 1000} / {settings['data_bitrate'] // 1000} kbps (FD)"
                )
        else:
            self._connect_btn.setChecked(False)

    def _on_disconnect(self):
        self._can_core.disconnect()
        self._connect_btn.setChecked(False)
        self._current_bitrate = None

    def _on_load_dbc(self):
        filepath, _ = QFileDialog.getOpenFileName(
            self, "Load DBC File", "",
            "DBC Files (*.dbc);;All Files (*.*)"
        )
        if filepath:
            self._dbc_manager.load_database(filepath)

    def _on_start_recording(self):
        filepath, _ = QFileDialog.getSaveFileName(
            self, "Save Recording", "",
            "Log Files (*.asc *.blf);;ASC Files (*.asc);;BLF Files (*.blf);;All Files (*.*)"
        )
        if filepath:
            if filepath.endswith('.blf'):
                format = 'blf'
            elif not filepath.endswith('.asc'):
                filepath += '.asc'
                format = 'asc'
            else:
                format = 'asc'
            self._log_manager.start_recording(filepath, format=format)

    def _on_stop_recording(self):
        self._log_manager.stop_recording()

    def _on_record_toggle(self, checked: bool):
        if checked:
            self._on_start_recording()
        else:
            self._on_stop_recording()

    def _on_recording_started(self, filepath: str):
        self._rec_label.setText(f"● REC: {Path(filepath).name}")
        self._record_btn.setChecked(True)
        self._record_btn.setText("Recording")

    def _on_recording_stopped(self):
        self._rec_label.setText("")
        self._record_btn.setChecked(False)
        self._record_btn.setText("Record")

    def _on_load_playback(self):
        filepath, _ = QFileDialog.getOpenFileName(
            self, "Open Log File", "",
            "Log Files (*.asc *.blf);;ASC Files (*.asc);;BLF Files (*.blf);;All Files (*.*)"
        )
        if not filepath:
            return
        settings = QSettings("CANalyzer", "CANalyzer")
        self._log_manager.start_playback(
            filepath,
            speed=settings.value("playback/speed", 1.0, type=float),
            loop=settings.value("playback/loop", False, type=bool),
            loop_count=settings.value("playback/loopCount", 0, type=int),
            loop_interval=settings.value("playback/loopInterval", 0.0, type=float),
        )
        # Playback messages are now pulled via QTimer batch (see _on_playback_batch)

    def _on_playback_options(self):
        dialog = PlaybackOptionsDialog(self)
        dialog.exec()

    def _on_playback_pause_toggle(self, checked: bool):
        self._log_manager.set_playback_paused(checked)
        self._step_play_btn.setEnabled(checked and self._log_manager.is_playing())

    def _on_playback_step(self):
        """Single-step one frame while playback is paused (PLY-002)."""
        stepped = self._log_manager.step_playback(1)
        if stepped:
            self._on_playback_batch()  # drain immediately

    def _on_stop_playback(self):
        self._log_manager.stop_playback()

    def _on_playback_started(self):
        self._play_btn.setEnabled(False)
        self._stop_play_btn.setEnabled(True)
        self._pause_play_btn.setEnabled(True)
        self._progress.setVisible(True)
        self._statusbar.showMessage("Playback started", 3000)
        if self._can_core.is_connected and self._graphic_view.get_plotted_signals():
            # Online overlay (PLY-006): keep live data; playback renders as
            # dimmed shadow curves on the shared relative-time axis.
            self._graphic_view.begin_playback_overlay()
        else:
            # Playback timestamps are 0-based relative; re-base the plot so
            # old data doesn't mix with the playback time domain.
            self._graphic_view.clear_data()
        # Populate the timeline with the loaded log
        log_messages = getattr(self._log_manager._core, "_messages", [])
        if log_messages:
            self._timeline.set_messages(log_messages)
            self._timeline.setVisible(True)
            # Analyze the log's signals in the background for quick picking
            self._log_signals_panel.analyze(log_messages, self._dbc_manager)
        # Start playback polling timer (50ms batch)
        self._playback_timer = QTimer(self)
        self._playback_timer.timeout.connect(self._on_playback_batch)
        self._playback_timer.start(50)

    def _on_timeline_range(self, start: float, end: float):
        """Seek playback and frame the plot from the timeline selection."""
        if self._log_manager.is_playing():
            self._log_manager.seek_playback(start)
        self._graphic_view.set_time_range(start, end)

    def _on_playback_batch(self):
        """Poll playback queue and process messages in batches."""
        if not self._log_manager._core._playback_engine:
            return
        batch = self._log_manager.get_playback_batch(max_size=100)
        if not batch:
            return
        decoded_batch = [msg for msg in batch if self._prepare_message(msg)]

        # Batch GUI updates (much faster than per-message); playback feeds
        # the shadow overlay curves when live data is also present
        if decoded_batch:
            self._graphic_view.process_messages(decoded_batch, source="playback")
            self._trace_view.add_messages(decoded_batch)
            self._watch_panel.process_messages(decoded_batch)

    def _on_playback_stopped(self):
        self._play_btn.setEnabled(True)
        self._stop_play_btn.setEnabled(False)
        self._pause_play_btn.setEnabled(False)
        self._pause_play_btn.setChecked(False)
        self._step_play_btn.setEnabled(False)
        self._progress.setVisible(False)
        self._graphic_view.end_playback_overlay()
        if hasattr(self, '_playback_timer') and self._playback_timer:
            self._playback_timer.stop()
            self._playback_timer = None

    def _on_playback_progress(self, progress: float):
        self._progress.setValue(int(progress * 100))

    def _on_playback_finished(self):
        self._progress.setVisible(False)
        self._graphic_view.end_playback_overlay()
        self._play_btn.setEnabled(True)
        self._stop_play_btn.setEnabled(False)
        self._pause_play_btn.setEnabled(False)
        self._pause_play_btn.setChecked(False)
        self._step_play_btn.setEnabled(False)
        if hasattr(self, '_playback_timer') and self._playback_timer:
            self._playback_timer.stop()
            self._playback_timer = None
        self._statusbar.showMessage("Playback finished", 3000)

    def _on_dbc_loaded(self, name: str):
        self._dbc_label.setText(f"DBC: {len(self._dbc_manager.get_database_names())}")
        self._statusbar.showMessage(f"DBC loaded: {name}", 3000)
        self._signal_extractor_panel.on_dbc_loaded()
        self._simulator_panel.refresh_nodes()
        self._restore_plot_signals()
        self._graphic_view.restore_pending_workspace()

    def _on_dbc_unloaded(self, name: str):
        self._dbc_label.setText(f"DBC: {len(self._dbc_manager.get_database_names())}")
        self._signal_extractor_panel.on_dbc_unloaded()

    def _on_opengl_toggled(self, checked: bool):
        QSettings().setValue("graphic/useOpenGL", checked)
        self._statusbar.showMessage(
            f"OpenGL acceleration {'enabled' if checked else 'disabled'} — takes effect after restart",
            5000,
        )

    def _on_dark_theme_toggled(self, checked: bool):
        from .theme import apply_theme, apply_plot_theme
        QSettings().setValue("ui/darkTheme", checked)
        apply_theme(QApplication.instance(), checked)
        apply_plot_theme(self._graphic_view._plot_widget,
                         self._graphic_view._lanes, checked)

    def _on_send_from_trace(self, msg: CANMessage):
        """Send a message from trace view context menu."""
        if self._can_core.is_connected:
            self._can_core.send_message(msg)
        else:
            QMessageBox.warning(self, "Not Connected", "Please connect to CAN bus first.")

    def _on_message_details(self, msg: CANMessage):
        """Open the bit-level message detail dialog (non-modal)."""
        from .message_detail_dialog import MessageDetailDialog
        dialog = MessageDetailDialog(msg, self)
        dialog.show()

    def _on_send_message(self, msg: CANMessage):
        """Send a message from send panel."""
        if self._can_core.is_connected:
            self._can_core.send_message(msg)
        else:
            QMessageBox.warning(self, "Not Connected", "Please connect to CAN bus first.")

    def _on_script_send(self, msg: CANMessage):
        """Send a message queued by a user script (SCR-001)."""
        import time as _time
        msg.timestamp = _time.time()
        if self._can_core.is_connected:
            self._can_core.send_message(msg)
            self._trace_view.add_message(msg)
        else:
            self._statusbar.showMessage(
                "Script tried to send while disconnected", 3000
            )

    def _on_simulator_tx_batch(self, frames: list):
        """Route a simulator TX batch: to the bus when connected, always to views."""
        now = time.time()
        decoded = []
        for frame_id, data, is_extended, channel, node_name in frames:
            msg = CANMessage(
                timestamp=now,
                channel=channel,
                arbitration_id=frame_id,
                is_extended_id=is_extended,
                dlc=len(data),
                data=data,
                direction=Direction.TX,
            )
            signals = self._dbc_manager.decode_message(frame_id, data)
            if signals:
                msg.signals = signals
                msg.dbc_message = self._dbc_manager.get_message_by_id(frame_id)
            decoded.append(msg)
            if self._can_core.is_connected:
                self._can_core.send_message(msg)
        self._trace_view.add_messages(decoded)
        self._graphic_view.process_messages(decoded)
        self._watch_panel.process_messages(decoded)

    def _signal_plot_kwargs(self, msg_name: str, sig_name: str) -> dict:
        """Build add_signal kwargs with DBC metadata (unit, discrete, range)."""
        full_name = f"{msg_name}.{sig_name}"
        kwargs = {"signal_name": full_name}
        sig = self._dbc_manager.get_signal(full_name)
        if sig is not None:
            kwargs["unit"] = getattr(sig, "unit", "") or ""
            minimum = getattr(sig, "minimum", None)
            maximum = getattr(sig, "maximum", None)
            kwargs["y_min"] = minimum
            kwargs["y_max"] = maximum
            choices = getattr(sig, "choices", None)
            if choices:
                kwargs["is_discrete"] = True
                kwargs["enum_labels"] = {int(k): str(v) for k, v in choices.items()}
            else:
                kwargs["is_discrete"] = (minimum == 0 and maximum == 1)
        return kwargs

    def _on_signal_dragged_to_graphic(self, db_name: str, msg_name: str, sig_name: str):
        """Add a signal to graphic view when dragged from DBC browser."""
        kwargs = self._signal_plot_kwargs(msg_name, sig_name)
        self._graphic_view.add_signal(**kwargs)
        self._statusbar.showMessage(f"Added signal to plot: {kwargs['signal_name']}", 3000)

    def _on_signals_plot_requested(self, signals: list):
        """Add multiple signals from the DBC browser context menu."""
        entries = [self._signal_plot_kwargs(msg, sig) for _, msg, sig in signals]
        added = self._graphic_view.add_signals_batch(entries)
        self._statusbar.showMessage(f"Added {added} signal(s) to plot", 3000)

    def _on_signals_dropped(self, entries: list):
        """Add signals dropped onto the graphic view from the DBC browser."""
        kwargs_list = [
            self._signal_plot_kwargs(e["msg"], e["signal"])
            for e in entries
            if "msg" in e and "signal" in e
        ]
        added = self._graphic_view.add_signals_batch(kwargs_list)
        self._statusbar.showMessage(f"Added {added} signal(s) to plot", 3000)

    def _on_tile_assign(self, tile_id: int, entries: list):
        """Add dropped signals and assign them to a workspace tile."""
        for e in entries:
            if "msg" not in e or "signal" not in e:
                continue
            kwargs = self._signal_plot_kwargs(e["msg"], e["signal"])
            name = kwargs["signal_name"]
            if name not in self._graphic_view.get_plotted_signals():
                self._graphic_view.add_signal(**kwargs)
            self._graphic_view.assign_signal_to_tile(tile_id, name)

    def _on_signals_watch_requested(self, signals: list):
        """Add signals to the watch panel from the DBC browser."""
        added = 0
        for _, msg_name, sig_name in signals:
            full_name = f"{msg_name}.{sig_name}"
            kwargs = self._signal_plot_kwargs(msg_name, sig_name)
            if self._watch_panel.add_signal(
                full_name,
                unit=kwargs.get("unit", ""),
                low=kwargs.get("y_min"),
                high=kwargs.get("y_max"),
            ):
                added += 1
        self._statusbar.showMessage(f"Watching {added} signal(s)", 3000)

    def _analyze_current_log(self):
        """Re-run log signal analysis for the currently loaded log."""
        log_messages = getattr(self._log_manager._core, "_messages", [])
        if log_messages:
            self._log_signals_panel.analyze(log_messages, self._dbc_manager)
        else:
            self._statusbar.showMessage("No playback log loaded", 3000)

    def _on_log_signals_plot(self, full_names: list):
        """Plot signals picked from the Log Signals panel."""
        entries = []
        for full_name in full_names:
            if "." not in full_name:
                continue
            msg_name, sig_name = full_name.rsplit(".", 1)
            entries.append(self._signal_plot_kwargs(msg_name, sig_name))
        added = self._graphic_view.add_signals_batch(entries)
        self._statusbar.showMessage(f"Added {added} signal(s) to plot", 3000)

    def _on_watch_alarm(self, signal_name: str, value: float):
        self._statusbar.showMessage(
            f"ALARM: {signal_name} = {value:.3f} (threshold violated)", 5000
        )

    def _on_channel_mapping(self):
        """Edit playback channel mapping (PLY-005)."""
        dialog = ChannelMappingDialog(self._log_manager.get_channel_map(), self)
        if dialog.exec() == QDialog.Accepted:
            mapping = dialog.mapping()
            self._log_manager.set_channel_map(mapping)
            QSettings("CANalyzer", "CANalyzer").setValue(
                "playback/channelMap",
                ";".join(f"{k}:{v}" for k, v in sorted(mapping.items())),
            )
            self._statusbar.showMessage(
                f"Channel mapping updated ({len(mapping)} entries)", 3000
            )

    def _load_channel_mapping(self):
        """Restore persisted channel mapping at startup."""
        raw = QSettings("CANalyzer", "CANalyzer").value("playback/channelMap", "")
        mapping = {}
        for part in str(raw).split(";"):
            if ":" in part:
                k, v = part.split(":", 1)
                try:
                    mapping[int(k)] = int(v)
                except ValueError:
                    pass
        if mapping:
            self._log_manager.set_channel_map(mapping)

    def _on_extract_signals(self):
        """Open signal extractor panel and raise it."""
        self._focus_extractor_panel()

    def _focus_extractor_panel(self):
        """Bring signal extractor dock to front."""
        for dock in self.findChildren(QDockWidget):
            if dock.windowTitle() == "Signal Extractor":
                dock.show()
                dock.raise_()
                dock.setFocus()
                break

    def _on_extraction_completed(self, csv_path: str, messages: int, rows: int):
        """Handle signal extraction completion."""
        self._statusbar.showMessage(
            f"Signal extraction complete: {rows} rows from {messages} messages -> {csv_path}",
            5000
        )

    def _update_status(self):
        """Periodic status update."""
        if self._can_core.is_connected:
            rx = self._can_core.rx_count
            tx = self._can_core.tx_count
            self._rx_label.setText(f"RX: {rx}")
            self._tx_label.setText(f"TX: {tx}")

        # Bus load over a sliding 1 s window
        now = time.monotonic()
        while self._load_samples and now - self._load_samples[0][0] > 1.0:
            self._load_samples.popleft()
        if not self._load_samples:
            self._load_label.setText("Load: -")
            return
        bits = sum(b for _, b in self._load_samples)
        rate = len(self._load_samples)
        if self._current_bitrate:
            pct = bits / self._current_bitrate * 100.0
            self._load_label.setText(f"Load: {pct:.0f}% | {rate} msg/s")
        else:
            self._load_label.setText(f"{rate} msg/s")

    def _on_about(self):
        QMessageBox.about(self, "About CANalyzer",
            "<h2>CANalyzer v0.1.0</h2>"
            "<p>A lightweight, open-source CAN bus analysis tool.</p>"
            "<p>Features:</p>"
            "<ul>"
            "<li>Real-time CAN message monitoring</li>"
            "<li>DBC file parsing and signal decoding</li>"
            "<li>CANoe-style Graphic view: overlay/stacked lanes, measurement "
            "cursors, discrete step rendering, PNG/CSV export</li>"
            "<li>ASC log recording and playback</li>"
            "<li>Multi-interface support (SocketCAN, PCAN, Kvaser, etc.)</li>"
            "<li>DBC signal extraction to CSV</li>"
            "</ul>"
            "<p>Built with Python, PySide6, pyqtgraph, python-can, and cantools.</p>"
        )

    # ---------------------------------------------------------- project files

    def _collect_project(self) -> dict:
        return {
            "version": 1,
            "dbc_files": list(self._dbc_manager.database_paths.values()),
            "graphic": self._graphic_view.get_config(),
            "watch": self._watch_panel.get_config(),
            "controls": self._control_panel.get_config(),
            "channel_map": self._log_manager.get_channel_map(),
            "geometry": bytes(self.saveGeometry().toBase64()).decode("ascii"),
            "window_state": bytes(self.saveState().toBase64()).decode("ascii"),
        }

    def _write_project(self, path: str) -> bool:
        import json
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(self._collect_project(), f, indent=2)
            self._project_path = path
            self._add_recent_project(path)
            self._statusbar.showMessage(f"Project saved: {Path(path).name}", 3000)
            return True
        except OSError as e:
            QMessageBox.critical(self, "Save Project", f"Failed to save project:\n{e}")
            return False

    def _on_save_project(self):
        if self._project_path:
            self._write_project(self._project_path)
        else:
            self._on_save_project_as()

    def _on_save_project_as(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Project", "project.crsproj",
            "CANalyzer Projects (*.crsproj *.json)"
        )
        if path:
            self._write_project(path)

    def _on_open_project(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open Project", "",
            "CANalyzer Projects (*.crsproj *.json);;All Files (*.*)"
        )
        if path:
            self._load_project(path)

    def _load_project(self, path: str):
        import json
        try:
            with open(path, "r", encoding="utf-8") as f:
                project = json.load(f)
        except (OSError, ValueError) as e:
            QMessageBox.critical(self, "Open Project", f"Failed to load project:\n{e}")
            return

        # DBC files (skip already-loaded, warn about missing)
        missing = []
        loaded_paths = set(self._dbc_manager.database_paths.values())
        for dbc_path in project.get("dbc_files", []):
            if dbc_path in loaded_paths:
                continue
            if Path(dbc_path).exists():
                self._dbc_manager.load_database(dbc_path)
            else:
                missing.append(dbc_path)

        # Graphic config: view settings now, signals via lazy DBC restore
        graphic_cfg = project.get("graphic", {})
        self._graphic_view.apply_view_config(graphic_cfg)
        self._pending_plot_signals = graphic_cfg.get("signals", [])
        self._restore_plot_signals()
        self._graphic_view.restore_pending_workspace()

        # Watch panel
        self._watch_panel.apply_config(project.get("watch", []))

        # Channel mapping (PLY-005): keys may be strings in JSON
        channel_map = project.get("channel_map")
        if channel_map:
            try:
                self._log_manager.set_channel_map(
                    {int(k): int(v) for k, v in channel_map.items()}
                )
            except (ValueError, AttributeError):
                pass

        # Virtual controls (Phase 5.3) — bind to currently simulated nodes
        self._control_panel.apply_config(project.get("controls", []))

        # Window layout
        from PySide6.QtCore import QByteArray
        geometry = project.get("geometry")
        if geometry:
            self.restoreGeometry(QByteArray.fromBase64(geometry.encode("ascii")))
        window_state = project.get("window_state")
        if window_state:
            self.restoreState(QByteArray.fromBase64(window_state.encode("ascii")))

        self._project_path = path
        self._add_recent_project(path)
        message = f"Project loaded: {Path(path).name}"
        if missing:
            message += f" ({len(missing)} DBC file(s) missing)"
        self._statusbar.showMessage(message, 5000)
        if missing:
            logger.warning("DBC files not found: %s", missing)
            box = QMessageBox(
                QMessageBox.Warning, "Open Project",
                "Some DBC files were not found:\n" + "\n".join(missing),
                QMessageBox.Ok, self,
            )
            box.setModal(False)
            box.setAttribute(Qt.WA_DeleteOnClose)
            box.show()

    def _recent_projects(self) -> list:
        return QSettings("CANalyzer", "CANalyzer").value("projects/recent", []) or []

    def _add_recent_project(self, path: str):
        settings = QSettings("CANalyzer", "CANalyzer")
        recent = list(self._recent_projects())
        if path in recent:
            recent.remove(path)
        recent.insert(0, path)
        settings.setValue("projects/recent", recent[:5])

    def _populate_recent_menu(self):
        self._recent_menu.clear()
        recent = self._recent_projects()
        if not recent:
            empty = self._recent_menu.addAction("(empty)")
            empty.setEnabled(False)
            return
        for path in recent:
            action = self._recent_menu.addAction(Path(path).name)
            action.setToolTip(path)
            action.triggered.connect(
                lambda checked=False, p=path: self._load_project(p)
            )

    def _load_settings(self):
        """Load application settings."""
        settings = QSettings("CANalyzer", "CANalyzer")
        geometry = settings.value("geometry")
        if geometry:
            self.restoreGeometry(geometry)
        state = settings.value("windowState")
        if state:
            self.restoreState(state)

        # Plot configuration: view settings apply immediately; signals are
        # restored lazily once a DBC providing them is loaded.
        import json
        self._pending_plot_signals = []
        raw = settings.value("graphic/config", "")
        if raw:
            try:
                cfg = json.loads(raw)
            except (TypeError, ValueError):
                cfg = {}
            self._graphic_view.apply_view_config(cfg)
            self._pending_plot_signals = cfg.get("signals", [])

        self._load_channel_mapping()

    def _save_settings(self):
        """Save application settings."""
        import json
        settings = QSettings("CANalyzer", "CANalyzer")
        settings.setValue("geometry", self.saveGeometry())
        settings.setValue("windowState", self.saveState())
        settings.setValue("graphic/config", json.dumps(self._graphic_view.get_config()))

    def _restore_plot_signals(self):
        """Restore persisted plot signals whose DBC is now loaded."""
        if not getattr(self, "_pending_plot_signals", None):
            return
        from PySide6.QtGui import QColor
        remaining = []
        restored = 0
        for entry in self._pending_plot_signals:
            name = entry.get("name", "")
            if "." not in name:
                continue
            if name in self._graphic_view.get_plotted_signals():
                continue
            if self._dbc_manager.get_signal(name) is None:
                remaining.append(entry)  # DBC not loaded yet — keep waiting
                continue
            msg_name, sig_name = name.rsplit(".", 1)
            kwargs = self._signal_plot_kwargs(msg_name, sig_name)
            if entry.get("color"):
                kwargs["color"] = QColor(entry["color"])
            if self._graphic_view.add_signal(**kwargs):
                if not entry.get("visible", True):
                    self._graphic_view.set_signal_visible(name, False)
                    self._graphic_view._sidebar.set_checked(name, False)
                restored += 1
        self._pending_plot_signals = remaining
        if restored:
            self._statusbar.showMessage(f"Restored {restored} plotted signal(s)", 3000)

    def closeEvent(self, event):
        """Handle window close event."""
        self._save_settings()
        self._can_core.disconnect()
        self._log_manager.stop_recording()
        self._log_manager.stop_playback()
        event.accept()
