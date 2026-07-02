"""Log Manager for CANalyzer - handles recording and playback of CAN messages."""

import logging
import threading
import time
from typing import Optional, List, Callable
from pathlib import Path
from datetime import datetime

import can

from .base import EventEmitter
from .message import CANMessage, Direction

logger = logging.getLogger(__name__)


class BLFWriter:
    """Write CAN messages to BLF (Binary Log File) format."""

    def __init__(self, filepath: str):
        self.filepath = filepath
        self._writer = None

    def open(self):
        """Open BLF file for writing."""
        self._writer = can.BLFWriter(self.filepath)
        logger.info(f"BLF recording started: {self.filepath}")

    def write_message(self, msg: CANMessage):
        """Write a single CAN message to BLF."""
        if not self._writer:
            return

        can_msg = can.Message(
            timestamp=msg.timestamp,
            arbitration_id=msg.arbitration_id,
            data=msg.data,
            is_extended_id=msg.is_extended_id,
            is_fd=msg.is_fd,
            dlc=msg.dlc,
            channel=msg.channel,
            is_error_frame=msg.is_error_frame,
            is_rx=(msg.direction == Direction.RX),
        )
        self._writer.on_message_received(can_msg)

    def close(self):
        """Close BLF file."""
        if self._writer:
            self._writer.stop()
            self._writer = None
            logger.info("BLF recording stopped")


class BLFReader:
    """Read CAN messages from BLF format file."""

    @staticmethod
    def read(filepath: str) -> List[CANMessage]:
        """Read all messages from a BLF file."""
        messages = []
        path = Path(filepath)
        if not path.exists():
            logger.error(f"BLF file not found: {filepath}")
            return messages

        try:
            with can.BLFReader(filepath) as reader:
                for can_msg in reader:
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
                    messages.append(msg)
            logger.info(f"Read {len(messages)} messages from BLF file: {filepath}")
        except Exception as e:
            logger.error(f"Failed to read BLF file: {e}")

        return messages


class ASCWriter:
    """Write CAN messages to ASC format file."""

    def __init__(self, filepath: str):
        self.filepath = filepath
        self.file = None
        self.start_time = None

    def open(self):
        """Open the file and write header."""
        self.file = open(self.filepath, 'w', encoding='utf-8')
        self.start_time = datetime.now()
        self.file.write(f"date {self.start_time.strftime('%a %b %d %H:%M:%S.%f')[:-3]} {self.start_time.strftime('%Y')}\n")
        self.file.write("base hex  timestamps absolute\n")
        self.file.write("internal events logged\n")
        self.file.write("// version 8.0.0\n")
        self.file.write("// CANalyzer compatible log file\n")
        self.file.write("// CANalyzer - CAN Bus Analysis Tool\n\n")
        logger.info(f"ASC recording started: {self.filepath}")

    def write_message(self, msg: CANMessage):
        """Write a single CAN message to the file."""
        if not self.file:
            return

        timestamp = msg.timestamp
        if self.start_time:
            # Convert to relative time from start
            timestamp = msg.timestamp - time.time() + time.time()

        channel = msg.channel + 1  # ASC channels are 1-based
        dir_str = "Tx" if msg.direction == Direction.TX else "Rx"
        id_str = f"{msg.arbitration_id:08X}" if msg.is_extended_id else f"{msg.arbitration_id:03X}"
        data_str = " ".join(f"{b:02X}" for b in msg.data)

        if msg.is_error_frame:
            line = f"{timestamp:10.6f} {channel} ErrorFrame\n"
        elif msg.is_fd:
            line = f"{timestamp:10.6f} {channel} {id_str} {dir_str} d {msg.dlc} {data_str}\n"
        else:
            line = f"{timestamp:10.6f} {channel} {id_str} {dir_str} d {msg.dlc} {data_str}\n"

        self.file.write(line)

    def close(self):
        """Close the file."""
        if self.file:
            self.file.close()
            self.file = None
            logger.info("ASC recording stopped")


