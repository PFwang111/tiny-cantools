"""Optimized Playback Engine with batch buffering for smooth GUI playback.

Instead of emitting every frame to the GUI thread (which causes stuttering
and high CPU), messages are buffered and the GUI pulls batches at a
controlled rate (e.g., 50ms).
"""

import logging
import threading
import time
from typing import Optional, List, Callable, Tuple
from queue import Queue, Empty

from .base import EventEmitter
from .message import CANMessage

logger = logging.getLogger(__name__)


class PlaybackEngine(threading.Thread):
    """Playback engine with batch buffering for smooth GUI performance.
    
    Messages are pushed to a queue; the GUI pulls at its own rate.
    This decouples playback timing from GUI update frequency.
    """

    def __init__(self, messages: List[CANMessage], speed: float = 1.0, loop: bool = False,
                 batch_interval_ms: float = 50.0, loop_count: int = 0,
                 loop_interval: float = 0.0):
        super().__init__(daemon=True)
        self.messages = messages
        self.speed = speed
        self.loop = loop
        self.loop_count = loop_count       # 0 = infinite (when loop=True)
        self.loop_interval = loop_interval  # seconds to wait between loops
        self.current_index = 0
        self.running = False
        self.paused = False
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        # EventEmitter for callbacks (progress, start, stop)
        self._emitter = EventEmitter()
        # Message queue for GUI to pull batches
        self._queue: Queue[CANMessage] = Queue(maxsize=10000)
        self._batch_interval_ms = batch_interval_ms

    def on(self, event: str, callback: Callable):
        """Register event callback."""
        self._emitter.on(event, callback)

    def _emit(self, event: str, *args):
        """Emit event to callbacks."""
        self._emitter.emit(event, *args)

    def get_batch(self, max_size: int = 100) -> List[CANMessage]:
        """Get a batch of messages from the queue (called by GUI thread).
        
        Returns up to max_size messages without blocking.
        """
        batch = []
        try:
            while len(batch) < max_size:
                msg = self._queue.get_nowait()
                batch.append(msg)
        except Empty:
            pass
        return batch

    def qsize(self) -> int:
        """Return approximate number of messages in queue."""
        return self._queue.qsize()

    def run(self):
        self.running = True
        self._emit('playback_started')
        total = len(self.messages)
        last_progress = 0.0
        progress_emit_interval = 0.02  # Emit progress every 2%
        loops_done = 0

        while self.running and not self._stop_event.is_set():
            if not self.messages:
                break

            start_time = time.perf_counter()
            first_msg_time = self.messages[0].timestamp
            batch_start = start_time
            batch_msgs: List[CANMessage] = []

            while self.running and not self._stop_event.is_set() and self.current_index < total:
                with self._lock:
                    if self.paused:
                        # Drain any pending batch
                        if batch_msgs:
                            self._push_batch(batch_msgs)
                            batch_msgs = []
                        time.sleep(0.01)
                        continue
                    idx = self.current_index

                msg = self.messages[idx]
                target_time = (msg.timestamp - first_msg_time) / self.speed
                elapsed = time.perf_counter() - start_time

                if target_time > elapsed:
                    # Time to wait; push pending batch first
                    if batch_msgs:
                        self._push_batch(batch_msgs)
                        batch_msgs = []
                    # Sleep until next message, but cap to avoid blocking too long
                    sleep_time = min(target_time - elapsed, 0.05)
                    if sleep_time > 0.001:
                        time.sleep(sleep_time)
                    continue

                # Message is due — add to batch
                batch_msgs.append(msg)

                # Batch size limit: push when we have enough or queue is getting full
                if len(batch_msgs) >= 50 or self._queue.qsize() > 5000:
                    self._push_batch(batch_msgs)
                    batch_msgs = []

                with self._lock:
                    self.current_index += 1
                    progress = self.current_index / total

                # Throttle progress events
                if progress - last_progress >= progress_emit_interval:
                    self._emit('playback_progress', progress)
                    last_progress = progress

            # Push any remaining messages
            if batch_msgs:
                self._push_batch(batch_msgs)

            if not self.loop:
                break

            loops_done += 1
            if self.loop_count and loops_done >= self.loop_count:
                logger.info(f"Loop count reached ({loops_done}), stopping")
                break

            # Wait between loops (interruptible)
            if self.loop_interval > 0:
                self._stop_event.wait(self.loop_interval)

            with self._lock:
                self.current_index = 0

        self.running = False
        self._emit('playback_finished')
        self._emit('playback_stopped')

    def _push_batch(self, messages: List[CANMessage]):
        """Push a batch of messages to the queue."""
        for msg in messages:
            try:
                self._queue.put(msg, timeout=0.01)
            except Exception:
                # Queue full, drop message (rare with 10k buffer)
                pass

    def pause(self):
        with self._lock:
            self.paused = not self.paused

    def set_paused(self, paused: bool):
        """Explicitly set pause state (PLY-002)."""
        with self._lock:
            self.paused = paused

    def is_paused(self) -> bool:
        with self._lock:
            return self.paused

    def step(self, count: int = 1) -> int:
        """Push up to `count` messages while paused (PLY-002 single-step).

        Returns the number of messages actually pushed.
        """
        with self._lock:
            if not self.paused or not self.messages:
                return 0
            pushed = 0
            total = len(self.messages)
            while pushed < count and self.current_index < total:
                try:
                    self._queue.put(self.messages[self.current_index], timeout=0.01)
                except Exception:
                    break
                self.current_index += 1
                pushed += 1
            if pushed:
                self._emit('playback_progress', self.current_index / total)
            return pushed

    def stop(self):
        self._stop_event.set()
        self.running = False
        if self.is_alive():
            self.join(timeout=2.0)
        # Drain queue
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except Empty:
                break

    def seek(self, timestamp: float):
        """Seek to message closest to timestamp."""
        with self._lock:
            for i, msg in enumerate(self.messages):
                if msg.timestamp >= timestamp:
                    self.current_index = i
                    break

    def set_speed(self, speed: float):
        """Set playback speed."""
        with self._lock:
            self.speed = max(0.1, speed)


