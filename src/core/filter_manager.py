"""Filter Manager for CANalyzer - manages message filters."""

import re
from typing import Optional, List, Callable, Set
from dataclasses import dataclass, field
from enum import Enum, auto

from PySide6.QtCore import QObject, Signal

from .message import CANMessage


class FilterType(Enum):
    """Filter type enumeration."""
    ID = auto()
    ID_RANGE = auto()
    CHANNEL = auto()
    DIRECTION = auto()
    DATA = auto()
    NAME = auto()


@dataclass
class FilterRule:
    """Single filter rule."""
    filter_type: FilterType
    value: any
    enabled: bool = True
    invert: bool = False  # If True, invert the match (exclude instead of include)


class FilterManager(QObject):
    """Message filter manager."""

    filters_changed = Signal()

    def __init__(self):
        super().__init__()
        self._filters: List[FilterRule] = []
        self._id_whitelist: Set[int] = set()
        self._id_blacklist: Set[int] = set()
        self._name_pattern: Optional[re.Pattern] = None

    def add_id_filter(self, can_id: int, mask: Optional[int] = None, invert: bool = False) -> FilterRule:
        """Add an ID filter."""
        rule = FilterRule(
            filter_type=FilterType.ID,
            value=(can_id, mask),
            invert=invert
        )
        self._filters.append(rule)
        if invert:
            self._id_blacklist.add(can_id)
        else:
            self._id_whitelist.add(can_id)
        self.filters_changed.emit()
        return rule

    def add_id_range_filter(self, start_id: int, end_id: int, invert: bool = False) -> FilterRule:
        """Add an ID range filter."""
        rule = FilterRule(
            filter_type=FilterType.ID_RANGE,
            value=(start_id, end_id),
            invert=invert
        )
        self._filters.append(rule)
        self.filters_changed.emit()
        return rule

    def add_channel_filter(self, channel: int, invert: bool = False) -> FilterRule:
        """Add a channel filter."""
        rule = FilterRule(
            filter_type=FilterType.CHANNEL,
            value=channel,
            invert=invert
        )
        self._filters.append(rule)
        self.filters_changed.emit()
        return rule

    def add_direction_filter(self, tx_only: bool = False, invert: bool = False) -> FilterRule:
        """Add a direction filter."""
        rule = FilterRule(
            filter_type=FilterType.DIRECTION,
            value=tx_only,
            invert=invert
        )
        self._filters.append(rule)
        self.filters_changed.emit()
        return rule

    def add_name_filter(self, pattern: str, invert: bool = False) -> FilterRule:
        """Add a name pattern filter (regex)."""
        try:
            compiled = re.compile(pattern, re.IGNORECASE)
            self._name_pattern = compiled
        except re.error:
            self._name_pattern = None

        rule = FilterRule(
            filter_type=FilterType.NAME,
            value=pattern,
            invert=invert
        )
        self._filters.append(rule)
        self.filters_changed.emit()
        return rule

    def remove_filter(self, rule: FilterRule):
        """Remove a filter rule."""
        if rule in self._filters:
            self._filters.remove(rule)
            # Update whitelist/blacklist if needed
            if rule.filter_type == FilterType.ID:
                can_id, _ = rule.value
                self._id_whitelist.discard(can_id)
                self._id_blacklist.discard(can_id)
        self.filters_changed.emit()

    def clear_filters(self):
        """Clear all filters."""
        self._filters.clear()
        self._id_whitelist.clear()
        self._id_blacklist.clear()
        self._name_pattern = None
        self.filters_changed.emit()

    def apply_filter(self, msg: CANMessage) -> bool:
        """Apply all filters to a message. Returns True if message passes."""
        if not self._filters:
            return True

        for rule in self._filters:
            if not rule.enabled:
                continue

            match = self._match_rule(msg, rule)
            if rule.invert:
                if match:  # If inverted and matches, reject
                    return False
            else:
                if not match:  # If not inverted and doesn't match, reject
                    return False

        return True

    def _match_rule(self, msg: CANMessage, rule: FilterRule) -> bool:
        """Check if a message matches a single rule."""
        if rule.filter_type == FilterType.ID:
            can_id, mask = rule.value
            if mask is not None:
                return (msg.arbitration_id & mask) == (can_id & mask)
            return msg.arbitration_id == can_id

        elif rule.filter_type == FilterType.ID_RANGE:
            start, end = rule.value
            return start <= msg.arbitration_id <= end

        elif rule.filter_type == FilterType.CHANNEL:
            return msg.channel == rule.value

        elif rule.filter_type == FilterType.DIRECTION:
            from .message import Direction
            if rule.value:  # TX only
                return msg.direction == Direction.TX
            else:  # RX only
                return msg.direction == Direction.RX

        elif rule.filter_type == FilterType.NAME:
            if self._name_pattern:
                return bool(self._name_pattern.search(msg.name))
            return True

        return True

    def get_filters(self) -> List[FilterRule]:
        """Get all filter rules."""
        return list(self._filters)

    def is_filtered(self, can_id: int) -> bool:
        """Quick check if an ID is in the whitelist."""
        if not self._id_whitelist:
            return True
        return can_id in self._id_whitelist
