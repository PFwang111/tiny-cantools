"""Test orchestrator - coordinates CAN simulation, middleware bridge, and validation.

Provides end-to-end test automation for CAN-to-Cyber/ROS signal mapping verification.
"""

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from src.core.can_core import CANCore
from src.core.dbc_manager import DBCManager
from src.core.message import CANMessage, Direction
from src.bridges.base_bridge import BaseBridge

try:
    from src.bridges.cyberrt_bridge import create_cyber_bridge
except Exception as e:
    logger.warning(f"CyberRT bridge import failed: {e}")
    create_cyber_bridge = None

try:
    from src.bridges.ros_bridge import create_ros_bridge
except Exception as e:
    logger.warning(f"ROS bridge import failed: {e}")
    create_ros_bridge = None
from src.validator.validation_engine import (
    ValidationEngine, ValidationRule, ValidationResult, ValidationRecord
)

logger = logging.getLogger(__name__)


@dataclass
class TestScenario:
    """Defines a test scenario with CAN messages and expected behavior."""
    name: str
    description: str = ""
    
    # CAN simulation configuration
    can_messages: List[Dict[str, Any]] = field(default_factory=list)
    # Each message: {"id": 0x18FEF100, "signals": {"VehicleSpeed": 3600}, 
    #                 "data": "0102...", "interval": 0.1, "repeat": 1}
    
    # Bridge configuration
    bridge_type: str = "cyberrt"  # cyberrt, ros1, ros2
    listen_channel: str = ""  # e.g., "/drivers/chassis"
    listen_field: str = ""  # e.g., "speed_mps"
    
    # Timing
    pre_delay_sec: float = 1.0
    post_delay_sec: float = 3.0
    send_interval_sec: float = 0.1
    
    # DBC file to use
    dbc_file: Optional[str] = None