class SimplePlaybackEngine(threading.Thread):
    """Original simple playback engine (no buffering, direct emit).
    
    Suitable for CLI/non-GUI use where per-frame timing matters.
    """

    def __init__(self, messages: List[CANMessage], speed: float = 1.0, loop: bool = False):
        super().__init__(daemon=True)
        self.messages = messages
        self.speed = speed
        self.loop = loop
        self.current_index = 0
        self.running = False
        self.paused = False
        self._lock = threading.Lock()
        self._emitter = EventEmitter()

    def on(self, event: str, callback: Callable):
        self._emitter.on(event, callback)

    def run(self):
        self.running = True
        self._emit('playback_started')

        while self.running:
            if not self.messages:
                break

            start_time = time.perf_counter()
            first_msg_time = self.messages[0].timestamp

            while self.running and self.current_index < len(self.messages):
                with self._lock:
                    if self.paused:
                        time.sleep(0.01)
                        continue
                    idx = self.current_index

                msg = self.messages[idx]
                target_time = (msg.timestamp - first_msg_time) / self.speed
                elapsed = time.perf_counter() - start_time

                if target_time > elapsed:
                    sleep_time = min(target_time - elapsed, 0.1)
                    time.sleep(sleep_time)
                    continue

                self._emit('message_ready', msg)

                with self._lock:
                    self.current_index += 1
                    progress = self.current_index / len(self.messages)

                self._emit('playback_progress', progress)

            if not self.loop:
                break

            with self._lock:
                self.current_index = 0

        self.running = False
        self._emit('playback_finished')
        self._emit('playback_stopped')

    def _emit(self, event: str, *args):
        self._emitter.emit(event, *args)

    def pause(self):
        with self._lock:
            self.paused = not self.paused

    def stop(self):
        self.running = False
        if self.is_alive():
            self.join(timeout=1.0)
