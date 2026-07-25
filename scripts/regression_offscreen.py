#!/usr/bin/env python3
"""Offscreen regression suite for CANalyzer GUI.

Runs headless (QT_QPA_PLATFORM=offscreen) functional checks across the
Graphic view, MainWindow integration, playback, and persistence.

Usage:
    QT_QPA_PLATFORM=offscreen python scripts/regression_offscreen.py
"""

import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QSettings

CHECKS = []


def check(name):
    def deco(fn):
        CHECKS.append((name, fn))
        return fn
    return deco


# Shared state populated in main()
CTX = {}


@check("demo log decodes fully against example.dbc")
def _(mw, gv, msgs, dbc):
    decoded = sum(1 for m in msgs if dbc.decode_message(m.arbitration_id, m.data))
    assert decoded == len(msgs), f"{decoded}/{len(msgs)}"


@check("signal add with DBC metadata (unit/discrete/enum)")
def _(mw, gv, msgs, dbc):
    kw = mw._signal_plot_kwargs("VehicleSpeed", "GearPosition")
    assert kw["is_discrete"] and kw["enum_labels"][3] == "D"
    kw = mw._signal_plot_kwargs("EngineStatus", "OilPressure")
    assert kw["unit"] == "bar" and kw["is_discrete"] is False


@check("batch ingestion + running stats + step mode")
def _(mw, gv, msgs, dbc):
    p = gv._plots["EngineStatus.EngineSpeed"]
    assert len(p.timestamps) > 500
    assert 300 < p.run_min < 900 and 4000 < p.run_max < 6000
    g = gv._plots["VehicleSpeed.GearPosition"]
    assert g.run_max == 10.0  # enum physical values flow through
    assert g.plot_data_item.opts.get("stepMode") == "right"


@check("lanes mode: curves, X link, Y ranges from DBC")
def _(mw, gv, msgs, dbc):
    gv._lanes_btn.setChecked(True)
    try:
        for _ in range(3):
            gv._update_plot()
            CTX["app"].processEvents()
        assert gv._lanes_active
        for name in gv.get_plotted_signals():
            assert gv._plots[name].lane_curve is not None
        assert gv._plots["VehicleSpeed.GearPosition"]._lane_y_applied == (0.0, 15.0)
    finally:
        gv._lanes_btn.setChecked(False)


@check("fit-all keeps full data visible (no window clipping)")
def _(mw, gv, msgs, dbc):
    gv._on_fit_all()
    for _ in range(3):
        gv._update_plot()
        CTX["app"].processEvents()
    p = gv._plots["EngineStatus.EngineSpeed"]
    xdata = p.plot_data_item.xData
    assert xdata is not None and xdata.min() < 5.0 and xdata.max() > 55.0
    gv._follow_btn.setChecked(True)


@check("measurement cursors: dt/dy readout + lanes mirror")
def _(mw, gv, msgs, dbc):
    gv._measure_btn.setChecked(True)
    gv._measure.set_positions(10.0, 20.0)
    gv._on_measure_changed()
    txt = gv._readout_label.text()
    assert "10.000 s" in txt and "EngineSpeed Δ" in txt, txt
    gv._measure_btn.setChecked(False)
    assert gv._readout_label.text() == ""


@check("trace filter: hex ID and name")
def _(mw, gv, msgs, dbc):
    tv = mw._trace_view
    tv.add_messages(msgs[:50])
    tv._on_filter_text_changed("0x064")
    n = tv._proxy.rowCount()
    assert 0 < n < 50
    tv._on_filter_text_changed("vehiclespeed")
    assert 0 < tv._proxy.rowCount() < 50
    tv._on_filter_text_changed("")
    tv.clear()


