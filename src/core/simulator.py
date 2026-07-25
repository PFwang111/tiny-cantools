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
from .message import CANMessage
from ..validator.validation_engine import SafeEvaluator

logger = logging.getLogger(__name__)


class FaultConfig:
    """Fault injection settings for one simulated message (SIM-006).

    Modes:
    - drop / timeout: frames are dropped (message timeout simulation)
    - freeze: keep sending the first captured frame
    - random: random payload
    - bitflip: flip one bit (bit index)
    - outofrange: signal values pushed beyond DBC min/max
    - cycle: cycle time multiplied by cycle_factor (no frame mutation)

    duration_s > 0 auto-recovers (clears the fault) after that many seconds.
    """

    MODES = ("drop", "timeout", "freeze", "random", "bitflip", "outofrange", "cycle")

    def __init__(self, mode: str = "drop", rate: float = 1.0, bit: int = 0,
                 cycle_factor: float = 1.0, duration_s: float = 0.0):
        if mode not in self.MODES:
            raise ValueError(f"Unknown fault mode: {mode}")
        self.mode = mode
        self.rate = max(0.0, min(1.0, rate))  # probability per cycle
        self.bit = bit                        # bit index for bitflip mode
        self.cycle_factor = max(0.1, cycle_factor)
        self.duration_s = max(0.0, duration_s)
        self.started_at: Optional[float] = None  # monotonic, set on first apply

    def is_expired(self, now: float) -> bool:
        return (self.duration_s > 0 and self.started_at is not None
                and now - self.started_at >= self.duration_s)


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
        # Callback (node_name, signal, value) set by NodeSimulator (SIM-004 history)
        self.on_write: Optional[Callable[[str, str, float], None]] = None

        # Init signal values to DBC minimum (or 0)
        for sig in dbc_message.signals:
            minimum = getattr(sig, "minimum", None)
            self.signal_values[sig.name] = float(minimum) if minimum is not None else 0.0

    # ------------------------------------------------------------ values

    def set_signal(self, signal: str, value: float):
        if signal in self.signal_values:
            self.signal_values[signal] = float(value)
            if self.on_write:
                self.on_write(self.name, signal, float(value))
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
        if self.fault.started_at is None:
            self.fault.started_at = time.monotonic()
        if random.random() > self.fault.rate:
            return encoded
        frame_id, data, is_ext = encoded
        mode = self.fault.mode
        if mode in ("drop", "timeout", "cycle"):
            return None if mode != "cycle" else encoded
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
        if mode == "outofrange":
            bumped = dict(self.signal_values)
            for sig in self.dbc_message.signals:
                minimum = getattr(sig, "minimum", None)
                maximum = getattr(sig, "maximum", None)
                if minimum is None or maximum is None or maximum <= minimum:
                    continue
                span = maximum - minimum
                target = maximum + span * 0.25
                if not getattr(sig, "is_float", False):
                    # Clamp to what the bit width can actually carry
                    length = getattr(sig, "length", 8)
                    scale = getattr(sig, "scale", 1) or 1
                    offset = getattr(sig, "offset", 0) or 0
                    if getattr(sig, "is_signed", False):
                        raw_max = (1 << (length - 1)) - 1
                    else:
                        raw_max = (1 << length) - 1
                    encodable_max = raw_max * scale + offset
                    target = min(target, encodable_max)
                bumped[sig.name] = target
            try:
                data = self.dbc_message.encode(bumped, strict=False)
                return frame_id, data, is_ext
            except Exception:
                return encoded  # still overflowing: send original
        return encoded

    def effective_cycle_s(self) -> float:
        """Cycle seconds with cycle-anomaly fault factor applied."""
        factor = 1.0
        if self.fault is not None and self.fault.mode == "cycle":
            factor = self.fault.cycle_factor
        return self.cycle_ms / 1000.0 * factor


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


