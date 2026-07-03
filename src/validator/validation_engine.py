"""Validation engine for signal mapping verification."""

import ast
import logging
import operator
import threading
import time
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


class ValidationResult(Enum):
    """Validation result status."""
    PASS = "PASS"
    FAIL = "FAIL"
    TIMEOUT = "TIMEOUT"
    PENDING = "PENDING"
    ERROR = "ERROR"


@dataclass
class ValidationRule:
    """Defines a validation rule for CAN-to-Cyber/ROS signal mapping."""
    name: str
    description: str = ""
    
    # CAN side
    can_id: Optional[int] = None
    can_signal: Optional[str] = None
    can_transform: Optional[str] = None  # Formula: "x * 0.01"
    
    # Cyber/ROS side
    bridge_type: str = "cyberrt"  # cyberrt, ros1, ros2
    bridge_channel: str = ""  # topic or channel name
    bridge_field: str = ""  # field path: "speed_mps" or nested: "header.timestamp"
    
    # Validation criteria
    expected_relation: str = "equal"  # equal, proportional, offset, formula
    formula: Optional[str] = None  # Custom formula: "can_speed * 0.2778 == cyber_speed"
    tolerance_abs: float = 0.0
    tolerance_rel: float = 0.05
    timeout_sec: float = 5.0
    
    # Expected value (if known constant)
    expected_value: Optional[float] = None


@dataclass
class ValidationRecord:
    """Single validation execution record."""
    rule_name: str
    timestamp: float
    result: ValidationResult
    can_value: Any
    bridge_value: Any
    expected_value: Optional[Any] = None
    actual_value: Optional[Any] = None
    error: Optional[str] = None
    details: Dict[str, Any] = field(default_factory=dict)


class SafeEvaluator:
    """Safe mathematical expression evaluator.
    
    Restricts operations to prevent code injection.
    Supports: +, -, *, /, **, abs, min, max, round
    """
    
    _SAFE_NODES = (
        ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant, ast.Name, ast.Load,
        ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Mod, ast.Pow,
        ast.USub, ast.UAdd,
        ast.Call, ast.Attribute,
        ast.Compare, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE,
        ast.BoolOp, ast.And, ast.Or,
        ast.Num, ast.NameConstant, ast.Str,
    )
    
    _SAFE_NAMES = {
        'abs': abs, 'min': min, 'max': max, 'round': round,
        'float': float, 'int': int,
        'pow': pow, 'divmod': divmod,
    }
    
    _OPS = {
        ast.Add: operator.add, ast.Sub: operator.sub,
        ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Mod: operator.mod, ast.Pow: operator.pow,
        ast.Eq: operator.eq, ast.NotEq: operator.ne,
        ast.Lt: operator.lt, ast.LtE: operator.le,
        ast.Gt: operator.gt, ast.GtE: operator.ge,
    }
    
    def __init__(self, variables: Dict[str, Any]):
        self._variables = variables
    
    def eval(self, expr: str) -> Any:
        """Safely evaluate a mathematical expression."""
        try:
            tree = ast.parse(expr, mode='eval')
            self._validate(tree)
            return self._eval_node(tree.body)
        except Exception as e:
            raise ValueError(f"Expression evaluation error: {e}")
    
    def _validate(self, node: ast.AST):
        """Validate AST nodes are safe."""
        if not isinstance(node, self._SAFE_NODES):
            raise ValueError(f"Unsafe AST node: {type(node).__name__}")
        for child in ast.iter_child_nodes(node):
            self._validate(child)
    
    def _eval_node(self, node: ast.AST) -> Any:
        """Evaluate a single AST node."""
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Num):  # Python < 3.8
            return node.n
        if isinstance(node, ast.NameConstant):  # Python < 3.8
            return node.value
        if isinstance(node, ast.Str):  # Python < 3.8
            return node.s
        if isinstance(node, ast.Name):
            if node.id in self._variables:
                return self._variables[node.id]
            if node.id in self._SAFE_NAMES:
                return self._SAFE_NAMES[node.id]
            raise ValueError(f"Unknown variable: {node.id}")
        if isinstance(node, ast.BinOp):
            left = self._eval_node(node.left)
            right = self._eval_node(node.right)
            op_type = type(node.op)
            if op_type in self._OPS:
                return self._OPS[op_type](left, right)
            raise ValueError(f"Unsupported binary operator: {op_type.__name__}")
        if isinstance(node, ast.UnaryOp):
            val = self._eval_node(node.operand)
            if isinstance(node.op, ast.USub):
                return -val
            if isinstance(node.op, ast.UAdd):
                return +val
            raise ValueError(f"Unsupported unary operator")
        if isinstance(node, ast.Call):
            func = self._eval_node(node.func)
            args = [self._eval_node(arg) for arg in node.args]
            return func(*args)
        if isinstance(node, ast.Compare):
            left = self._eval_node(node.left)
            for op, comparator in zip(node.ops, node.comparators):
                right = self._eval_node(comparator)
                op_type = type(op)
                if op_type not in self._OPS:
                    raise ValueError(f"Unsupported comparison: {op_type.__name__}")
                if not self._OPS[op_type](left, right):
                    return False
                left = right
            return True
        if isinstance(node, ast.BoolOp):
            values = [self._eval_node(v) for v in node.values]
            if isinstance(node.op, ast.And):
                return all(values)
            if isinstance(node.op, ast.Or):
                return any(values)
        raise ValueError(f"Unsupported AST node: {type(node).__name__}")


