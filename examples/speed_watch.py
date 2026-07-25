#!/usr/bin/env python3
"""Minimal script-engine demo: watch engine speed, log high RPM, respond.

Load via the Scripts panel. Any message with EngineSpeed > 4000 rpm is
logged and answered with a demo frame on ID 0x200.
"""


def setup(api):
    @api.on_message(id=100)  # EngineStatus
    def engine_handler(msg, api):
        speed = msg.signals["EngineSpeed"].physical_value
        if speed > 4000:
            api.log(f"High RPM: {speed:.0f}")
            api.send(0x200, bytes([0x01, 0x02, 0x03, 0x04]))

    @api.on_message(name="BatteryStatus")
    def battery_handler(msg, api):
        api.log(f"SOC={msg.signals['SOC'].physical_value}")
