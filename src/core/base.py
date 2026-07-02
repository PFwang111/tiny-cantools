"""Base module for CANalyzer core - pure Python event system without Qt dependency.

This module provides a lightweight event/callback system that replaces
Qt's QObject + Signal mechanism for CLI and daemon modes.
"""

import logging
import threading
import time
from collections import defaultdict
from typing import Callable, Dict, List, Any, Optional

logger = logging.getLogger(__name__)


class EventEmitter:
    """Pure Python event emitter - no Qt dependency.
    
    Provides a callback-based event system similar to Qt Signals,
    but usable in CLI and daemon modes without PySide6.
    """

    def __init__(self):
        self._callbacks: Dict[str, List[Callable]] = defaultdict(list)
        self._lock = threading.Lock()

    def on(self, event: str, callback: Callable) -> Callable:
        """Register a callback for an event.
        
        Returns the callback so it can be used as a decorator.
        """
        with self._lock:
            if callback not in self._callbacks[event]:
                self._callbacks[event].append(callback)
        return callback

    def off(self, event: str, callback: Callable) -> bool:
        """Unregister a callback for an event."""
        with self._lock:
            if event in self._callbacks and callback in self._callbacks[event]:
                self._callbacks[event].remove(callback)
                return True
        return False

    def emit(self, event: str, *args, **kwargs):
        """Emit an event, calling all registered callbacks.
        
        Callbacks are called synchronously in registration order.
        Exceptions are caught and logged to prevent one callback
        from breaking others.
        """
        with self._lock:
            callbacks = list(self._callbacks.get(event, []))
        
        for callback in callbacks:
            try:
                callback(*args, **kwargs)
            except Exception as e:
                logger.warning(f"Event callback error for '{event}': {e}")

    def once(self, event: str, callback: Callable):
        """Register a callback that will only fire once."""
        def wrapper(*args, **kwargs):
            self.off(event, wrapper)
            callback(*args, **kwargs)
        self.on(event, wrapper)

    def clear(self, event: Optional[str] = None):
        """Clear all callbacks for an event, or all events if None."""
        with self._lock:
            if event is None:
                self._callbacks.clear()
            elif event in self._callbacks:
                del self._callbacks[event]

    def has_listeners(self, event: str) -> bool:
        """Check if an event has any listeners."""
        with self._lock:
            return len(self._callbacks.get(event, [])) > 0


class ThreadSafeBus:
    """Thread-safe message bus for cross-thread communication.
    
    Used in daemon/CLI modes where we don't have Qt's thread safety.
    """

    def __init__(self, maxsize: int = 10000):
        self._queue: List[Any] = []
        self._lock = threading.Lock()
        self._not_empty = threading.Condition(self._lock)
        self._maxsize = maxsize
        self._closed = False

    def put(self, item: Any, timeout: Optional[float] = None) -> bool:
        """Put an item into the bus."""
        with self._lock:
            if self._closed:
                return False
            while len(self._queue) >= self._maxsize and not self._closed:
                if timeout is not None and timeout <= 0:
                    return False
                self._lock.release()
                time.sleep(0.001)
                self._lock.acquire()
            if self._closed:
                return False
            self._queue.append(item)
            self._not_empty.notify()
            return True

    def get(self, timeout: Optional[float] = None) -> Optional[Any]:
        """Get an item from the bus, blocking if empty."""
        with self._not_empty:
            if self._closed and not self._queue:
                return None
            while not self._queue and not self._closed:
                if timeout is not None:
                    waited = self._not_empty.wait(timeout)
                    if not waited:
                        return None
                else:
                    self._not_empty.wait(0.1)
            if self._queue:
                return self._queue.pop(0)
            return None

    def get_nowait(self) -> Optional[Any]:
        """Get an item without blocking."""
        with self._lock:
            if self._queue:
                return self._queue.pop(0)
            return None

    def qsize(self) -> int:
        """Return the approximate size of the queue."""
        with self._lock:
            return len(self._queue)

    def empty(self) -> bool:
        """Return True if the queue is empty."""
        with self._lock:
            return len(self._queue) == 0

    def close(self):
        """Close the bus, unblocking any waiting threads."""
        with self._lock:
            self._closed = True
            self._not_empty.notify_all()

    def __del__(self):
        self.close()


def with_lock(lock: threading.Lock):
    """Decorator for thread-safe methods."""
    def decorator(func: Callable) -> Callable:
        def wrapper(*args, **kwargs):
            with lock:
                return func(*args, **kwargs)
        return wrapper
    return decorator
