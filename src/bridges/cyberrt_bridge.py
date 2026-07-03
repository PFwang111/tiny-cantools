"""CyberRT bridge for Apollo autonomous driving middleware."""

import logging
import queue
import threading
import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Any

from .base_bridge import BaseBridge, BridgeMessage

logger = logging.getLogger(__name__)

# CyberRT availability flags
CYBER_AVAILABLE = False
CYBER_STUB_AVAILABLE = True  # Always available - fallback

try:
    from cyber_py3 import cyber
    from cyber_py3 import cyber_time
    CYBER_AVAILABLE = True
    logger.info("CyberRT Python API available (cyber_py3)")
except ImportError:
    logger.info("CyberRT Python API not available, using stub mode")

try:
    from cyber_record.record import RecordReader, RecordWriter
    CYBER_RECORD_AVAILABLE = True
except ImportError:
    CYBER_RECORD_AVAILABLE = False


@dataclass
class CyberMessage:
    """CyberRT message wrapper."""
    channel: str
    timestamp: float
    data: dict
    raw: Any = None


class CyberRTBridge(BaseBridge):
    """CyberRT bridge - connects to Apollo CyberRT middleware.
    
    Requires Apollo CyberRT installed at /opt/apollo/cyber or custom path.
    Falls back to stub mode if CyberRT is not available.
    """
    
    def __init__(self, cyber_path: Optional[str] = None):
        super().__init__()
        self._cyber_path = cyber_path or "/opt/apollo/cyber"
        self._node = None
        self._readers: Dict[str, Any] = {}
        self._writers: Dict[str, Any] = {}
        self._initialized = False
        
    def is_available(self) -> bool:
        return CYBER_AVAILABLE
    
    def initialize(self) -> bool:
        """Initialize CyberRT connection."""
        if not CYBER_AVAILABLE:
            logger.warning("CyberRT not available. Install Apollo or use CyberRTStub.")
            return False
            
        try:
            # Try to initialize cyber
            if not cyber.ok():
                cyber.init()
            
            self._node = cyber.Node("canalyzer_cyber_bridge")
            self._initialized = True
            self._running = True
            logger.info("CyberRT bridge initialized")
            return True
            
        except Exception as e:
            logger.error(f"CyberRT initialization failed: {e}")
            return False
    
    def subscribe(self, channel: str, 
                  callback: Callable[[BridgeMessage], None]) -> bool:
        """Subscribe to a CyberRT channel."""
        if not self._initialized or not self._node:
            return False
            
        with self._lock:
            if channel not in self._callbacks:
                self._callbacks[channel] = []
                self._start_reader(channel)
            self._callbacks[channel].append(callback)
            
        return True
    
    def _start_reader(self, channel: str):
        """Start a CyberRT reader for the channel."""
        # Dynamically import protobuf type based on channel name
        # This is a simplified approach - real implementation needs
        # the actual protobuf definition
        try:
            # Try to import common Apollo message types
            if "chassis" in channel.lower():
                from modules.canbus.proto import chassis_pb2
                msg_type = chassis_pb2.Chassis
                self._readers[channel] = self._node.create_reader(
                    channel, msg_type, 
                    lambda msg, ch=channel: self._on_chassis_message(ch, msg)
                )
            elif "localization" in channel.lower():
                from modules.localization.proto import localization_pb2
                msg_type = localization_pb2.LocalizationEstimate
                self._readers[channel] = self._node.create_reader(
                    channel, msg_type,
                    lambda msg, ch=channel: self._on_generic_message(ch, msg)
                )
            else:
                logger.warning(f"Unknown channel type for {channel}, using generic handler")
                # For unknown channels, we'll need the user to provide proto type
        except ImportError as e:
            logger.warning(f"Cannot import protobuf for {channel}: {e}")
    
    def _on_chassis_message(self, channel: str, msg):
        """Handle chassis message."""
        data = {
            "speed_mps": getattr(msg, 'speed_mps', 0.0),
            "throttle_percentage": getattr(msg, 'throttle_percentage', 0.0),
            "brake_percentage": getattr(msg, 'brake_percentage', 0.0),
            "steering_percentage": getattr(msg, 'steering_percentage', 0.0),
            "gear_location": getattr(msg, 'gear_location', 0),
            "driving_mode": getattr(msg, 'driving_mode', 0),
            "header": {
                "timestamp_sec": getattr(msg.header, 'timestamp_sec', 0.0),
                "sequence_num": getattr(msg.header, 'sequence_num', 0),
            }
        }
        bridge_msg = BridgeMessage(channel, time.time(), data, msg)
        self._dispatch(channel, bridge_msg)
    
    def _on_generic_message(self, channel: str, msg):
        """Handle generic message - convert to dict via protobuf fields."""
        data = {}
        # Iterate over protobuf fields
        for field in msg.DESCRIPTOR.fields:
            value = getattr(msg, field.name)
            if hasattr(value, 'DESCRIPTOR'):
                # Nested message - skip for simplicity, or recurse
                data[field.name] = str(value)
            else:
                data[field.name] = value
                
        bridge_msg = BridgeMessage(channel, time.time(), data, msg)
        self._dispatch(channel, bridge_msg)
    
    def publish(self, channel: str, data: dict) -> bool:
        """Publish to CyberRT channel."""
        if not self._initialized or not self._node:
            return False
            
        try:
            if channel not in self._writers:
                if "chassis" in channel.lower():
                    from modules.canbus.proto import chassis_pb2
                    self._writers[channel] = self._node.create_writer(
                        channel, chassis_pb2.Chassis
                    )
                else:
                    logger.warning(f"Cannot publish to {channel}: unknown type")
                    return False
            
            writer = self._writers[channel]
            # Build protobuf message from dict
            # This is simplified - real impl needs full message construction
            msg = writer._msg_type()
            for key, value in data.items():
                if hasattr(msg, key):
                    setattr(msg, key, value)
            writer.write(msg)
            return True
            
        except Exception as e:
            logger.error(f"Publish error: {e}")
            return False
    
    def shutdown(self):
        """Shutdown CyberRT connection."""
        self._running = False
        if CYBER_AVAILABLE and self._initialized:
            try:
                # cyber.shutdown()  # Note: cyber_py3 may not have this
                pass
            except Exception as e:
                logger.warning(f"Cyber shutdown error: {e}")
        self._node = None
        self._readers.clear()
        self._writers.clear()