@check("playback overlay: shadows over live, pure playback on main")
def _(mw, gv, msgs, dbc):
    import copy
    es = gv._plots["EngineStatus.EngineSpeed"]
    gv.clear_data()  # reset time base so the epoch live session re-bases
    live = []
    for m in msgs[:400]:
        lm = copy.copy(m)
        lm.timestamp = 1_783_000_000.0 + m.timestamp
        lm.absolute_timestamp = None
        live.append(lm)
    gv.process_messages(live, source="live")
    n_live = len(es.timestamps)
    assert n_live > 0 and gv._epoch_base == 1_783_000_000.0

    gv.begin_playback_overlay()
    gv.process_messages(msgs, source="playback")
    assert len(es.pb_timestamps) > 400
    assert es.shadow_curve is not None and es.lane_shadow is not None
    assert len(es.timestamps) == n_live  # live untouched

    gv.end_playback_overlay()
    gv.clear_data()
    gv.process_messages(msgs, source="playback")
    assert len(es.timestamps) > 500 and len(es.pb_timestamps) == 0


@check("playback timestamp normalization + timeline extent")
def _(mw, gv, msgs, dbc):
    from src.core.log_manager import LogManager
    lm = LogManager()
    assert lm.start_playback(str(PROJECT_ROOT / "tests" / "demo.asc"))
    time.sleep(0.3)
    batch = lm.get_playback_batch(100)
    lm.stop_playback()
    assert batch and batch[0].timestamp < 1.0

    lm2 = LogManager()
    assert lm2.start_playback(str(PROJECT_ROOT / "tests" / "test.asc"))
    time.sleep(0.2)
    b2 = lm2.get_playback_batch(10)
    lm2.stop_playback()
    assert b2[0].timestamp == 0.0 and b2[0].absolute_timestamp > 1e9


@check("curve performance opts applied")
def _(mw, gv, msgs, dbc):
    p = gv._plots["EngineStatus.EngineSpeed"]
    assert p.plot_data_item.opts.get("clipToView") is True
    assert p.plot_data_item.opts.get("autoDownsample") is True
    assert p.lane_curve.opts.get("clipToView") is True


@check("config persistence round-trip incl. lazy DBC restore")
def _(mw, gv, msgs, dbc):
    import json
    gv._window_spin.setValue(30)
    mw._save_settings()
    cfg = json.loads(QSettings("CANalyzer", "CANalyzer").value("graphic/config"))
    assert cfg["window"] == 30.0
    assert any(s["name"] == "EngineStatus.EngineSpeed" for s in cfg["signals"])
    gv._window_spin.setValue(10)

    # Simulate restore path: pending signals resolve when DBC present
    mw._pending_plot_signals = [{"name": "BatteryStatus.SOC", "unit": "%",
                                 "color": "#ff0000", "visible": True}]
    mw._restore_plot_signals()
    assert "BatteryStatus.SOC" in gv.get_plotted_signals()
    gv.remove_signal("BatteryStatus.SOC")


def main():
    app = QApplication([])
    app.setOrganizationName("CANalyzer")
    app.setApplicationName("CANalyzer")
    CTX["app"] = app
    QSettings("CANalyzer", "CANalyzer").setValue("graphic/config", "")

    from src.gui.theme import apply_theme
    apply_theme(app, True)

    from src.gui.main_window import MainWindow
    from src.core.log_manager import ASCReader
    from src.core.dbc_manager import DBCManager

    dbc = DBCManager()
    dbc.load_database(str(PROJECT_ROOT / "resources" / "example.dbc"))
    msgs = ASCReader.read(str(PROJECT_ROOT / "tests" / "demo.asc"))
    base = msgs[0].timestamp
    for m in msgs:
        m.absolute_timestamp = m.timestamp
        m.timestamp -= base

    mw = MainWindow()
    mw._dbc_manager.load_database(str(PROJECT_ROOT / "resources" / "example.dbc"))
    mw.show()
    gv = mw._graphic_view
    for msg_name, sig in [("EngineStatus", "EngineSpeed"),
                          ("VehicleSpeed", "GearPosition")]:
        gv.add_signal(**mw._signal_plot_kwargs(msg_name, sig))
    for m in msgs:
        m.signals = dbc.decode_message(m.arbitration_id, m.data)
        m.dbc_message = dbc.get_message_by_id(m.arbitration_id)
    gv.process_messages(msgs)

    failures = 0
    for name, fn in CHECKS:
        try:
            fn(mw, gv, msgs, dbc)
            print(f"  PASS  {name}")
        except Exception as e:
            failures += 1
            print(f"  FAIL  {name}: {e}")

    print(f"\n{len(CHECKS) - failures}/{len(CHECKS)} checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
