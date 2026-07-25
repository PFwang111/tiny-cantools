"""CAN Message and Signal Value data models for CANalyzer."""

from dataclasses import dataclass, field
from typing import Dict, Optional, Any
from enum import Enum, auto


class Direction(Enum):
    """Message direction."""
    RX = auto()  # Received
    TX = auto()  # Transmitted


class ConnectionState(Enum):
    """CAN connection state."""
    DISCONNECTED = auto()
    CONNECTING = auto()
    CONNECTED = auto()
    ERROR = auto()


@dataclass
class SignalValue:
    """Decoded signal value."""
    name: str                 # Signal name
    raw_value: int            # Raw value (unsigned integer)
    physical_value: float     # Physical value (after scaling and offset)
    unit: str = ""            # Unit
    enum_value: str = ""      # Enum description (if applicable)
    min_value: Optional[float] = None  # Minimum value
    max_value: Optional[float] = None  # Maximum value

    def __str__(self):
        if self.enum_value:
            return f"{self.name}: {self.physical_value:.3f} {self.unit} ({self.enum_value})"
        return f"{self.name}: {self.physical_value:.3f} {self.unit}"


@dataclass
class CANMessage:
    """CAN message data model."""
    timestamp: float          # Timestamp (seconds, microsecond precision)
    channel: int = 0          # Channel number
    arbitration_id: int = 0   # CAN ID
    is_extended_id: bool = False  # Extended frame flag
    is_fd: bool = False       # CAN FD flag
    is_error_frame: bool = False  # Error frame flag
    dlc: int = 0              # Data length code
    data: bytes = field(default_factory=bytes)  # Data content
    direction: Direction = Direction.RX  # Direction

    # Parsed signal values (filled by DBC parser)
    signals: Dict[str, SignalValue] = field(default_factory=dict)

    # Associated DBC message definition (optional)
    dbc_message: Any = None

    # Cycle time in ms (computed dynamically)
    cycle_time: Optional[float] = None

    # Count of occurrences
    count: int = 1

    # Original absolute timestamp (set when `timestamp` is normalized to a
    # 0-based relative value, e.g. for log playback); None when `timestamp`
    # is already absolute (live capture).
    absolute_timestamp: Optional[float] = None

    def __post_init__(self):
        if isinstance(self.data, list):
            self.data = bytes(self.data)

    @property
    def id_hex(self) -> str:
        """Return CAN ID as hex string."""
        if self.is_extended_id:
            return f"0x{self.arbitration_id:08X}"
        return f"0x{self.arbitration_id:03X}"

    @property
    def data_hex(self) -> str:
        """Return data as space-separated hex string."""
        return " ".join(f"{b:02X}" for b in self.data)

    @property
    def name(self) -> str:
        """Return message name from DBC if available."""
        if self.dbc_message:
            return getattr(self.dbc_message, 'name', 'Unknown')
        return "Unknown"

    def __str__(self):
        dir_str = "TX" if self.direction == Direction.TX else "RX"
        err_str = " ERR" if self.is_error_frame else ""
        fd_str = " FD" if self.is_fd else ""
        return f"[{self.timestamp:.6f}] Ch{self.channel} {dir_str}{err_str}{fd_str} {self.id_hex} [{self.dlc}] {self.data_hex}"