class ValidationEngine:
    """Engine for managing and executing validation rules.
    
    Coordinates CAN signal values with Cyber/ROS values and evaluates
    validation rules in real-time.
    """
    
    def __init__(self):
        self._rules: List[ValidationRule] = []
        self._records: List[ValidationRecord] = []
        self._can_values: Dict[str, Tuple[Any, float]] = {}  # signal -> (value, timestamp)
        self._bridge_values: Dict[str, Tuple[Any, float]] = {}  # channel.field -> (value, timestamp)
        self._lock = threading.Lock()
        self._on_result: Optional[Callable[[ValidationRecord], None]] = None
        self._pending_checks: Dict[str, threading.Timer] = {}
        
    def add_rule(self, rule: ValidationRule) -> int:
        """Add a validation rule. Returns rule index."""
        with self._lock:
            self._rules.append(rule)
            return len(self._rules) - 1
    
    def remove_rule(self, index: int) -> bool:
        """Remove a rule by index."""
        with self._lock:
            if 0 <= index < len(self._rules):
                self._rules.pop(index)
                return True
            return False
    
    def get_rules(self) -> List[ValidationRule]:
        """Get all registered rules."""
        with self._lock:
            return list(self._rules)
    
    def on_can_signal(self, signal_name: str, value: Any, 
                      timestamp: Optional[float] = None):
        """Update CAN signal value.
        
        Args:
            signal_name: Signal name (e.g., "VehicleSpeed")
            value: Signal value (raw or physical)
            timestamp: Optional timestamp (defaults to current time)
        """
        ts = timestamp or time.time()
        with self._lock:
            self._can_values[signal_name] = (value, ts)
            # Check all rules that depend on this signal
            self._check_matching_rules(signal_name, is_can=True)
    
    def on_bridge_message(self, channel: str, field: str, value: Any,
                          timestamp: Optional[float] = None):
        """Update Cyber/ROS value.
        
        Args:
            channel: Channel/topic name
            field: Field name or path (e.g., "speed_mps")
            value: Field value
            timestamp: Optional timestamp
        """
        key = f"{channel}.{field}"
        ts = timestamp or time.time()
        with self._lock:
            self._bridge_values[key] = (value, ts)
            self._check_matching_rules(key, is_can=False)
    
    def _check_matching_rules(self, key: str, is_can: bool):
        """Check rules that match the updated key."""
        for rule in self._rules:
            if is_can and rule.can_signal == key:
                # Schedule check for when bridge value arrives (or timeout)
                self._schedule_check(rule)
            elif not is_can:
                bridge_key = f"{rule.bridge_channel}.{rule.bridge_field}"
                if bridge_key == key:
                    self._execute_rule(rule)
    
    def _schedule_check(self, rule: ValidationRule):
        """Schedule a delayed check for when bridge value arrives."""
        # Cancel existing timer for this rule
        if rule.name in self._pending_checks:
            self._pending_checks[rule.name].cancel()
        
        def _timeout_check():
            # Check if we already have a result, if not, record timeout
            with self._lock:
                bridge_key = f"{rule.bridge_channel}.{rule.bridge_field}"
                if bridge_key not in self._bridge_values:
                    record = ValidationRecord(
                        rule_name=rule.name,
                        timestamp=time.time(),
                        result=ValidationResult.TIMEOUT,
                        can_value=self._can_values.get(rule.can_signal, (None, 0))[0],
                        bridge_value=None,
                        error=f"Timeout waiting for bridge value ({rule.timeout_sec}s)"
                    )
                    self._records.append(record)
                    if self._on_result:
                        self._on_result(record)
            
        timer = threading.Timer(rule.timeout_sec, _timeout_check)
        timer.daemon = True
        self._pending_checks[rule.name] = timer
        timer.start()
    
    def _execute_rule(self, rule: ValidationRule) -> Optional[ValidationRecord]:
        """Execute a single validation rule."""
        try:
            # Get CAN value
            can_raw = self._can_values.get(rule.can_signal)
            if not can_raw:
                return None
            can_value, can_ts = can_raw
            
            # Apply CAN transform
            if rule.can_transform:
                evaluator = SafeEvaluator({'x': can_value, 'can': can_value})
                can_transformed = evaluator.eval(rule.can_transform)
            else:
                can_transformed = can_value
            
            # Get bridge value
            bridge_key = f"{rule.bridge_channel}.{rule.bridge_field}"
            bridge_raw = self._bridge_values.get(bridge_key)
            if not bridge_raw:
                return None
            bridge_value, bridge_ts = bridge_raw
            
            # Evaluate based on relation type
            result, expected, actual = self._evaluate_relation(
                rule, can_transformed, bridge_value
            )
            
            record = ValidationRecord(
                rule_name=rule.name,
                timestamp=time.time(),
                result=result,
                can_value=can_value,
                bridge_value=bridge_value,
                expected_value=expected,
                actual_value=actual,
                details={
                    'can_transformed': can_transformed,
                    'can_timestamp': can_ts,
                    'bridge_timestamp': bridge_ts,
                    'latency_ms': (bridge_ts - can_ts) * 1000,
                    'tolerance_abs': rule.tolerance_abs,
                    'tolerance_rel': rule.tolerance_rel,
                }
            )
            
            with self._lock:
                self._records.append(record)
            
            # Cancel pending timeout
            if rule.name in self._pending_checks:
                self._pending_checks[rule.name].cancel()
                del self._pending_checks[rule.name]
            
            if self._on_result:
                self._on_result(record)
            
            return record
            
        except Exception as e:
            record = ValidationRecord(
                rule_name=rule.name,
                timestamp=time.time(),
                result=ValidationResult.ERROR,
                can_value=None,
                bridge_value=None,
                error=str(e)
            )
            with self._lock:
                self._records.append(record)
            if self._on_result:
                self._on_result(record)
            return record
    
    def _evaluate_relation(self, rule: ValidationRule, 
                           can_val: Any, bridge_val: Any) -> Tuple[ValidationResult, Any, Any]:
        """Evaluate the relation between CAN and bridge values.
        
        Returns:
            Tuple of (result, expected_value, actual_value)
        """
        # If expected value is explicitly set, use it
        if rule.expected_value is not None:
            expected = rule.expected_value
        else:
            expected = can_val
        
        actual = bridge_val
        
        # Evaluate using custom formula if provided
        if rule.formula:
            evaluator = SafeEvaluator({
                'can_speed': can_val, 'can': can_val,
                'cyber_speed': bridge_val, 'cyber': bridge_val,
                'bridge': bridge_val, 'x': can_val, 'y': bridge_val
            })
            formula_result = evaluator.eval(rule.formula)
            if isinstance(formula_result, bool):
                return (ValidationResult.PASS if formula_result else ValidationResult.FAIL,
                        expected, actual)
            else:
                expected = formula_result
        
        # Compute difference based on relation type
        if rule.expected_relation == "equal":
            diff = abs(actual - expected) if isinstance(actual, (int, float)) and \
                                              isinstance(expected, (int, float)) else \
                   (0 if actual == expected else 1)
            
            abs_ok = diff <= rule.tolerance_abs if rule.tolerance_abs > 0 else False
            rel_ok = diff <= abs(expected) * rule.tolerance_rel if expected != 0 else False
            
            if rule.tolerance_abs > 0 and abs_ok:
                return ValidationResult.PASS, expected, actual
            if rule.tolerance_rel > 0 and rel_ok:
                return ValidationResult.PASS, expected, actual
            if rule.tolerance_abs == 0 and rule.tolerance_rel == 0:
                return (ValidationResult.PASS if actual == expected else ValidationResult.FAIL,
                        expected, actual)
            return ValidationResult.FAIL, expected, actual
            
        elif rule.expected_relation == "proportional":
            # Check if bridge value is proportional to CAN value
            # (e.g., km/h -> m/s has factor 0.2778)
            if can_val == 0:
                return (ValidationResult.PASS if abs(actual) <= rule.tolerance_abs else ValidationResult.FAIL,
                        expected, actual)
            ratio = actual / can_val if isinstance(actual, (int, float)) and can_val != 0 else 0
            expected_ratio = expected / can_val if expected != 0 else 0
            diff = abs(ratio - expected_ratio)
            
            if diff <= rule.tolerance_rel:
                return ValidationResult.PASS, expected, actual
            return ValidationResult.FAIL, expected, actual
            
        elif rule.expected_relation == "offset":
            # bridge = can + offset
            offset = actual - can_val if isinstance(actual, (int, float)) else 0
            expected_offset = expected - can_val if isinstance(expected, (int, float)) else 0
            diff = abs(offset - expected_offset)
            
            if diff <= rule.tolerance_abs:
                return ValidationResult.PASS, expected, actual
            return ValidationResult.FAIL, expected, actual
            
        else:
            # Default: exact equality
            return (ValidationResult.PASS if actual == expected else ValidationResult.FAIL,
                    expected, actual)
    
    def get_report(self) -> Dict[str, Any]:
        """Generate comprehensive validation report."""
        with self._lock:
            records = list(self._records)
        
        total = len(records)
        passed = sum(1 for r in records if r.result == ValidationResult.PASS)
        failed = sum(1 for r in records if r.result == ValidationResult.FAIL)
        timeout = sum(1 for r in records if r.result == ValidationResult.TIMEOUT)
        error = sum(1 for r in records if r.result == ValidationResult.ERROR)
        
        # Group by rule
        rule_stats: Dict[str, Dict] = {}
        for r in records:
            if r.rule_name not in rule_stats:
                rule_stats[r.rule_name] = {
                    'total': 0, 'passed': 0, 'failed': 0, 'timeout': 0, 'error': 0,
                    'records': []
                }
            rule_stats[r.rule_name]['total'] += 1
            rule_stats[r.rule_name]['records'].append(r)
            if r.result == ValidationResult.PASS:
                rule_stats[r.rule_name]['passed'] += 1
            elif r.result == ValidationResult.FAIL:
                rule_stats[r.rule_name]['failed'] += 1
            elif r.result == ValidationResult.TIMEOUT:
                rule_stats[r.rule_name]['timeout'] += 1
            elif r.result == ValidationResult.ERROR:
                rule_stats[r.rule_name]['error'] += 1
        
        return {
            'summary': {
                'total': total,
                'passed': passed,
                'failed': failed,
                'timeout': timeout,
                'error': error,
                'pass_rate': (passed / total * 100) if total > 0 else 0,
                'start_time': records[0].timestamp if records else None,
                'end_time': records[-1].timestamp if records else None,
            },
            'rule_stats': {
                name: {
                    'total': s['total'],
                    'passed': s['passed'],
                    'failed': s['failed'],
                    'timeout': s['timeout'],
                    'error': s['error'],
                    'pass_rate': (s['passed'] / s['total'] * 100) if s['total'] > 0 else 0,
                }
                for name, s in rule_stats.items()
            },
            'records': [
                {
                    'rule': r.rule_name,
                    'time': r.timestamp,
                    'result': r.result.value,
                    'can_value': r.can_value,
                    'bridge_value': r.bridge_value,
                    'expected': r.expected_value,
                    'actual': r.actual_value,
                    'error': r.error,
                    'details': r.details
                }
                for r in records
            ]
        }
    
    def export_csv(self, filepath: str) -> bool:
        """Export validation records to CSV."""
        import csv
        try:
            with self._lock:
                records = list(self._records)
            
            with open(filepath, 'w', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)
                writer.writerow([
                    'Rule', 'Timestamp', 'Result', 'CAN Value', 'Bridge Value',
                    'Expected', 'Actual', 'Error', 'Latency(ms)', 'Details'
                ])
                
                for r in records:
                    latency = r.details.get('latency_ms', '') if r.details else ''
                    writer.writerow([
                        r.rule_name, r.timestamp, r.result.value,
                        r.can_value, r.bridge_value,
                        r.expected_value, r.actual_value,
                        r.error or '', latency,
                        str(r.details) if r.details else ''
                    ])
            
            logger.info(f"Exported {len(records)} records to {filepath}")
            return True
            
        except Exception as e:
            logger.error(f"CSV export failed: {e}")
            return False
    
    def set_result_callback(self, callback: Callable[[ValidationRecord], None]):
        """Set callback for real-time validation results."""
        self._on_result = callback
    
    def clear_records(self):
        """Clear all validation records."""
        with self._lock:
            self._records.clear()
            self._can_values.clear()
            self._bridge_values.clear()
            for timer in self._pending_checks.values():
                timer.cancel()
            self._pending_checks.clear()
