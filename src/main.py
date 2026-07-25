"""Main entry point for CANalyzer application."""

import sys
import logging
from pathlib import Path

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont

from .gui.main_window import MainWindow


def setup_logging():
    """Setup application logging."""
    log_dir = Path(__file__).parent.parent.parent / "logs"
    log_dir.mkdir(exist_ok=True)

    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(log_dir / "canalyzer.log", encoding='utf-8')
        ]
    )


def main():
    """Main application entry point."""
    setup_logging()
    logger = logging.getLogger(__name__)
    logger.info("Starting CANalyzer...")

    # Enable High DPI scaling
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    app = QApplication(sys.argv)
    app.setApplicationName("CANalyzer")
    app.setApplicationVersion("0.1.0")
    app.setOrganizationName("CANalyzer")

    # PyQtGraph startup config (must run before plot widgets are created).
    # OpenGL is opt-in via View menu (requires restart); off by default
    # because of driver-specific rendering artifacts.
    import pyqtgraph as pg
    from PySide6.QtCore import QSettings
    settings = QSettings()
    use_opengl = settings.value("graphic/useOpenGL", False, type=bool)
    pg.setConfigOptions(antialias=True, useOpenGL=use_opengl)
    if use_opengl:
        logger.info("PyQtGraph OpenGL acceleration enabled")

    # Theme (dark by default) — sets stylesheet + pyqtgraph colors before
    # any widgets are created.
    from .gui.theme import apply_theme
    apply_theme(app, settings.value("ui/darkTheme", True, type=bool))

    # Set default font
    font = QFont("Segoe UI", 9)
    app.setFont(font)

    window = MainWindow()
    window.show()

    logger.info("CANalyzer started successfully")
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
