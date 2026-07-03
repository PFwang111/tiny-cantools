"""Base bridge interface for middleware integration."""

import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Dict, List, Callable, Optional, Any


@dataclass
class BridgeMessage:
    """Generic bridge message wrapper."""
    channel: str              # Topic / channel name
    timestamp: float          # Unix timestamp (seconds)
    data: dict                # Parsed message as dict
    raw: Any = None           # Original message object (optional)


class BaseBridge(ABC):
    """Abstract base class for middleware bridges."""
    
    def __init__(self):
        self._callbacks: Dict[str, List[Callable[[BridgeMessage], None]]] = {}
        self._lock = threading.Lock()
        self._running = False
        
    @abstractmethod
    def initialize(self) -> bool:
        """Initialize the bridge connection."""
        pass
    
    @abstractmethod
    def subscribe(self, channel: str, callback: Callable[[BridgeMessage], None]) -> bool:
        """Subscribe to a channel/topic."""
        pass
    
    @abstractmethod
    def publish(self, channel: str, data: dict) -> bool:
        """Publish a message to a channel/topic."""
        pass
    
    @abstractmethod
    def shutdown(self):
        """Clean up resources."""
        pass
    
    def _dispatch(self, channel: str, msg: BridgeMessage):
        """Dispatch message to registered callbacks."""
        with self._lock:
            callbacks = list(self._callbacks.get(channel, []))
        for cb in callbacks:
            try:
                cb(msg)
            except Exception as e:
                import logging
                logging.getLogger(__name__).warning(f"Bridge callback error: {e}")
    
    def is_available(self) -> bool:
        """Check if the bridge middleware is available."""
        return True
