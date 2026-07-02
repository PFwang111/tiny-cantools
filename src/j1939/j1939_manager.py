"""J1939 Manager - handles J1939 protocol parsing and TP (Transport Protocol) multi-packet reassembly."""

import logging
from typing import Dict, Optional, List, Callable
from collections import defaultdict
import time

from .j1939_message import J1939Message, encode_j1939_id
from ..core.message import CANMessage

logger = logging.getLogger(__name__)

# J1939 TP constants
TP_PGN = 0xEC00  # Connection Management (TP.CM)
TP_DT_PGN = 0xEB00  # Data Transfer (TP.DT)

TP_CM_RTS = 16      # Request to Send
TP_CM_CTS = 17      # Clear to Send
TP_CM_EOM = 19      # End of Message Ack
TP_CM_ABORT = 255   # Abort
TP_CM_BAM = 32      # Broadcast Announce Message


class TPSession:
    """J1939 Transport Protocol session."""

    def __init__(self, pgn: int, sa: int, da: int, total_size: int, num_packets: int):
        self.pgn = pgn
        self.sa = sa
        self.da = da
        self.total_size = total_size
        self.num_packets = num_packets
        self.received_packets = 0
        self.data = bytearray()
        self.start_time = time.time()
        self.complete = False
        self.error = None

    def add_packet(self, sequence: int, data: bytes) -> bool:
        """Add a data packet. Returns True if complete."""
        expected_seq = self.received_packets + 1
        if sequence != expected_seq:
            self.error = f"Sequence error: expected {expected_seq}, got {sequence}"
            logger.warning(self.error)
            return False

        self.data.extend(data)
        self.received_packets += 1

        if self.received_packets >= self.num_packets:
            self.complete = True
            # Trim to total_size
            self.data = self.data[:self.total_size]
            return True
        return False

    def is_timed_out(self, timeout: float = 10.0) -> bool:
        """Check if session has timed out."""
        return time.time() - self.start_time > timeout


