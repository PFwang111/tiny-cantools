"""Configuration system for CANalyzer CLI and daemon modes.

Supports JSON configuration files for all recording, playback,
and J1939 parameters.
"""

import json
import logging
from pathlib import Path
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field, asdict

logger = logging.getLogger(__name__)


@dataclass
class ChannelConfig:
    """Single CAN channel configuration."""
    name: str = "can0"           # e.g., can0, can1
    interface: str = "socketcan"  # socketcan, pcan, virtual, etc.
    bitrate: int = 500000
    fd: bool = False
    data_bitrate: int = 2000000


@dataclass
class OutputConfig:
    """Recording output configuration."""
    directory: str = "/tmp/canlogs"
    format: str = "asc"          # asc, blf
    file_prefix: str = "can"
    split_size_mb: int = 0       # 0 = no split
    split_time_min: int = 0      # 0 = no split
    max_files: int = 100
    max_age_days: int = 7


@dataclass
class FilterConfig:
    """Recording filter configuration."""
    can_ids: List[int] = field(default_factory=list)
    id_ranges: List[List[int]] = field(default_factory=list)
    channels: List[int] = field(default_factory=list)
    direction: str = "all"       # rx, tx, all
    pgns: List[int] = field(default_factory=list)


@dataclass
class J1939Config:
    """J1939 configuration."""
    enabled: bool = False
    dbc: str = ""


@dataclass
class DaemonConfig:
    """Daemon mode configuration."""
    status_socket: str = "/tmp/canrecorder.sock"
    log_level: str = "info"
    auto_start: bool = True
    min_disk_space_mb: int = 1024
    disk_check_interval_sec: int = 60


@dataclass
class AppConfig:
    """Full application configuration."""
    mode: str = "gui"            # gui, record, playback, daemon
    channels: List[ChannelConfig] = field(default_factory=lambda: [ChannelConfig()])
    output: OutputConfig = field(default_factory=OutputConfig)
    filter: FilterConfig = field(default_factory=FilterConfig)
    j1939: J1939Config = field(default_factory=J1939Config)
    daemon: DaemonConfig = field(default_factory=DaemonConfig)
    playback_file: str = ""
    playback_speed: float = 1.0
    playback_loop: bool = False
    playback_channel_map: Dict[int, int] = field(default_factory=dict)

    @classmethod
    def from_file(cls, filepath: str) -> "AppConfig":
        """Load configuration from JSON file."""
        path = Path(filepath)
        if not path.exists():
            raise FileNotFoundError(f"Config file not found: {filepath}")

        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)

        return cls.from_dict(data)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AppConfig":
        """Load configuration from dictionary."""
        # Parse channels
        channels = []
        for ch_data in data.get('channels', []):
            channels.append(ChannelConfig(**ch_data))

        config = cls(
            mode=data.get('mode', 'gui'),
            channels=channels,
            output=OutputConfig(**data.get('output', {})),
            filter=FilterConfig(**data.get('filter', {})),
            j1939=J1939Config(**data.get('j1939', {})),
            daemon=DaemonConfig(**data.get('daemon', {})),
            playback_file=data.get('playback_file', ''),
            playback_speed=data.get('playback_speed', 1.0),
            playback_loop=data.get('playback_loop', False),
            playback_channel_map=data.get('playback_channel_map', {}),
        )
        return config

    def to_dict(self) -> Dict[str, Any]:
        """Export configuration to dictionary."""
        return {
            'mode': self.mode,
            'channels': [asdict(ch) for ch in self.channels],
            'output': asdict(self.output),
            'filter': asdict(self.filter),
            'j1939': asdict(self.j1939),
            'daemon': asdict(self.daemon),
            'playback_file': self.playback_file,
            'playback_speed': self.playback_speed,
            'playback_loop': self.playback_loop,
            'playback_channel_map': self.playback_channel_map,
        }

    def to_file(self, filepath: str):
        """Save configuration to JSON file."""
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(self.to_dict(), f, indent=2, ensure_ascii=False)

    def validate(self) -> List[str]:
        """Validate configuration and return list of errors."""
        errors = []

        if self.mode not in ('gui', 'record', 'playback', 'daemon'):
            errors.append(f"Invalid mode: {self.mode}")

        if not self.channels:
            errors.append("At least one channel must be configured")

        for i, ch in enumerate(self.channels):
            if not ch.name:
                errors.append(f"Channel {i}: name is required")
            if not ch.interface:
                errors.append(f"Channel {i}: interface is required")
            if ch.bitrate <= 0:
                errors.append(f"Channel {i}: bitrate must be positive")

        if self.mode in ('record', 'daemon'):
            if not self.output.directory:
                errors.append("output.directory is required for record/daemon mode")
            if self.output.split_size_mb < 0:
                errors.append("output.split_size_mb must be >= 0")
            if self.output.split_time_min < 0:
                errors.append("output.split_time_min must be >= 0")

        if self.mode == 'playback':
            if not self.playback_file:
                errors.append("playback_file is required for playback mode")
            if not Path(self.playback_file).exists():
                errors.append(f"playback_file not found: {self.playback_file}")
            if self.playback_speed <= 0:
                errors.append("playback_speed must be positive")

        if self.j1939.enabled and not self.j1939.dbc:
            errors.append("j1939.dbc is required when J1939 is enabled")

        return errors

    def __str__(self):
        return f"AppConfig(mode={self.mode}, channels={len(self.channels)})"
