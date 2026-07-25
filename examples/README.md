# CANalyzer User Scripts (SCR-001 / SCR-002)

User scripts are plain Python files loaded at runtime (Scripts panel →
**Load Script**). A script defines `setup(api)` which registers callbacks.
Optional module-level `teardown()` runs on unload.

## API

| Call | Description |
|---|---|
| `@api.on_message(id=..., channel=..., name=...)` | Decorator registering a callback `fn(msg, api)`. All filters optional; `id` is the CAN ID (decimal), `name` the DBC message name. |
| `api.send(arbitration_id, data, channel=0, extended=False, fd=False)` | Queue a CAN frame for transmission (requires an active connection). |
| `api.log(text)` | Append a line to the Scripts panel log view. |
| `api.dbc` | The host `DBCManager` (decode helpers, signal metadata). |

`msg` is a `CANMessage` with `timestamp`, `channel`, `arbitration_id`,
`data`, `name`, and `signals` (dict of `SignalValue` with
`physical_value`, `raw_value`, `unit`, `enum_value`, `min_value`,
`max_value`).

## Error isolation

Exceptions inside callbacks are caught and counted; after 10 errors the
script is auto-disabled. Other scripts and the host app are unaffected.

## Examples

- `speed_watch.py` — minimal demo: log high RPM, send a response frame.
- `cyberrt_speed_validation.py` — compares CAN VehicleSpeed against
  CyberRT `/drivers/chassis` speed_mps and writes CSV/JSON validation
  reports (works without CyberRT via a stub reader).

## Try it offline

```bash
python run.py
# 1. Load resources/example.dbc
# 2. Scripts panel → Load Script → examples/speed_watch.py
# 3. Ctrl+P → playback tests/demo.asc
# 4. Watch the Scripts log fill up
```
