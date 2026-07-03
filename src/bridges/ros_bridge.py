"""ROS bridge for ROS1 and ROS2 integration."""

import logging
import threading
import time
from typing import Callable, Dict, List, Optional

from .base_bridge import BaseBridge, BridgeMessage

logger = logging.getLogger(__name__)

# ROS1 availability
ROS1_AVAILABLE = False
try:
    import rospy
    from std_msgs.msg import Float64, String
    from nav_msgs.msg import Odometry
    ROS1_AVAILABLE = True
    logger.info("ROS1 available")
except ImportError:
    logger.info("ROS1 not available")

# ROS2 availability
ROS2_AVAILABLE = False
try:
    import rclpy
    from rclpy.node import Node
    from std_msgs.msg import Float64 as Float64Msg2
    ROS2_AVAILABLE = True
    logger.info("ROS2 available")
except ImportError:
    logger.info("ROS2 not available")


class ROS1Bridge(BaseBridge):
    """ROS1 bridge implementation."""
    
    def __init__(self, node_name: str = "canalyzer_ros_bridge"):
        super().__init__()
        self._node_name = node_name
        self._subscribers: Dict[str, any] = {}
        self._publishers: Dict[str, any] = {}
        self._initialized = False
        
    def is_available(self) -> bool:
        return ROS1_AVAILABLE
    
    def initialize(self) -> bool:
        """Initialize ROS1 node."""
        if not ROS1_AVAILABLE:
            return False
            
        try:
            rospy.init_node(self._node_name, anonymous=True)
            self._initialized = True
            self._running = True
            logger.info("ROS1 bridge initialized")
            return True
        except Exception as e:
            logger.error(f"ROS1 init failed: {e}")
            return False
    
    def subscribe(self, topic: str, 
                  callback: Callable[[BridgeMessage], None]) -> bool:
        """Subscribe to a ROS1 topic."""
        if not self._initialized:
            return False
            
        with self._lock:
            if topic not in self._callbacks:
                self._callbacks[topic] = []
                self._start_subscriber(topic)
            self._callbacks[topic].append(callback)
        return True
    
    def _start_subscriber(self, topic: str):
        """Start ROS1 subscriber for topic."""
        def _callback(msg):
            data = {}
            # Extract common message types
            if hasattr(msg, 'data'):
                data['value'] = msg.data
            if hasattr(msg, 'pose') and hasattr(msg.pose, 'pose'):
                p = msg.pose.pose
                data['position'] = {'x': p.position.x, 'y': p.position.y, 'z': p.position.z}
            if hasattr(msg, 'twist') and hasattr(msg.twist, 'twist'):
                t = msg.twist.twist
                data['velocity'] = {'x': t.linear.x, 'y': t.linear.y, 'z': t.linear.z}
                
            bridge_msg = BridgeMessage(topic, time.time(), data, msg)
            self._dispatch(topic, bridge_msg)
        
        # Use generic message type - subscriber will auto-detect
        sub = rospy.Subscriber(topic, rospy.AnyMsg, _callback)
        self._subscribers[topic] = sub
    
    def publish(self, topic: str, data: dict) -> bool:
        """Publish to ROS1 topic."""
        if not self._initialized:
            return False
            
        try:
            if topic not in self._publishers:
                # Determine message type from data
                if isinstance(data.get('value'), (int, float)):
                    self._publishers[topic] = rospy.Publisher(topic, Float64, queue_size=10)
                else:
                    self._publishers[topic] = rospy.Publisher(topic, String, queue_size=10)
            
            pub = self._publishers[topic]
            if isinstance(data.get('value'), (int, float)):
                msg = Float64()
                msg.data = float(data['value'])
            else:
                msg = String()
                msg.data = str(data)
                
            pub.publish(msg)
            return True
            
        except Exception as e:
            logger.error(f"ROS1 publish error: {e}")
            return False
    
    def shutdown(self):
        """Shutdown ROS1."""
        self._running = False
        if ROS1_AVAILABLE and self._initialized:
            try:
                rospy.signal_shutdown("CANalyzer done")
            except Exception:
                pass


