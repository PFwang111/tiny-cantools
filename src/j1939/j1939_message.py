"""J1939 Message extension - adds PGN/SA/DA parsing for 29-bit CAN IDs.

J1939 29-bit CAN ID format:
    Bits 28-26: Priority (3 bits)
    Bits 25-24: Extended Data Page (EDP) + Data Page (DP) (2 bits)
    Bits 23-16: PDU Format (PF) (8 bits)
    Bits 15-8:  PDU Specific (PS) or Destination Address (DA) (8 bits)
    Bits 7-0:   Source Address (SA) (8 bits)

    PGN = (DP << 16) | (PF << 8) | PS (if PDU2 format, PF >= 240)
    PGN = (DP << 16) | (PF << 8)      (if PDU1 format, PF < 240, PS=DA)
"""

from typing import Optional

from ..core.message import CANMessage


class J1939Message(CANMessage):
    """J1939 message with PGN/SA/DA parsing."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # J1939 fields
        self.priority: int = 0
        self.edp: int = 0
        self.dp: int = 0
        self.pf: int = 0  # PDU Format
        self.ps: int = 0  # PDU Specific (or DA for PDU1)
        self.sa: int = 0  # Source Address
        self.pgn: int = 0  # Parameter Group Number
        self.da: Optional[int] = None  # Destination Address (PDU1 only)
        self.is_pdu1: bool = False  # True if PF < 240 (destination specific)
        self.is_pdu2: bool = False  # True if PF >= 240 (broadcast)

        if self.is_extended_id:
            self._parse_j1939_id()

    def _parse_j1939_id(self):
        """Parse 29-bit J1939 ID into components."""
        can_id = self.arbitration_id

        self.priority = (can_id >> 26) & 0x07
        self.edp = (can_id >> 25) & 0x01
        self.dp = (can_id >> 24) & 0x01
        self.pf = (can_id >> 16) & 0xFF
        self.ps = (can_id >> 8) & 0xFF
        self.sa = can_id & 0xFF

        if self.pf < 240:
            # PDU1 format: destination specific
            self.is_pdu1 = True
            self.da = self.ps
            self.pgn = (self.dp << 16) | (self.pf << 8)
        else:
            # PDU2 format: broadcast
            self.is_pdu2 = True
            self.pgn = (self.dp << 16) | (self.pf << 8) | self.ps

    @classmethod
    def from_can_message(cls, msg: CANMessage) -> "J1939Message":
        """Create J1939Message from a standard CANMessage."""
        jmsg = cls(
            timestamp=msg.timestamp,
            channel=msg.channel,
            arbitration_id=msg.arbitration_id,
            is_extended_id=msg.is_extended_id,
            is_fd=msg.is_fd,
            is_error_frame=msg.is_error_frame,
            dlc=msg.dlc,
            data=msg.data,
            direction=msg.direction,
        )
        jmsg.signals = msg.signals
        jmsg.dbc_message = msg.dbc_message
        jmsg.cycle_time = msg.cycle_time
        jmsg.count = msg.count
        return jmsg

    @property
    def pgn_hex(self) -> str:
        """Return PGN as hex string."""
        return f"0x{self.pgn:04X}"

    @property
    def sa_hex(self) -> str:
        """Return SA as hex string."""
        return f"0x{self.sa:02X}"

    @property
    def da_hex(self) -> Optional[str]:
        """Return DA as hex string, or None for PDU2."""
        if self.da is not None:
            return f"0x{self.da:02X}"
        return None

    @property
    def id_j1939_str(self) -> str:
        """Return J1939 formatted ID string."""
        if self.is_pdu1:
            return f"PGN={self.pgn_hex} SA={self.sa_hex} DA={self.da_hex}"
        return f"PGN={self.pgn_hex} SA={self.sa_hex} (Broadcast)"

    def __str__(self):
        base = super().__str__()
        if self.is_extended_id:
            return f"{base} [{self.id_j1939_str}]"
        return base


def encode_j1939_id(priority: int, pgn: int, sa: int, da: Optional[int] = None) -> int:
    """Encode J1939 parameters into a 29-bit CAN ID.

    Args:
        priority: 0-7
        pgn: Parameter Group Number (16-bit, includes DP/PF/PS)
        sa: Source Address (0-255)
        da: Destination Address for PDU1 (PF < 240), None for PDU2

    Returns:
        29-bit CAN arbitration ID
    """
    dp = (pgn >> 16) & 0x01
    pf = (pgn >> 8) & 0xFF
    ps = pgn & 0xFF

    if pf < 240 and da is not None:
        # PDU1: destination specific
        ps = da

    can_id = (priority & 0x07) << 26
    can_id |= (dp & 0x01) << 24
    can_id |= (pf & 0xFF) << 16
    can_id |= (ps & 0xFF) << 8
    can_id |= (sa & 0xFF)
    return can_id
