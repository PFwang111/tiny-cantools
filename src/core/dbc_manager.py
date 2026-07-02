"""DBC Manager for CANalyzer - parses and manages DBC database files."""

import os
import logging
from typing import Dict, Optional, List, Tuple, Any
from pathlib import Path

from PySide6.QtCore import QObject, Signal as QtSignal
import cantools
from cantools.database import Database, Message
from cantools.database.can.signal import Signal as CanSignal

from .message import CANMessage, SignalValue

logger = logging.getLogger(__name__)


class DBCManager(QObject):
    """DBC database manager - parses and manages DBC files."""

    database_loaded = QtSignal(str)      # DBC loaded successfully
    database_unloaded = QtSignal(str)    # DBC unloaded
    database_error = QtSignal(str, str)  # name, error message

    def __init__(self):
        super().__init__()
        self.databases: Dict[str, Database] = {}  # name -> Database
        self.message_map: Dict[int, Message] = {}  # can_id -> Message
        self.signal_map: Dict[str, CanSignal] = {}    # full_name -> Signal

    def load_database(self, filepath: str) -> Optional[str]:
        """Load a DBC file, return database name or None on failure."""
        try:
            path = Path(filepath)
            if not path.exists():
                raise FileNotFoundError(f"DBC file not found: {filepath}")

            name = path.stem
            db = cantools.database.load_file(str(path))
            self.databases[name] = db

            # Build message map
            for msg in db.messages:
                self.message_map[msg.frame_id] = msg
                # Also map with extended id flag if applicable
                if msg.is_extended_frame:
                    self.message_map[msg.frame_id | 0x80000000] = msg

            # Build signal map
            for msg in db.messages:
                for sig in msg.signals:
                    full_name = f"{msg.name}.{sig.name}"
                    self.signal_map[full_name] = sig

            logger.info(f"Loaded DBC database: {name} ({len(db.messages)} messages, {len(self.signal_map)} signals)")
            self.database_loaded.emit(name)
            return name

        except Exception as e:
            logger.error(f"Failed to load DBC {filepath}: {e}")
            self.database_error.emit(filepath, str(e))
            return None

    def unload_database(self, name: str) -> bool:
        """Unload a DBC database."""
        if name not in self.databases:
            return False

        db = self.databases.pop(name)

        # Remove messages from map
        for msg in db.messages:
            self.message_map.pop(msg.frame_id, None)
            self.message_map.pop(msg.frame_id | 0x80000000, None)
            for sig in msg.signals:
                full_name = f"{msg.name}.{sig.name}"
                self.signal_map.pop(full_name, None)

        logger.info(f"Unloaded DBC database: {name}")
        self.database_unloaded.emit(name)
        return True

    def get_database(self, name: str) -> Optional[Database]:
        """Get a loaded database by name."""
        return self.databases.get(name)

    def get_database_names(self) -> List[str]:
        """Get list of loaded database names."""
        return list(self.databases.keys())

    def get_message_by_id(self, can_id: int) -> Optional[Message]:
        """Get message definition by CAN ID."""
        # Try exact match first
        if can_id in self.message_map:
            return self.message_map[can_id]
        # Try without extended flag
        return self.message_map.get(can_id & 0x7FFFFFFF)

    def get_signal(self, full_name: str) -> Optional[CanSignal]:
        """Get signal definition by full name (Message.Signal)."""
        return self.signal_map.get(full_name)

    def decode_message(self, can_id: int, data: bytes) -> Dict[str, SignalValue]:
        """Decode raw CAN data into signal values."""
        result = {}
        msg = self.get_message_by_id(can_id)
        if not msg:
            return result

        try:
            decoded = msg.decode(data)
            for sig_name, value in decoded.items():
                sig = msg.get_signal_by_name(sig_name)
                raw_value = int(value) if isinstance(value, (int, float)) else 0
                physical_value = float(value) if isinstance(value, (int, float)) else 0.0

                # Note: cantools msg.decode() already applies scale and offset
                # So physical_value is already correct from standard decode
                # For raw value, get unscaled value
                if sig:
                    try:
                        raw_unscaled = msg.decode(data, decode_choices=False, scaling=False)
                        raw_value = int(raw_unscaled.get(sig_name, 0))
                    except Exception:
                        raw_value = int(value) if isinstance(value, (int, float)) else 0

                # Get enum value if available
                enum_value = ""
                if sig and sig.choices and raw_value in sig.choices:
                    enum_value = str(sig.choices[raw_value])

                result[sig_name] = SignalValue(
                    name=sig_name,
                    raw_value=raw_value,
                    physical_value=physical_value,
                    unit=getattr(sig, 'unit', '') or '',
                    enum_value=enum_value,
                    min_value=getattr(sig, 'minimum', None),
                    max_value=getattr(sig, 'maximum', None)
                )
        except Exception as e:
            logger.warning(f"Decode error for ID 0x{can_id:X}: {e}")

        return result

    def encode_message(self, message_name: str, signals: Dict[str, float]) -> Optional[bytes]:
        """Encode signal values into CAN data bytes."""
        for db in self.databases.values():
            try:
                msg = db.get_message_by_name(message_name)
                return msg.encode(signals)
            except Exception:
                continue
        return None

    def get_all_messages(self) -> List[Tuple[str, Message]]:
        """Get all messages from all databases as (db_name, message) tuples."""
        result = []
        for name, db in self.databases.items():
            for msg in db.messages:
                result.append((name, msg))
        return result

    def get_all_signals(self) -> List[Tuple[str, str, CanSignal]]:
        """Get all signals as (db_name, msg_name, signal) tuples."""
        result = []
        for name, db in self.databases.items():
            for msg in db.messages:
                for sig in msg.signals:
                    result.append((name, msg.name, sig))
        return result

    def clear(self):
        """Unload all databases."""
        names = list(self.databases.keys())
        for name in names:
            self.unload_database(name)