class ROS2Bridge(BaseBridge):
    """ROS2 bridge implementation."""
    
    def __init__(self, node_name: str = "canalyzer_ros2_bridge"):
        super().__init__()
        self._node_name = node_name
        self._node: Optional[Node] = None
        self._subscriptions: Dict[str, any] = {}
        self._publishers: Dict[str, any] = {}
        
    def is_available(self) -> bool:
        return ROS2_AVAILABLE
    
    def initialize(self) -> bool:
        """Initialize ROS2 node."""
        if not ROS2_AVAILABLE:
            return False
            
        try:
            rclpy.init(args=None)
            self._node = rclpy.create_node(self._node_name)
            self._initialized = True
            self._running = True
            
            # Start spinner in background thread
            self._spin_thread = threading.Thread(target=self._spin, daemon=True)
            self._spin_thread.start()
            
            logger.info("ROS2 bridge initialized")
            return True
        except Exception as e:
            logger.error(f"ROS2 init failed: {e}")
            return False
    
    def _spin(self):
        """ROS2 spin loop."""
        while self._running and rclpy.ok():
            rclpy.spin_once(self._node, timeout_sec=0.1)
    
    def subscribe(self, topic: str, 
                  callback: Callable[[BridgeMessage], None]) -> bool:
        """Subscribe to ROS2 topic."""
        if not self._node:
            return False
            
        with self._lock:
            if topic not in self._callbacks:
                self._callbacks[topic] = []
            self._callbacks[topic].append(callback)
            
            if topic not in self._subscriptions:
                def _callback(msg):
                    data = self._extract_data(msg)
                    bridge_msg = BridgeMessage(topic, time.time(), data, msg)
                    self._dispatch(topic, bridge_msg)
                
                sub = self._node.create_subscription(
                    Float64Msg2, topic, _callback, 10
                )
                self._subscriptions[topic] = sub
        return True
    
    def _extract_data(self, msg) -> dict:
        """Extract data from ROS2 message."""
        data = {}
        if hasattr(msg, 'data'):
            data['value'] = msg.data
        return data
    
    def publish(self, topic: str, data: dict) -> bool:
        """Publish to ROS2 topic."""
        if not self._node:
            return False
            
        try:
            if topic not in self._publishers:
                self._publishers[topic] = self._node.create_publisher(
                    Float64Msg2, topic, 10
                )
            
            msg = Float64Msg2()
            msg.data = float(data.get('value', 0.0))
            self._publishers[topic].publish(msg)
            return True
            
        except Exception as e:
            logger.error(f"ROS2 publish error: {e}")
            return False
    
    def shutdown(self):
        """Shutdown ROS2."""
        self._running = False
        if self._spin_thread and self._spin_thread.is_alive():
            self._spin_thread.join(timeout=1.0)
        if self._node:
            self._node.destroy_node()
        if ROS2_AVAILABLE:
            try:
                rclpy.shutdown()
            except Exception:
                pass


class ROSStub(BaseBridge):
    """ROS stub for testing without ROS installed."""
    
    def __init__(self):
        super().__init__()
        
    def is_available(self) -> bool:
        return True
    
    def initialize(self) -> bool:
        self._running = True
        logger.info("ROS stub initialized (simulation mode)")
        return True
    
    def subscribe(self, topic: str, 
                  callback: Callable[[BridgeMessage], None]) -> bool:
        with self._lock:
            if topic not in self._callbacks:
                self._callbacks[topic] = []
            self._callbacks[topic].append(callback)
        return True
    
    def publish(self, topic: str, data: dict) -> bool:
        msg = BridgeMessage(topic, time.time(), data)
        self._dispatch(topic, msg)
        return True
    
    def shutdown(self):
        self._running = False


def create_ros_bridge(ros_version: str = "auto", 
                      node_name: str = "canalyzer_ros") -> BaseBridge:
    """Factory function to create the best available ROS bridge.
    
    Args:
        ros_version: 'ros1', 'ros2', or 'auto' (try both)
        node_name: ROS node name
        
    Returns:
        BaseBridge instance
    """
    if ros_version in ("auto", "ros1") and ROS1_AVAILABLE:
        bridge = ROS1Bridge(node_name)
        if bridge.initialize():
            return bridge
            
    if ros_version in ("auto", "ros2") and ROS2_AVAILABLE:
        bridge = ROS2Bridge(node_name)
        if bridge.initialize():
            return bridge
    
    logger.info("Falling back to ROS stub")
    stub = ROSStub()
    stub.initialize()
    return stub