class J1939Manager:
    """J1939 protocol manager - handles ID parsing and TP reassembly."""

    def __init__(self):
        self._tp_sessions: Dict[str, TPSession] = {}  # key: "sa_da_pgn"
        self._bam_sessions: Dict[str, TPSession] = {}  # key: "sa_pgn"
        self._emitter_callbacks: Dict[str, List[Callable]] = defaultdict(list)
        self._enabled = True

    def on(self, event: str, callback: Callable):
        """Register event callback."""
        if callback not in self._emitter_callbacks[event]:
            self._emitter_callbacks[event].append(callback)

    def _emit(self, event: str, *args):
        """Emit event to callbacks."""
        for callback in list(self._emitter_callbacks[event]):
            try:
                callback(*args)
            except Exception as e:
                logger.warning(f"J1939 callback error: {e}")

    def process_message(self, msg: CANMessage) -> Optional[J1939Message]:
        """Process a CAN message, returning J1939Message if applicable."""
        if not self._enabled or not msg.is_extended_id:
            return None

        jmsg = J1939Message.from_can_message(msg)

        # Check for TP messages
        if jmsg.pgn == TP_PGN:
            self._handle_tp_cm(jmsg)
            return jmsg

        if jmsg.pgn == TP_DT_PGN:
            self._handle_tp_dt(jmsg)
            return jmsg

        return jmsg

    def _handle_tp_cm(self, jmsg: J1939Message):
        """Handle TP Connection Management message."""
        if len(jmsg.data) < 8:
            return

        control_byte = jmsg.data[0]
        pgn = jmsg.data[5] | (jmsg.data[6] << 8) | (jmsg.data[7] << 16)
        sa = jmsg.sa
        da = jmsg.da if jmsg.da is not None else 0xFF

        if control_byte == TP_CM_RTS:
            total_size = jmsg.data[1] | (jmsg.data[2] << 8)
            num_packets = jmsg.data[3]
            session_key = f"{sa}_{da}_{pgn}"
            self._tp_sessions[session_key] = TPSession(pgn, sa, da, total_size, num_packets)
            logger.info(f"TP RTS: PGN=0x{pgn:04X}, SA=0x{sa:02X}, DA=0x{da:02X}, "
                       f"size={total_size}, packets={num_packets}")

        elif control_byte == TP_CM_BAM:
            total_size = jmsg.data[1] | (jmsg.data[2] << 8)
            num_packets = jmsg.data[3]
            session_key = f"{sa}_{pgn}"
            self._bam_sessions[session_key] = TPSession(pgn, sa, 0xFF, total_size, num_packets)
            logger.info(f"TP BAM: PGN=0x{pgn:04X}, SA=0x{sa:02X}, "
                       f"size={total_size}, packets={num_packets}")

        elif control_byte == TP_CM_ABORT:
            session_key = f"{sa}_{da}_{pgn}"
            if session_key in self._tp_sessions:
                del self._tp_sessions[session_key]
            logger.warning(f"TP ABORT: PGN=0x{pgn:04X}, SA=0x{sa:02X}, DA=0x{da:02X}")

    def _handle_tp_dt(self, jmsg: J1939Message):
        """Handle TP Data Transfer message."""
        if len(jmsg.data) < 1:
            return

        sequence = jmsg.data[0]
        data = jmsg.data[1:8]
        sa = jmsg.sa

        # Try to match with existing sessions
        for sessions_dict in [self._tp_sessions, self._bam_sessions]:
            for key, session in list(sessions_dict.items()):
                if session.sa == sa:
                    if session.add_packet(sequence, data):
                        if session.complete:
                            logger.info(f"TP complete: PGN=0x{session.pgn:04X}, "
                                       f"SA=0x{session.sa:02X}, size={len(session.data)}")
                            self._emit('tp_complete', session)
                            del sessions_dict[key]
                    break

    def get_active_sessions(self) -> List[TPSession]:
        """Get all active TP sessions."""
        return list(self._tp_sessions.values()) + list(self._bam_sessions.values())

    def cleanup_sessions(self, timeout: float = 10.0):
        """Remove timed out sessions."""
        for sessions_dict in [self._tp_sessions, self._bam_sessions]:
            for key in list(sessions_dict.keys()):
                if sessions_dict[key].is_timed_out(timeout):
                    logger.warning(f"TP session timeout: {key}")
                    del sessions_dict[key]

    def reset(self):
        """Clear all sessions."""
        self._tp_sessions.clear()
        self._bam_sessions.clear()

    @property
    def enabled(self) -> bool:
        return self._enabled

    @enabled.setter
    def enabled(self, value: bool):
        self._enabled = value

    def decode_pgn_name(self, pgn: int) -> str:
        """Decode PGN to a human-readable name (if known)."""
        # Common J1939 PGNs
        pgn_names = {
            0xF004: "Electronic Engine Controller 1 (EEC1)",
            0xF005: "Electronic Engine Controller 2 (EEC2)",
            0xF006: "Electronic Engine Controller 3 (EEC3)",
            0xFEF1: "Vehicle Distance",
            0xFEF2: "Vehicle Distance (High Resolution)",
            0xFEF5: "Ambient Conditions",
            0xFEF6: "Inlet/Exhaust Conditions",
            0xFEF7: "Vehicle Electrical Power",
            0xFEFC: "Dash Display",
            0xFEE8: "Vehicle Speed & Distance",
            0xFEE9: "Component Identification",
            0xFEEA: "Vehicle Identification",
            0xFEEB: "Software Identification",
            0xFEEC: "Engine Configuration",
            0xFEED: "Engine Fluid Level/Pressure",
            0xFEEE: "Engine Temperature",
            0xFEEF: "Engine Operating Hours",
            0xFEE5: "Engine Hours, Revolutions",
            0xFEE6: "Time/Date",
            0xFEE7: "Vehicle Hours",
            0xFEFF: "Diagnostic Message",
            0xFECA: "DM1 (Active Diagnostic Codes)",
            0xFECB: "DM2 (Previously Active DTCs)",
            0xFECC: "DM3 (Diagnostic Data Clear)",
            0xFECD: "DM4 (Freeze Frame Parameters)",
            0xFECE: "DM5 (Diagnostic Readiness)",
            0xFECF: "DM6 (Diagnostic Test Results)",
            TP_PGN: "TP Connection Management",
            TP_DT_PGN: "TP Data Transfer",
        }
        return pgn_names.get(pgn, f"Unknown PGN 0x{pgn:04X}")
