"""Bridge layer for connecting CANalyzer to CyberRT and ROS middleware."""

import logging
from .base_bridge import BridgeMessage, BaseBridge

logger = logging.getLogger(__name__)

# Graceful imports: if a bridge module fails to load (e.g., missing ROS/Cyber deps),
# don't crash the entire package. Use getattr fallback.

__all__ = ['BridgeMessage', 'BaseBridge']

# CyberRT bridge
try:
    from .cyberrt_bridge import CyberRTBridge, CyberRTStub, CyberMessage, create_cyber_bridge
    __all__.extend(['CyberRTBridge', 'CyberRTStub', 'CyberMessage', 'create_cyber_bridge'])
except Exception as e:
    logger.warning(f"CyberRT bridge not available: {e}")

# ROS bridge
try:
    from .ros_bridge import ROS1Bridge, ROS2Bridge, ROSStub, create_ros_bridge
    __all__.extend(['ROS1Bridge', 'ROS2Bridge', 'ROSStub', 'create_ros_bridge'])
except Exception as e:
    logger.warning(f"ROS bridge not available: {e}")
