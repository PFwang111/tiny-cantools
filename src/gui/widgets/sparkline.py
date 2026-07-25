"""Sparkline cell delegate for the signal watch panel (WCH-002).

Paints a mini trend chart (polyline of the recent value history) directly
inside a table cell, with an optional threshold band overlay — no per-row
plot widgets required.
"""

import logging
from typing import Optional

from PySide6.QtCore import Qt, QRect
from PySide6.QtGui import QPainter, QPen, QColor, QPolygonF, QBrush
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QStyledItemDelegate, QStyle

logger = logging.getLogger(__name__)

# Data roles expected on the model item:
#   Qt.UserRole     -> list of recent values (oldest..newest)
#   Qt.UserRole + 1 -> (low, high) threshold tuple or None
#   Qt.UserRole + 2 -> bool: alarm active


class SparklineDelegate(QStyledItemDelegate):
    """Draws a compact sparkline for a list of recent values."""

    def paint(self, painter: QPainter, option, index):
        self.initStyleOption(option, index)
        painter.save()

        rect = option.rect.adjusted(2, 2, -2, -2)
        if option.state & QStyle.State_Selected:
            painter.fillRect(option.rect, option.palette.highlight())
        else:
            painter.fillRect(option.rect, option.palette.base())

        values = index.data(Qt.UserRole) or []
        thresholds = index.data(Qt.UserRole + 1)
        alarm = bool(index.data(Qt.UserRole + 2))

        if len(values) < 2:
            painter.restore()
            return

        v_min = min(values)
        v_max = max(values)
        lo, hi = None, None
        if thresholds:
            lo, hi = thresholds
            if lo is not None:
                v_min = min(v_min, lo)
            if hi is not None:
                v_max = max(v_max, hi)
        if v_max == v_min:
            v_max = v_min + 1.0

        # Threshold band (green zone between low and high)
        if lo is not None or hi is not None:
            band_lo = lo if lo is not None else v_min
            band_hi = hi if hi is not None else v_max
            y_hi = self._map(band_hi, v_min, v_max, rect)
            y_lo = self._map(band_lo, v_min, v_max, rect)
            painter.fillRect(
                QRect(rect.left(), int(y_hi), rect.width(), int(y_lo - y_hi)),
                QBrush(QColor(40, 120, 60, 45)),
            )

        # Sparkline polyline
        pen_color = QColor(255, 90, 90) if alarm else QColor(100, 160, 255)
        painter.setPen(QPen(pen_color, 1.2))
        n = len(values)
        step = rect.width() / (n - 1)
        points = QPolygonF(
            [QPointF(rect.left() + i * step,
                     self._map(v, v_min, v_max, rect))
             for i, v in enumerate(values)]
        )
        painter.drawPolyline(points)

        # Last-value marker
        painter.setBrush(QBrush(pen_color))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(points[-1], 2.0, 2.0)

        painter.restore()

    @staticmethod
    def _map(value, v_min, v_max, rect) -> float:
        frac = (value - v_min) / (v_max - v_min)
        return rect.bottom() - frac * rect.height()
