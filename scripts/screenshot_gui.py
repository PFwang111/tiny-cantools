#!/usr/bin/env python3
"""Render the CANalyzer GUI offscreen and save PNG screenshots for review.

Simulates a full working session (DBC loaded, demo log ingested, signals
plotted) without needing realtime playback, then grabs widgets to PNG.

Usage:
    python scripts/screenshot_gui.py [outdir]
"""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt

from src.gui.main_window import MainWindow
from src.core.log_manager import ASCReader


def load_demo_messages():
    msgs = ASCReader.read(str(PROJECT_ROOT / "tests" / "demo.asc"))
    base = msgs[0].timestamp
    for m in msgs:
        m.absolute_timestamp = m.timestamp
        m.timestamp -= base
    return msgs


def main():
    outdir = Path(sys.argv[1]) if len(sys.argv) > 1 else PROJECT_ROOT / "screenshots"
    outdir.mkdir(exist_ok=True)

    app = QApplication([])

    mw = MainWindow()
    mw.resize(1440, 900)
    mw.show()
    app.processEvents()

    # Load DBC
    mw._dbc_manager.load_database(str(PROJECT_ROOT / "resources" / "example.dbc"))

    # Add a representative set of signals (continuous + discrete + enum)
    for msg, sig in [
        ("EngineStatus", "EngineSpeed"),
        ("EngineStatus", "EngineTemp"),
        ("VehicleSpeed", "Speed"),
        ("VehicleSpeed", "GearPosition"),
        ("BatteryStatus", "SOC"),
        ("DoorStatus", "Trunk"),
    ]:
        mw._graphic_view.add_signal(**mw._signal_plot_kwargs(msg, sig))

    # Ingest the full 60 s demo log through the normal batch path
    msgs = load_demo_messages()
    for m in msgs:
        mw._prepare_message(m)
    mw._graphic_view.process_messages(msgs)
    mw._trace_view.add_messages(msgs)

    # Let timers fire a few cycles so the plot actually renders
    for _ in range(10):
        mw._graphic_view._update_plot()
        app.processEvents()

    mw.grab().save(str(outdir / "01_main_follow.png"))
    print(f"saved {outdir / '01_main_follow.png'}")

    # Fit-all view (whole 60 s)
    mw._graphic_view._on_fit_all()
    for _ in range(3):
        mw._graphic_view._update_plot()
        app.processEvents()
    mw.grab().save(str(outdir / "02_fit_all.png"))
    print(f"saved {outdir / '02_fit_all.png'}")

    # Absolute time base
    mw._graphic_view._timebase_combo.setCurrentText("Absolute")
    for _ in range(3):
        mw._graphic_view._update_plot()
        app.processEvents()
    mw.grab().save(str(outdir / "03_absolute_time.png"))
    print(f"saved {outdir / '03_absolute_time.png'}")

    # Trace filter applied
    mw._graphic_view._timebase_combo.setCurrentText("Relative")
    mw._trace_view._filter_edit.setText("0x0C8")
    app.processEvents()
    mw.grab().save(str(outdir / "04_trace_filter.png"))
    print(f"saved {outdir / '04_trace_filter.png'}")
    mw._trace_view._filter_edit.setText("")

    # GraphicView alone, large, for detail inspection
    gv = mw._graphic_view
    gv.resize(1200, 600)
    for _ in range(3):
        gv._update_plot()
        app.processEvents()
    gv.grab().save(str(outdir / "05_graphic_detail.png"))
    print(f"saved {outdir / '05_graphic_detail.png'}")

    # Lanes mode (CANoe-style stacked lanes)
    gv._lanes_btn.setChecked(True)
    gv.resize(1200, 700)
    for _ in range(5):
        gv._update_plot()
        app.processEvents()
    gv.grab().save(str(outdir / "06_lanes.png"))
    print(f"saved {outdir / '06_lanes.png'}")

    # Back to overlay for the main window shot
    gv._lanes_btn.setChecked(False)
    mw.grab().save(str(outdir / "07_main_final.png"))
    print(f"saved {outdir / '07_main_final.png'}")

    print("DONE")
    return 0


if __name__ == "__main__":
    sys.exit(main())
