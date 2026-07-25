"""ECU node simulator (SIM-001) — Qt-free core.

Simulates DBC nodes: periodically encodes and "sends" every message a
node transmits, at the DBC GenMsgCycleTime rate. Signal values are
editable at runtime, and signals can be driven by safe expressions over
other signals (e.g. veh_speed = eng_speed * 0.003).

The simulator itself only emits 'tx' events; the host application decides
whether frames go to a real CAN bus and/or the trace view. Fault
injection (Phase 5.2) hooks into SimulatedMessage via FaultConfig.
"""

import logging
import threading
import time
from typing import Callable, Dict, List, Optional

from .base import EventEmitter
from ..validator.validation_engine import SafeEvaluator

logger = logging.getLogger(__name__)


class FaultConfig:
    """Fault injection settings for one simulated message (Phase 5.2)."""

    MODES = ("drop", "freeze", "random", "bitflip")

    def __init__(self, mode: str = "drop", rate: float = 1.0, bit: int = 0):
        if mode not in self.MODES:
            raise ValueError(f"Unknown fault mode: {mode}")
        self.mode = mode
        self.rate = max(0.0, min(1.0, rate))  # probability per cycle
        self.bit = bit                        # bit index for bitflip mode


class SimulatedMessage:
    """One periodically sent message of a simulated node."""

    def __init__(self, dbc_message, default_cycle_ms: int = 100):
        self.dbc_message = dbc_message
        self.name = dbc_message.name
        self.cycle_ms = dbc_message.cycle_time or default_cycle_ms
        self.signal_values: Dict[str, float] = {}
        self.expressions: Dict[str, str] = {}
        self.fault: Optional[FaultConfig] = None
        self.enabled = True
        self.tx_count = 0
        self._next_due = 0.0
        self._frozen_data: Optional[bytes] = None

        # Init signal values to DBC minimum (or 0)
        for sig in dbc_message.signals:
            minimum = getattr(sig, "minimum", None)
            self.signal_values[sig.name] = float(minimum) if minimum is not None else 0.0

    # ------------------------------------------------------------ values

    def set_signal(self, signal: str, value: float):
        if signal in self.signal_values:
            self.signal_values[signal] = float(value)
            return True
        return False

    def set_expression(self, signal: str, expression: Optional[str]):
        """Drive a signal by a safe expression over this message's signals
        (vars = signal names), plus node-wide vars prefixed by message name."""
        if expression:
            self.expressions[signal] = expression
        else:
            self.expressions.pop(signal, None)

    def _evaluate_expressions(self, context: Dict[str, float]):
        evaluator = SafeEvaluator(context)
        for signal, expr in self.expressions.items():
            try:
                self.signal_values[signal] = float(evaluator.eval(expr))
            except Exception as e:
                logger.warning(f"Expression error {self.name}.{signal}: {e}")

    def encode(self) -> Optional[tuple]:
        """Encode current signal values -> (arbitration_id, data, is_extended)."""
        try:
            data = self.dbc_message.encode(self.signal_values)
            return self.dbc_message.frame_id, data, self.dbc_message.is_extended_frame
        except Exception as e:
            logger.warning(f"Encode failed for {self.name}: {e}")
            return None

    # --------------------------------------------------------------- fault

    def apply_fault(self, encoded: tuple) -> Optional[tuple]:
        """Apply configured fault injection; None means drop the frame."""
        if self.fault is None:
            return encoded
        import random
        if random.random() > self.fault.rate:
            return encoded
        frame_id, data, is_ext = encoded
        mode = self.fault.mode
        if mode == "drop":
            return None
        if mode == "freeze":
            if self._frozen_data is None:
                self._frozen_data = data
            return frame_id, self._frozen_data, is_ext
        if mode == "random":
            return frame_id, bytes(random.getrandbits(8) for _ in data), is_ext
        if mode == "bitflip":
            if data:
                bit = self.fault.bit % (len(data) * 8)
                mutated = bytearray(data)
                mutated[bit // 8] ^= (1 << (bit % 8))
                return frame_id, bytes(mutated), is_ext
        return encoded


class SimulatedNode:
    """A DBC sender node: its outgoing messages and shared signal context."""

    def __init__(self, name: str, messages: List[SimulatedMessage]):
        self.name = name
        self.messages: Dict[str, SimulatedMessage] = {m.name: m for m in messages}
        self.enabled = True

    def context(self) -> Dict[str, float]:
        """Signal namespace for expressions: bare names + Msg.Signal names."""
        ctx: Dict[str, float] = {}
        for msg in self.messages.values():
            for sig_name, value in msg.signal_values.items():
                ctx[sig_name] = value
                ctx[f"{msg.name}_{sig_name}"] = value
        return ctx


class NodeSimulator(EventEmitter):
    """Scheduler driving multiple simulated nodes.

    Events: tx_batch(list of (arbitration_id, data, is_extended, channel,
            node_name)), started(), stopped()
    """

    TICK_S = 0.005  # 5 ms scheduler resolution

    def __init__(self, channel: int = 0):
        super().__init__()
        self.channel = channel
        self._nodes: Dict[str, SimulatedNode] = {}
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._running = False

    # ------------------------------------------------------------ topology

    def add_node(self, name: str, messages: List[SimulatedMessage]) -> bool:
        with self._lock:
            if name in self._nodes:
                return False
            self._nodes[name] = SimulatedNode(name, messages)
        logger.info(f"Simulator node added: {name} ({len(messages)} messages)")
        return True

    def remove_node(self, name: str):
        with self._lock:
            self._nodes.pop(name, None)

    def get_node(self, name: str) -> Optional[SimulatedNode]:
        return self._nodes.get(name)

    def get_nodes(self) -> List[SimulatedNode]:
        return list(self._nodes.values())

    # ------------------------------------------------------------- control

    def start(self):
        if self._running:
            return
        self._stop_event.clear()
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self.emit("started")
        logger.info("Node simulator started")

    def stop(self):
        self._running = False
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        self._thread = None
        self.emit("stopped")
        logger.info("Node simulator stopped")

    def is_running(self) -> bool:
        return self._running

    # --------------------------------------------------------------- loop

    def _run(self):
        # Stagger first transmissions to avoid a thundering herd
        now = time.monotonic()
        with self._lock:
            nodes = list(self._nodes.values())
            offset = 0.0
            for node in nodes:
                for msg in node.messages.values():
                    msg._next_due = now + offset
                    offset += 0.001

        while not self._stop_event.is_set():
            now = time.monotonic()
            with self._lock:
                nodes = [n for n in self._nodes.values() if n.enabled]
            # Collect all due frames and emit ONE batched event per tick —
            # per-frame events can storm the host's event queue at high
            # aggregate rates (many nodes with 10 ms cycles).
            batch = []
            for node in nodes:
                ctx = node.context()
                for msg in node.messages.values():
                    if not msg.enabled or now < msg._next_due:
                        continue
                    msg._evaluate_expressions(ctx)
                    encoded = msg.encode()
                    if encoded is not None:
                        encoded = msg.apply_fault(encoded)
                    if encoded is not None:
                        frame_id, data, is_ext = encoded
                        msg.tx_count += 1
                        batch.append((frame_id, data, is_ext,
                                      self.channel, node.name))
                    msg._next_due = now + msg.cycle_ms / 1000.0
            if batch:
                self.emit("tx_batch", batch)
            self._stop_event.wait(self.TICK_S)