class TestOrchestrator:
    """Orchestrates end-to-end CAN-to-middleware validation tests.
    
    Usage:
        orch = TestOrchestrator()
        orch.setup_can(interface="socketcan", channel="vcan0")
        orch.setup_bridge("cyberrt")
        orch.add_validation_rule(rule)
        report = orch.run_scenario(scenario)
    """
    
    def __init__(self):
        self._can_core: Optional[CANCore] = None
        self._dbc_manager = DBCManager()
        self._bridge: Optional[BaseBridge] = None
        self._validator = ValidationEngine()
        self._scenario: Optional[TestScenario] = None
        self._running = False
        
        # Callbacks
        self._on_progress: Optional[Callable[[str, str], None]] = None
        self._on_can_msg: Optional[Callable[[CANMessage], None]] = None
        self._on_bridge_msg: Optional[Callable[[str, Dict], None]] = None
        
        # Threading
        self._thread: Optional[threading.Thread] = None
        
    def setup_can(self, interface: str = "socketcan", channel: str = "vcan0",
                  bitrate: int = 500000, dbc_file: Optional[str] = None,
                  use_virtual: bool = True) -> bool:
        """Configure CAN interface for testing.
        
        Args:
            interface: CAN interface type (socketcan, pcan, vector, etc.)
            channel: CAN channel name (e.g., 'vcan0', 'can0', 'PCAN_USBBUS1')
            bitrate: CAN bus bitrate (default 500000)
            dbc_file: Optional DBC file to load
            use_virtual: If True and interface unavailable, create virtual CAN
        
        Returns:
            True if CAN setup successful
        """
        self._can_core = CANCore()
        
        # Try to connect
        if not self._can_core.connect(interface, channel, bitrate):
            if use_virtual and interface == "socketcan":
                logger.warning(f"Failed to connect to {channel}, trying to create vcan")
                # Try to create virtual CAN (Linux only)
                import subprocess
                try:
                    subprocess.run(["ip", "link", "add", "dev", channel, "type", "vcan"],
                                   check=False, capture_output=True)
                    subprocess.run(["ip", "link", "set", "up", channel],
                                   check=False, capture_output=True)
                    # Retry connection
                    if not self._can_core.connect(interface, channel, bitrate):
                        logger.error(f"Failed to connect to {channel} even after creation")
                        return False
                except Exception as e:
                    logger.error(f"Cannot create virtual CAN: {e}")
                    return False
            else:
                return False
        
        # Load DBC if provided
        if dbc_file:
            self._dbc_manager.load_database(dbc_file)
            logger.info(f"Loaded DBC: {dbc_file}")
        
        # Connect CAN received to validator
        self._can_core.on('message_received', self._on_can_received)
        
        return True
    
    def setup_bridge(self, bridge_type: str = "cyberrt", 
                     channel: Optional[str] = None,
                     cyber_path: Optional[str] = None,
                     prefer_stub: bool = False) -> bool:
        """Configure middleware bridge (CyberRT or ROS).
        
        Args:
            bridge_type: 'cyberrt', 'ros1', 'ros2'
            channel: Channel/topic to subscribe to (optional, can be set per rule)
            cyber_path: Path to CyberRT installation (for cyberrt)
            prefer_stub: If True, use stub even if real middleware available
        
        Returns:
            True if bridge initialized successfully
        """
        if bridge_type == "cyberrt":
            if create_cyber_bridge is None:
                logger.error("CyberRT bridge not available (import failed). Install Apollo or use stub mode.")
                return False
            self._bridge = create_cyber_bridge(cyber_path, prefer_stub)
        elif bridge_type in ("ros1", "ros2", "ros"):
            if create_ros_bridge is None:
                logger.error("ROS bridge not available (import failed). Install ROS or use stub mode.")
                return False
            self._bridge = create_ros_bridge(bridge_type, "canalyzer_test_node")
        else:
            logger.error(f"Unknown bridge type: {bridge_type}")
            return False
        
        if not self._bridge:
            logger.error("Failed to create bridge")
            return False
        
        logger.info(f"Bridge initialized: {type(self._bridge).__name__}")
        return True
    
    def add_validation_rule(self, rule: ValidationRule) -> int:
        """Add a validation rule and set up bridge subscription.
        
        Args:
            rule: ValidationRule instance
        
        Returns:
            Rule index in the engine
        """
        # Subscribe to bridge channel if specified
        if self._bridge and rule.bridge_channel:
            def _on_bridge_msg(msg):
                # Extract field from bridge message
                value = self._extract_field(msg.data, rule.bridge_field)
                if value is not None:
                    self._validator.on_bridge_message(
                        rule.bridge_channel, rule.bridge_field, value, msg.timestamp
                    )
                    if self._on_bridge_msg:
                        self._on_bridge_msg(rule.bridge_channel, msg.data)
            
            self._bridge.subscribe(rule.bridge_channel, _on_bridge_msg)
        
        # Set up CAN-to-validator connection (if can_signal specified)
        if rule.can_signal:
            # This will be handled when CAN messages are sent
            pass
        
        return self._validator.add_rule(rule)
    
    def _extract_field(self, data: dict, field_path: str) -> Optional[Any]:
        """Extract a field from nested dict using dot notation."""
        parts = field_path.split(".")
        value = data
        for part in parts:
            if isinstance(value, dict) and part in value:
                value = value[part]
            else:
                return None
        return value
    
    def _on_can_received(self, msg: CANMessage):
        """Handle CAN message received (for monitoring)."""
        if self._on_can_msg:
            self._on_can_msg(msg)
    
    def run_scenario(self, scenario: TestScenario) -> Dict[str, Any]:
        """Execute a test scenario.
        
        Steps:
        1. Pre-delay: wait for system stabilization
        2. Send CAN messages (with DBC encoding if available)
        3. Wait for bridge responses
        4. Collect validation results
        
        Args:
            scenario: TestScenario instance
        
        Returns:
            Validation report dict
        """
        self._scenario = scenario
        self._running = True
        
        # Clear previous records
        self._validator.clear_records()
        
        self._notify("setup", f"Scenario: {scenario.name}")
        self._notify("setup", f"Description: {scenario.description}")
        self._notify("setup", f"CAN messages: {len(scenario.can_messages)}")
        
        # 1. Pre-delay
        if scenario.pre_delay_sec > 0:
            self._notify("pre_delay", f"Waiting {scenario.pre_delay_sec}s for system stabilization...")
            time.sleep(scenario.pre_delay_sec)
        
        # 2. Send CAN messages
        self._notify("send", "Starting CAN message transmission...")
        self._send_messages(scenario)
        
        # 3. Wait for responses
        if scenario.post_delay_sec > 0:
            self._notify("wait", f"Waiting {scenario.post_delay_sec}s for bridge responses...")
            time.sleep(scenario.post_delay_sec)
        
        # 4. Generate report
        self._notify("report", "Generating validation report...")
        report = self._validator.get_report()
        
        summary = report['summary']
        self._notify("complete", 
                      f"Test complete: {summary['passed']}/{summary['total']} passed "
                      f"({summary['pass_rate']:.1f}%)")
        
        self._running = False
        return report
    
    def _send_messages(self, scenario: TestScenario):
        """Send CAN messages according to scenario definition."""
        if not self._can_core:
            logger.error("CAN not configured")
            return
        
        for msg_def in scenario.can_messages:
            if not self._running:
                self._notify("cancel", "Scenario cancelled")
                return
            
            # Build CAN message
            can_msg = self._build_can_message(msg_def)
            if not can_msg:
                continue
            
            # Send
            repeat = msg_def.get("repeat", 1)
            interval = msg_def.get("interval", scenario.send_interval_sec)
            
            for i in range(repeat):
                if not self._running:
                    break
                
                # Update signals with current values for validator
                if can_msg.signals:
                    for sig_name, sig_val in can_msg.signals.items():
                        self._validator.on_can_signal(
                            sig_name, sig_val.physical_value, time.time()
                        )
                
                # Send via CAN
                if not self._can_core.send_message(can_msg):
                    self._notify("error", f"Failed to send message: {can_msg.id_hex}")
                else:
                    self._notify("send", 
                                  f"Sent {can_msg.id_hex} (repeat {i+1}/{repeat})")
                
                if i < repeat - 1 and interval > 0:
                    time.sleep(interval)
            
            # Interval between different messages
            time.sleep(scenario.send_interval_sec)
    
    def _build_can_message(self, msg_def: Dict[str, Any]) -> Optional[CANMessage]:
        """Build a CANMessage from scenario definition."""
        msg_id = msg_def.get("id")
        if msg_id is None:
            logger.error("Message definition missing 'id'")
            return None
        
        is_extended = msg_id > 0x7FF
        
        # Encode data
        data = b''
        signals = {}
        
        if "signals" in msg_def and self._dbc_manager:
            # Encode using DBC
            msg_name = msg_def.get("message_name")
            if not msg_name:
                # Try to find by ID
                db_msg = self._dbc_manager.get_message_by_id(msg_id)
                if db_msg:
                    msg_name = db_msg.name
            
            if msg_name:
                signal_values = msg_def["signals"]
                encoded = self._dbc_manager.encode_message(msg_name, signal_values)
                if encoded:
                    data = encoded
                else:
                    logger.warning(f"Failed to encode {msg_name} with {signal_values}")
                
                # Build signal values for validator
                for sig_name, sig_val in signal_values.items():
                    signals[sig_name] = None  # Will be filled after DBC decode if needed
            else:
                logger.warning(f"No DBC message found for ID 0x{msg_id:08X}")
        
        # Fallback to raw data
        if not data and "data" in msg_def:
            raw_data = msg_def["data"]
            if isinstance(raw_data, str):
                data = bytes.fromhex(raw_data.replace(" ", ""))
            elif isinstance(raw_data, (list, bytes)):
                data = bytes(raw_data)
            else:
                data = bytes(raw_data)
        
        if not data:
            data = b'\x00' * 8  # Default empty data
        
        # Build CANMessage
        can_msg = CANMessage(
            timestamp=time.time(),
            channel=0,
            arbitration_id=msg_id,
            is_extended_id=is_extended,
            is_fd=msg_def.get("is_fd", False),
            dlc=len(data),
            data=data,
            direction=Direction.TX
        )
        
        # Decode signals for validator reference
        if self._dbc_manager:
            decoded = self._dbc_manager.decode_message(msg_id, data)
            if decoded:
                can_msg.signals = decoded
        
        return can_msg
    
    def run_scenario_async(self, scenario: TestScenario,
                           callback: Optional[Callable[[Dict], None]] = None) -> threading.Thread:
        """Run scenario in background thread.
        
        Args:
            scenario: TestScenario to execute
            callback: Called with report when complete
        
        Returns:
            Thread handle
        """
        def _run():
            report = self.run_scenario(scenario)
            if callback:
                callback(report)
        
        self._thread = threading.Thread(target=_run, daemon=True)
        self._thread.start()
        return self._thread
    
    def stop(self):
        """Stop current scenario execution."""
        self._running = False
    
    def wait(self, timeout: Optional[float] = None) -> bool:
        """Wait for async scenario to complete.
        
        Args:
            timeout: Maximum wait time in seconds
        
        Returns:
            True if thread completed, False if timeout
        """
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)
            return not self._thread.is_alive()
        return True
    
    def set_progress_callback(self, callback: Callable[[str, str], None]):
        """Set progress callback.
        
        Args:
            callback: Function receiving (stage, message) updates
        """
        self._on_progress = callback
    
    def set_can_message_callback(self, callback: Callable[[CANMessage], None]):
        """Set callback for CAN messages (monitoring)."""
        self._on_can_msg = callback
    
    def set_bridge_message_callback(self, callback: Callable[[str, Dict], None]):
        """Set callback for bridge messages (monitoring)."""
        self._on_bridge_msg = callback
    
    def _notify(self, stage: str, message: str):
        """Send progress notification."""
        logger.info(f"[{stage}] {message}")
        if self._on_progress:
            try:
                self._on_progress(stage, message)
            except Exception as e:
                logger.warning(f"Progress callback error: {e}")
    
    def get_validator(self) -> ValidationEngine:
        """Get the validation engine for advanced use."""
        return self._validator
    
    def export_report(self, filepath: str, format: str = "csv") -> bool:
        """Export validation report to file.
        
        Args:
            filepath: Output file path
            format: 'csv' or 'json'
        
        Returns:
            True if export successful
        """
        if format == "csv":
            return self._validator.export_csv(filepath)
        elif format == "json":
            import json
            try:
                report = self._validator.get_report()
                with open(filepath, 'w', encoding='utf-8') as f:
                    json.dump(report, f, indent=2, ensure_ascii=False, default=str)
                return True
            except Exception as e:
                logger.error(f"JSON export failed: {e}")
                return False
        else:
            logger.error(f"Unknown export format: {format}")
            return False
    
    def cleanup(self):
        """Clean up all resources."""
        self._running = False
        
        if self._can_core:
            try:
                self._can_core.disconnect()
            except Exception as e:
                logger.warning(f"CAN disconnect error: {e}")
            self._can_core = None
        
        if self._bridge:
            try:
                self._bridge.shutdown()
            except Exception as e:
                logger.warning(f"Bridge shutdown error: {e}")
            self._bridge = None
        
        self._validator.clear_records()
        logger.info("Test orchestrator cleaned up")