class ASCReader:
    """Read CAN messages from ASC format file."""

    @staticmethod
    def read(filepath: str) -> List[CANMessage]:
        """Read all messages from an ASC file."""
        messages = []
        path = Path(filepath)
        if not path.exists():
            logger.error(f"ASC file not found: {filepath}")
            return messages

        base_time = None
        with open(filepath, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith('//'):
                    continue

                # Parse date line
                if line.startswith('date '):
                    continue

                # Parse message line
                parts = line.split()
                if len(parts) < 5:
                    continue

                try:
                    timestamp = float(parts[0])
                    if base_time is None:
                        base_time = timestamp

                    channel = int(parts[1]) - 1  # 0-based

                    # Check for ErrorFrame
                    if parts[2] == 'ErrorFrame':
                        msg = CANMessage(
                            timestamp=timestamp,
                            channel=channel,
                            is_error_frame=True
                        )
                        messages.append(msg)
                        continue

                    can_id = int(parts[2], 16)
                    is_extended = len(parts[2]) > 3
                    direction = Direction.TX if parts[3] == 'Tx' else Direction.RX

                    # Find data start
                    dlc = 0
                    data = []
                    for i, p in enumerate(parts):
                        if p == 'd' or p == 'D':
                            if i + 1 < len(parts):
                                dlc = int(parts[i + 1])
                                data_start = i + 2
                                data = [int(parts[j], 16) for j in range(data_start, data_start + dlc)
                                        if j < len(parts)]
                            break

                    msg = CANMessage(
                        timestamp=timestamp,
                        channel=channel,
                        arbitration_id=can_id,
                        is_extended_id=is_extended,
                        dlc=dlc,
                        data=bytes(data),
                        direction=direction
                    )
                    messages.append(msg)

                except (ValueError, IndexError) as e:
                    logger.warning(f"Failed to parse ASC line: {line} - {e}")
                    continue

        logger.info(f"Read {len(messages)} messages from ASC file: {filepath}")
        return messages


class PlaybackEngine(threading.Thread):
    """Playback engine for ASC/BLF files."""

    def __init__(self, messages: List[CANMessage], speed: float = 1.0, loop: bool = False):
        super().__init__(daemon=True)
        self.messages = messages
        self.speed = speed
        self.loop = loop
        self.current_index = 0
        self.running = False
        self.paused = False
        self._lock = threading.Lock()
        # EventEmitter for callbacks
        self._emitter = EventEmitter()

    def on(self, event: str, callback: Callable):
        """Register event callback."""
        self._emitter.on(event, callback)

    def _emit(self, event: str, *args):
        """Emit event to callbacks."""
        self._emitter.emit(event, *args)

    def run(self):
        self.running = True
        self._emit('playback_started')

        while self.running:
            if not self.messages:
                break

            start_time = time.perf_counter()
            first_msg_time = self.messages[0].timestamp

            while self.running and self.current_index < len(self.messages):
                with self._lock:
                    if self.paused:
                        time.sleep(0.01)
                        continue
                    idx = self.current_index

                msg = self.messages[idx]
                target_time = (msg.timestamp - first_msg_time) / self.speed
                elapsed = time.perf_counter() - start_time

                if target_time > elapsed:
                    sleep_time = min(target_time - elapsed, 0.1)
                    time.sleep(sleep_time)
                    continue

                self._emit('message_ready', msg)

                with self._lock:
                    self.current_index += 1
                    progress = self.current_index / len(self.messages)

                self._emit('playback_progress', progress)

            if not self.loop:
                break

            with self._lock:
                self.current_index = 0

        self.running = False
        self._emit('playback_finished')
        self._emit('playback_stopped')

    def pause(self):
        with self._lock:
            self.paused = not self.paused

    def stop(self):
        self.running = False
        if self.is_alive():
            self.join(timeout=1.0)

    def seek(self, timestamp: float):
        """Seek to message closest to timestamp."""
        with self._lock:
            for i, msg in enumerate(self.messages):
                if msg.timestamp >= timestamp:
                    self.current_index = i
                    break

    def set_speed(self, speed: float):
        """Set playback speed."""
        with self._lock:
            self.speed = max(0.1, speed)


class LogManager(EventEmitter):
    """Log recording and playback manager."""

    def __init__(self):
        super().__init__()
        self._writer: Optional[ASCWriter] = None
        self._recording = False
        self._playback_engine: Optional[PlaybackEngine] = None
        self._messages: List[CANMessage] = []
        self._lock = threading.Lock()

    def start_recording(self, filepath: str, format: str = 'asc') -> bool:
        """Start recording to file."""
        if self._recording:
            return False

        try:
            format_lower = format.lower()
            if format_lower == 'asc':
                self._writer = ASCWriter(filepath)
                self._writer.open()
            elif format_lower == 'blf':
                self._writer = BLFWriter(filepath)
                self._writer.open()
            else:
                logger.warning(f"Format {format} not yet supported, using ASC")
                self._writer = ASCWriter(filepath)
                self._writer.open()

            self._recording = True
            self.emit('recording_started', filepath)
            logger.info(f"Recording started: {filepath} ({format})")
            return True

        except Exception as e:
            logger.error(f"Failed to start recording: {e}")
            return False

    def stop_recording(self):
        """Stop recording."""
        if self._writer:
            self._writer.close()
            self._writer = None
        self._recording = False
        self.emit('recording_stopped')
        logger.info("Recording stopped")

    def write_message(self, msg: CANMessage):
        """Write a message to the current recording."""
        if self._recording and self._writer:
            self._writer.write_message(msg)

    def is_recording(self) -> bool:
        return self._recording

    def start_playback(self, filepath: str, speed: float = 1.0, loop: bool = False) -> bool:
        """Start playback from file."""
        with self._lock:
            if self._playback_engine and self._playback_engine.is_alive():
                return False

        # Read messages from file
        ext = Path(filepath).suffix.lower()
        if ext == '.asc':
            self._messages = ASCReader.read(filepath)
        elif ext == '.blf':
            self._messages = BLFReader.read(filepath)
        else:
            logger.error(f"Unsupported playback format: {ext}")
            return False

        if not self._messages:
            logger.warning("No messages to playback")
            return False

        self._playback_engine = PlaybackEngine(self._messages, speed, loop)
        self._playback_engine.on('message_ready', self._on_playback_message)
        self._playback_engine.on('playback_stopped', lambda: self.emit('playback_stopped'))
        self._playback_engine.on('playback_progress', lambda p: self.emit('playback_progress', p))
        self._playback_engine.on('playback_finished', lambda: self.emit('playback_finished'))
        self._playback_engine.start()

        self.emit('playback_started')
        logger.info(f"Playback started: {filepath} ({len(self._messages)} messages)")
        return True

    def pause_playback(self):
        """Pause/resume playback."""
        if self._playback_engine:
            self._playback_engine.pause()

    def stop_playback(self):
        """Stop playback."""
        if self._playback_engine:
            self._playback_engine.stop()
            self._playback_engine = None
        self._messages = []

    def seek_playback(self, timestamp: float):
        """Seek to timestamp in playback."""
        if self._playback_engine:
            self._playback_engine.seek(timestamp)

    def set_playback_speed(self, speed: float):
        """Set playback speed."""
        if self._playback_engine:
            self._playback_engine.set_speed(speed)

    def is_playing(self) -> bool:
        return self._playback_engine is not None and self._playback_engine.running

    def _on_playback_message(self, msg: CANMessage):
        """Handle playback message."""
        # This will be connected to CANCore or other consumers
        self.emit('playback_message', msg)
