"""Application theming: dark (default) / light stylesheet + pyqtgraph config."""

import logging

logger = logging.getLogger(__name__)

DARK_QSS = """
QWidget {
    background-color: #2b2b2b;
    color: #e0e0e0;
    font-size: 9pt;
}
QMainWindow::separator { background: #1e1e1e; width: 2px; height: 2px; }
QMenuBar { background-color: #2b2b2b; border-bottom: 1px solid #1e1e1e; }
QMenuBar::item { padding: 4px 10px; background: transparent; }
QMenuBar::item:selected { background: #3c3c3c; border-radius: 4px; }
QMenu {
    background-color: #2b2b2b; border: 1px solid #3c3c3c;
}
QMenu::item { padding: 5px 24px; }
QMenu::item:selected { background: #0d5a9e; }
QMenu::separator { height: 1px; background: #3c3c3c; margin: 4px 8px; }

QPushButton {
    background-color: #3c3c3c; border: 1px solid #4a4a4a;
    border-radius: 4px; padding: 4px 12px;
}
QPushButton:hover { background-color: #4a4a4a; }
QPushButton:pressed { background-color: #2d2d2d; }
QPushButton:checked { background-color: #0d5a9e; border-color: #1273c4; }
QPushButton:disabled { color: #777; background-color: #333; }

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit {
    background-color: #1e1e1e; border: 1px solid #3c3c3c;
    border-radius: 3px; padding: 3px 6px;
    selection-background-color: #0d5a9e;
}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus { border-color: #1273c4; }
QComboBox::drop-down { border: none; width: 20px; }
QComboBox QAbstractItemView {
    background-color: #2b2b2b; border: 1px solid #3c3c3c;
    selection-background-color: #0d5a9e;
}

QTableView, QTreeView, QTreeWidget, QTableWidget, QListWidget {
    background-color: #1e1e1e; alternate-background-color: #242424;
    border: 1px solid #3c3c3c; gridline-color: #2e2e2e;
    selection-background-color: #0d5a9e;
}
QHeaderView::section {
    background-color: #333; border: none;
    border-right: 1px solid #2b2b2b; border-bottom: 1px solid #2b2b2b;
    padding: 4px 6px;
}

QDockWidget { color: #c0c0c0; titlebar-close-icon: none; }
QDockWidget::title {
    background: #333; padding: 6px 8px;
    border-bottom: 1px solid #1e1e1e;
}

QTabWidget::pane { border: 1px solid #3c3c3c; }
QTabBar::tab {
    background: #333; padding: 5px 12px;
    border: 1px solid #3c3c3c; border-bottom: none;
    border-top-left-radius: 4px; border-top-right-radius: 4px;
}
QTabBar::tab:selected { background: #0d5a9e; }
QTabBar::tab:hover:!selected { background: #444; }

QStatusBar { background: #252525; border-top: 1px solid #1e1e1e; }
QStatusBar::item { border: none; }
QToolBar { background: #2b2b2b; border: none; spacing: 4px; padding: 3px; }
QToolBar::separator { background: #4a4a4a; width: 1px; margin: 2px 4px; }
QToolButton {
    background: transparent; border-radius: 4px; padding: 4px 8px;
}
QToolButton:hover { background: #3c3c3c; }
QToolButton:checked { background: #0d5a9e; }

QProgressBar {
    background: #1e1e1e; border: 1px solid #3c3c3c; border-radius: 3px;
    text-align: center; color: #e0e0e0;
}
QProgressBar::chunk { background: #0d5a9e; border-radius: 2px; }

QScrollBar:vertical { background: #2b2b2b; width: 12px; }
QScrollBar::handle:vertical {
    background: #4a4a4a; min-height: 24px; border-radius: 6px; margin: 2px;
}
QScrollBar::handle:vertical:hover { background: #5a5a5a; }
QScrollBar:horizontal { background: #2b2b2b; height: 12px; }
QScrollBar::handle:horizontal {
    background: #4a4a4a; min-width: 24px; border-radius: 6px; margin: 2px;
}
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }

QSplitter::handle { background: #1e1e1e; }
QSplitter::handle:horizontal { width: 2px; }
QSplitter::handle:vertical { height: 2px; }

QToolTip {
    background-color: #333; color: #e0e0e0;
    border: 1px solid #4a4a4a; padding: 4px 6px;
}
QCheckBox, QRadioButton { spacing: 6px; }
QGroupBox {
    border: 1px solid #3c3c3c; border-radius: 4px;
    margin-top: 10px; padding-top: 8px;
}
QGroupBox::title { subcontrol-origin: margin; left: 8px; padding: 0 4px; }
"""

# Theme state so non-QSS renderers (trace model brushes) can adapt
_dark_enabled = True


def is_dark() -> bool:
    return _dark_enabled


def apply_theme(app, dark: bool):
    """Apply dark/light theme app-wide (stylesheet + pyqtgraph defaults)."""
    global _dark_enabled
    _dark_enabled = dark

    app.setStyleSheet(DARK_QSS if dark else "")

    import pyqtgraph as pg
    if dark:
        pg.setConfigOptions(background="#191919", foreground="#d4d4d4")
    else:
        pg.setConfigOptions(background="w", foreground="k")
    logger.info(f"Theme applied: {'dark' if dark else 'light'}")


def apply_plot_theme(plot_widget, lanes_widget, dark: bool):
    """Re-theme already-created plot widgets (pg config only affects new ones)."""
    import pyqtgraph as pg
    bg = "#191919" if dark else "w"
    fg = "#d4d4d4" if dark else "k"
    plot_widget.setBackground(bg)
    lanes_widget.setBackground(bg)
    axes = [plot_widget.getPlotItem().getAxis(side) for side in ("left", "bottom")]
    axes += lanes_widget.bottom_axes()
    for name in list(lanes_widget._lanes.keys()):
        axes.append(lanes_widget._lanes[name]["plot"].getAxis("left"))
    pen = pg.mkPen(color=fg)
    for axis in axes:
        try:
            axis.setPen(pen)
            axis.setTextPen(pen)
        except Exception:
            pass
