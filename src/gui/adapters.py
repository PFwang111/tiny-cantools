"""GUI Adapters - bridge pure Python EventEmitter to Qt Signals.

This module wraps the core modules (which have no Qt dependency)
with QObject adapters that emit Qt Signals, allowing existing GUI
code to work without modification.
"""

from PySide6.QtCore import QObject, Signal

from ..core.can_core import CANCore
from ..core.dbc_manager import DBCManager
from ..core.log_manager import LogManager
from ..core.filter_manager import FilterManager
from ..core.message import CANMessage, ConnectionState


class QtCANCore(QObject):
    """Qt adapter for CANCore - bridges EventEmitter to Qt Signals."""

    message_received = Signal(CANMessage)
    message_sent = Signal(CANMessage)
    state_changed = Signal(ConnectionState)
    error_occurred = Signal(str)
    stats_updated = Signal(int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._core = CANCore()
        # Bridge all events to Qt signals
        self._core.on('message_received', self.message_received.emit)
        self._core.on('message_sent', self.message_sent.emit)
        self._core.on('state_changed', self.state_changed.emit)
        self._core.on('error_occurred', self.error_occurred.emit)
        self._core.on('stats_updated', self.stats_updated.emit)

    def connect(self, interface: str, channel: str, bitrate: int = 500000,
                fd: bool = False, data_bitrate: int = 2000000) -> bool:
        return self._core.connect(interface, channel, bitrate, fd, data_bitrate)

    def disconnect(self):
        self._core.disconnect()

    def send_message(self, msg: CANMessage) -> bool:
        return self._core.send_message(msg)

    def send_raw(self, arbitration_id: int, data: bytes,
                 is_extended_id: bool = False, is_fd: bool = False) -> bool:
        return self._core.send_raw(arbitration_id, data, is_extended_id, is_fd)

    @property
    def is_connected(self) -> bool:
        return self._core.is_connected

    @property
    def rx_count(self) -> int:
        return self._core.rx_count

    @property
    def tx_count(self) -> int:
        return self._core.tx_count

    @property
    def state(self):
        return self._core.state

    @property
    def bus(self):
        return self._core.bus

    @property
    def receiver(self):
        return self._core.receiver

    def get_available_interfaces(self) -> list:
        return self._core.get_available_interfaces()


class QtDBCManager(QObject):
    """Qt adapter for DBCManager."""

    database_loaded = Signal(str)
    database_unloaded = Signal(str)
    database_error = Signal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._core = DBCManager()
        self._core.on('database_loaded', self.database_loaded.emit)
        self._core.on('database_unloaded', self.database_unloaded.emit)
        self._core.on('database_error', self.database_error.emit)

    def __getattr__(self, name):
        return getattr(self._core, name)


class QtLogManager(QObject):
    """Qt adapter for LogManager."""

    recording_started = Signal(str)
    recording_stopped = Signal()
    playback_started = Signal()
    playback_stopped = Signal()
    playback_progress = Signal(float)
    playback_finished = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._core = LogManager()
        self._core.on('recording_started', self.recording_started.emit)
        self._core.on('recording_stopped', self.recording_stopped.emit)
        self._core.on('playback_started', self.playback_started.emit)
        self._core.on('playback_stopped', self.playback_stopped.emit)
        self._core.on('playback_progress', self.playback_progress.emit)
        self._core.on('playback_finished', self.playback_finished.emit)

    def __getattr__(self, name):
        return getattr(self._core, name)


class QtFilterManager(QObject):
    """Qt adapter for FilterManager."""

    filters_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._core = FilterManager()
        self._core.on('filters_changed', self.filters_changed.emit)

    def __getattr__(self, name):
        return getattr(self._core, name)


# Convenience: create all adapters in one call
def create_adapters():
    """Create all Qt adapter instances."""
    return {
        'can_core': QtCANCore(),
        'dbc_manager': QtDBCManager(),
        'log_manager': QtLogManager(),
        'filter_manager': QtFilterManager(),
    }