class CyberRTStub(BaseBridge):
    """CyberRT stub - simulates CyberRT for testing without Apollo installed.
    
    Provides publish/subscribe semantics using in-memory queues.
    Useful for:
    - Development without Apollo environment
    - Unit testing
    - CI/CD pipelines
    """
    
    def __init__(self):
        super().__init__()
        self._queue: queue.Queue = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        
    def is_available(self) -> bool:
        return True  # Always available
    
    def initialize(self) -> bool:
        """Initialize stub - always succeeds."""
        self._running = True
        self._thread = threading.Thread(target=self._dispatch_loop, daemon=True)
        self._thread.start()
        logger.info("CyberRT stub initialized (simulation mode)")
        return True
    
    def subscribe(self, channel: str, 
                  callback: Callable[[BridgeMessage], None]) -> bool:
        """Subscribe to a simulated channel."""
        with self._lock:
            if channel not in self._callbacks:
                self._callbacks[channel] = []
            self._callbacks[channel].append(callback)
        return True
    
    def publish(self, channel: str, data: dict) -> bool:
        """Publish to a simulated channel."""
        msg = BridgeMessage(channel, time.time(), data)
        self._queue.put(msg)
        return True
    
    def _dispatch_loop(self):
        """Background thread to dispatch queued messages."""
        while self._running:
            try:
                msg = self._queue.get(timeout=0.1)
                self._dispatch(msg.channel, msg)
            except queue.Empty:
                continue
    
    def shutdown(self):
        """Shutdown stub."""
        self._running = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        logger.info("CyberRT stub shutdown")


def create_cyber_bridge(cyber_path: Optional[str] = None, 
                        prefer_stub: bool = False) -> BaseBridge:
    """Factory function to create the best available CyberRT bridge.
    
    Args:
        cyber_path: Path to CyberRT installation
        prefer_stub: If True, always use stub even if real CyberRT available
        
    Returns:
        BaseBridge instance (CyberRTBridge or CyberRTStub)
    """
    if not prefer_stub and CYBER_AVAILABLE:
        bridge = CyberRTBridge(cyber_path)
        if bridge.initialize():
            return bridge
            
    logger.info("Falling back to CyberRT stub")
    stub = CyberRTStub()
    stub.initialize()
    return stub