class EventRule:
    """Event-response rule (SIM-005): trigger on an RX frame, act on the sim.

    trigger_id: CAN ID to match.
    condition: optional safe expression over the trigger message's signal
               names (empty = always fires).
    action: "set"  -> write target ("Node.Msg.Signal" or "Msg.Signal") = value
            "send" -> emit an extra frame (send_id, send_data)
    """

    def __init__(self, trigger_id: int, condition: str = "",
                 action: str = "set", target: str = "", value: float = 0.0,
                 send_id: int = 0, send_data: bytes = b"",
                 send_extended: bool = False):
        self.trigger_id = trigger_id
        self.condition = condition
        self.action = action
        self.target = target
        self.value = float(value)
        self.send_id = send_id
        self.send_data = bytes(send_data)
        self.send_extended = send_extended
        self.enabled = True
        self.fire_count = 0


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
        self._rules: List[EventRule] = []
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
            for msg in messages:
                msg.on_write = self._make_write_hook(name)
        logger.info(f"Simulator node added: {name} ({len(messages)} messages)")
        return True

    def _make_write_hook(self, node_name: str):
        def hook(msg_name: str, signal: str, value: float):
            self.emit("signal_written", node_name, msg_name, signal, value)
        return hook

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

    # ------------------------------------------------- event rules (SIM-005)

    def add_rule(self, rule: EventRule) -> int:
        with self._lock:
            self._rules.append(rule)
            return len(self._rules) - 1

    def remove_rule(self, index: int) -> bool:
        with self._lock:
            if 0 <= index < len(self._rules):
                self._rules.pop(index)
                return True
        return False

    def get_rules(self) -> List[EventRule]:
        return list(self._rules)

    def process_rx(self, msg: CANMessage):
        """Evaluate event rules against an incoming (decoded) message."""
        with self._lock:
            rules = [r for r in self._rules if r.enabled
                     and r.trigger_id == msg.arbitration_id]
        if not rules:
            return
        ctx = {name: sv.physical_value for name, sv in msg.signals.items()}
        for rule in rules:
            if rule.condition:
                try:
                    if not SafeEvaluator(ctx).eval(rule.condition):
                        continue
                except Exception as e:
                    logger.warning(f"Rule condition error: {e}")
                    continue
            rule.fire_count += 1
            self._fire_rule(rule)

    def _fire_rule(self, rule: EventRule):
        if rule.action == "set":
            parts = rule.target.split(".")
            if len(parts) == 3:
                node = self._nodes.get(parts[0])
                targets = [(node.messages.get(parts[1]) if node else None, parts[2])]
            elif len(parts) == 2:
                targets = [
                    (n.messages.get(parts[0]), parts[1])
                    for n in self._nodes.values()
                ]
            else:
                return
            for sim_msg, sig in targets:
                if sim_msg and sig in sim_msg.signal_values:
                    sim_msg.set_signal(sig, rule.value)
        elif rule.action == "send":
            self.emit("tx_batch", [(
                rule.send_id, rule.send_data, rule.send_extended,
                self.channel, "event",
            )])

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
                    # Auto-recover expired faults (SIM-006 duration)
                    if msg.fault is not None and msg.fault.is_expired(now):
                        logger.info(f"Fault auto-recovered: {node.name}.{msg.name}")
                        msg.fault = None
                        msg._frozen_data = None
                        self.emit("fault_recovered", node.name, msg.name)
                    msg._evaluate_expressions(ctx)
                    encoded = msg.encode()
                    if encoded is not None:
                        msg.tx_count += 1  # attempts, including dropped ones
                        encoded = msg.apply_fault(encoded)
                    if encoded is not None:
                        frame_id, data, is_ext = encoded
                        batch.append((frame_id, data, is_ext,
                                      self.channel, node.name))
                    msg._next_due = now + msg.effective_cycle_s()
            if batch:
                self.emit("tx_batch", batch)
            self._stop_event.wait(self.TICK_S)
