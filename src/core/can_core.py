"""CAN Core Engine for CANalyzer - manages CAN interface and message flow."""

import logging
import time
from typing import Optional, Callable, List
from enum import Enum

from PySide6.QtCore import QObject, Signal, QThread, QMutex, QMutexLocker
import can

from .message import CANMessage, Direction, ConnectionState

logger = logging.getLogger(__name__)


class CANReceiver(QThread):
    """CAN message receiver thread."""

    message_received = Signal(CANMessage)
    error_occurred = Signal(str)

    def __init__(self, bus: can.BusABC):
        super().__init__()
        self.bus = bus
        self.running = False

    def run(self):
        self.running = True
        while self.running:
            try:
                can_msg = self.bus.recv(timeout=0.1)
                if can_msg:
                    msg = CANMessage(
                        timestamp=can_msg.timestamp,
                        channel=getattr(can_msg, 'channel', 0) or 0,
                        arbitration_id=can_msg.arbitration_id,
                        is_extended_id=can_msg.is_extended_id,
                        is_fd=getattr(can_msg, 'is_fd', False),
                        is_error_frame=can_msg.is_error_frame,
                        dlc=can_msg.dlc,
                        data=can_msg.data,
                        direction=Direction.RX
                    )
                    self.message_received.emit(msg)
            except can.CanError as e:
                self.error_occurred.emit(f"CAN receive error: {e}")
            except Exception as e:
                if self.running:
                    self.error_occurred.emit(f"Receive error: {e}")

    def stop(self):
        self.running = False
        self.wait(500)


class CANCore(QObject):
    """CAN Core Engine - manages CAN interface and message flow."""

    # Signals
    message_received = Signal(CANMessage)       # Message received
    message_sent = Signal(CANMessage)           # Message sent
    state_changed = Signal(ConnectionState)     # Connection state changed
    error_occurred = Signal(str)                # Error message
    stats_updated = Signal(int, int)            # rx_count, tx_count

    def __init__(self):
        super().__init__()
        self.bus: Optional[can.BusABC] = None
        self.state = ConnectionState.DISCONNECTED
        self.receiver: Optional[CANReceiver] = None
        self._rx_count = 0
        self._tx_count = 0
        self._mutex = QMutex()
        self._last_message_times: dict = {}  # For cycle time calculation

    def connect(self, interface: str, channel: str, bitrate: int = 500000,
                fd: bool = False, data_bitrate: int = 2000000) -> bool:
        """Connect to CAN interface."""
        if self.state == ConnectionState.CONNECTED:
            self.disconnect()

        self.state_changed.emit(ConnectionState.CONNECTING)

        try:
            kwargs = {
                'interface': interface,
                'channel': channel,
                'bitrate': bitrate,
            }

            if fd:
                kwargs['fd'] = True
                kwargs['data_bitrate'] = data_bitrate

            self.bus = can.Bus(**kwargs)
            self.state = ConnectionState.CONNECTED

            # Start receiver thread
            self.receiver = CANReceiver(self.bus)
            self.receiver.message_received.connect(self._on_message_received)
            self.receiver.error_occurred.connect(self.error_occurred)
            self.receiver.start()

            self.state_changed.emit(ConnectionState.CONNECTED)
            logger.info(f"Connected to CAN: {interface} {channel} @ {bitrate}bps")
            return True

        except Exception as e:
            self.state = ConnectionState.ERROR
            self.state_changed.emit(ConnectionState.ERROR)
            self.error_occurred.emit(f"Connection failed: {e}")
            logger.error(f"Failed to connect: {e}")
            return False

    def disconnect(self):
        """Disconnect from CAN interface."""
        if self.receiver:
            self.receiver.stop()
            self.receiver = None

        if self.bus:
            try:
                self.bus.shutdown()
            except Exception as e:
                logger.warning(f"Bus shutdown error: {e}")
            self.bus = None

        self.state = ConnectionState.DISCONNECTED
        self._rx_count = 0
        self._tx_count = 0
        self._last_message_times.clear()
        self.state_changed.emit(ConnectionState.DISCONNECTED)
        logger.info("Disconnected from CAN")

    def send_message(self, msg: CANMessage) -> bool:
        """Send a CAN message."""
        if not self.bus or self.state != ConnectionState.CONNECTED:
            self.error_occurred.emit("Not connected to CAN bus")
            return False

        try:
            can_msg = can.Message(
                arbitration_id=msg.arbitration_id,
                data=msg.data,
                is_extended_id=msg.is_extended_id,
                is_fd=msg.is_fd,
                dlc=msg.dlc
            )
            self.bus.send(can_msg)

            msg.direction = Direction.TX
            msg.timestamp = time.time()
            self._tx_count += 1
            self.message_sent.emit(msg)
            return True

        except Exception as e:
            self.error_occurred.emit(f"Send failed: {e}")
            logger.error(f"Send error: {e}")
            return False

    def send_raw(self, arbitration_id: int, data: bytes,
                 is_extended_id: bool = False, is_fd: bool = False) -> bool:
        """Send raw CAN message."""
        msg = CANMessage(
            arbitration_id=arbitration_id,
            data=data,
            is_extended_id=is_extended_id,
            is_fd=is_fd,
            dlc=len(data)
        )
        return self.send_message(msg)

    def _on_message_received(self, msg: CANMessage):
        """Handle received message."""
        with QMutexLocker(self._mutex):
            self._rx_count += 1

            # Calculate cycle time
            key = (msg.channel, msg.arbitration_id)
            if key in self._last_message_times:
                msg.cycle_time = (msg.timestamp - self._last_message_times[key]) * 1000
            self._last_message_times[key] = msg.timestamp

            msg.count = self._rx_count

        self.message_received.emit(msg)
        self.stats_updated.emit(self._rx_count, self._tx_count)

    @property
    def is_connected(self) -> bool:
        return self.state == ConnectionState.CONNECTED

    @property
    def rx_count(self) -> int:
        with QMutexLocker(self._mutex):
            return self._rx_count

    @property
    def tx_count(self) -> int:
        with QMutexLocker(self._mutex):
            return self._tx_count

    def get_available_interfaces(self) -> List[str]:
        """Get list of available CAN interfaces."""
        return can.interfaces.VALID_INTERFACES
