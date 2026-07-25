#!/usr/bin/env python3
"""CyberRT speed validation example for the CANalyzer script engine (SCR-002).

Compares the CAN VehicleSpeed signal against Apollo CyberRT chassis
speed_mps. Pure-script implementation: if the CyberRT Python bindings are
unavailable, a deterministic stub reader simulates chassis data so the
report pipeline can be exercised anywhere.

Load it in the Scripts panel (or ScriptEngine.load_script). Results are
written to cyberrt_speed_report.csv / .json on teardown (or every 200
comparisons).
"""

import json
import math
import time

REPORT_CSV = "cyberrt_speed_report.csv"
REPORT_JSON = "cyberrt_speed_report.json"
TOLERANCE_MPS = 0.1
KMH_TO_MPS = 1.0 / 3.6

# --------------------------------------------------------------------------
# CyberRT reader with stub fallback (no native integration required)
# --------------------------------------------------------------------------

class _StubChassisReader:
    """Simulates /drivers/chassis by echoing the CAN speed with lag/noise."""

    def __init__(self):
        self._t = 0

    def read_speed_mps(self, can_kmh: float) -> float:
        self._t += 1
        return can_kmh * KMH_TO_MPS + 0.02 * math.sin(self._t / 10.0)


class _CyberChassisReader:
    """Real CyberRT reader (only used when cyber bindings are present)."""

    def __init__(self):
        from cyber.python.cyber_py3 import cyber, chassis_pb2  # noqa: F401
        self._cyber = cyber
        self._chassis_pb2 = chassis_pb2
        self._latest = None
        cyber.init()
        self._node = cyber.Node("canalyzer_speed_validator")
        self._node.create_reader(
            "/drivers/chassis", chassis_pb2.Chassis, self._on_chassis
        )

    def _on_chassis(self, msg):
        self._latest = msg

    def read_speed_mps(self, can_kmh: float):
        if self._latest is None:
            return None
        return self._latest.speed_mps


def _make_reader(api):
    try:
        return _CyberChassisReader(), "cyberrt"
    except Exception as e:
        api.log(f"CyberRT unavailable ({type(e).__name__}), using stub reader")
        return _StubChassisReader(), "stub"


# --------------------------------------------------------------------------
# Script entry point
# --------------------------------------------------------------------------

def setup(api):
    state = {
        "reader": None,
        "mode": None,
        "results": [],   # (timestamp, can_kmh, expected_mps, actual_mps, diff, ok)
        "checked": 0,
        "passed": 0,
    }
    state["reader"], state["mode"] = _make_reader(api)
    api.log(f"Speed validation started (mode={state['mode']})")

    def flush_report():
        if not state["results"]:
            return
        with open(REPORT_CSV, "w", encoding="utf-8") as f:
            f.write("timestamp,can_kmh,expected_mps,actual_mps,diff_mps,result\n")
            for ts, kmh, exp, act, diff, ok in state["results"]:
                actual = f"{act:.4f}" if act is not None else ""
                f.write(f"{ts:.3f},{kmh:.3f},{exp:.4f},{actual},{diff:.4f},"
                        f"{'PASS' if ok else 'FAIL'}\n")
        summary = {
            "mode": state["mode"],
            "checked": state["checked"],
            "passed": state["passed"],
            "pass_rate": (state["passed"] / state["checked"]
                          if state["checked"] else 0.0),
            "tolerance_mps": TOLERANCE_MPS,
            "generated_at": time.time(),
        }
        with open(REPORT_JSON, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2)
        api.log(f"Report: {state['passed']}/{state['checked']} PASS "
                f"-> {REPORT_CSV}, {REPORT_JSON}")

    @api.on_message(id=200)  # VehicleSpeed
    def on_speed(msg, api):
        can_kmh = msg.signals["Speed"].physical_value
        expected = can_kmh * KMH_TO_MPS
        actual = state["reader"].read_speed_mps(can_kmh)

        state["checked"] += 1
        if actual is None:
            state["results"].append(
                (msg.timestamp, can_kmh, expected, None, float("nan"), False)
            )
            return

        diff = abs(expected - actual)
        ok = diff < TOLERANCE_MPS
        if ok:
            state["passed"] += 1
        state["results"].append(
            (msg.timestamp, can_kmh, expected, actual, diff, ok)
        )

        if state["checked"] % 50 == 0:
            api.log(f"[{state['mode']}] checked={state['checked']} "
                    f"pass={state['passed']} "
                    f"({100.0 * state['passed'] / state['checked']:.0f}%)")
        if state["checked"] % 200 == 0:
            flush_report()

    def teardown():
        flush_report()

    # ScriptEngine calls module-level teardown() on unload; expose via globals
    globals()["teardown"] = teardown
