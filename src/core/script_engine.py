"""User script engine for CANalyzer (SCR-001) — Qt-free core.

Loads user Python scripts that register message callbacks, can send CAN
frames, and access DBC-decoded signal values. All script errors are
isolated: a crashing script is logged and auto-disabled without affecting
the host application.

Script contract (see examples/):
    def setup(api):
        @api.on_message(id=0x64, channel=0)   # filters optional
        def handler(msg, api):
            speed = msg.signals["EngineSpeed"].physical_value
            api.log(f"speed={speed}")
            api.send(0x200, bytes([...]), channel=0)
"""

import importlib.util
import logging
import sys
import traceback
from pathlib import Path
from typing import Callable, Dict, List, Optional

from .base import EventEmitter
from .message import CANMessage

logger = logging.getLogger(__name__)

_MAX_ERRORS = 10  # auto-disable a script after this many callback errors


class ScriptAPI:
    """API object passed to scripts (setup + every callback)."""

    def __init__(self, handle: "ScriptHandle", engine: "ScriptEngine"):
        self._handle = handle
        self._engine = engine

    def on_message(self, can_id: Optional[int] = None,
                   channel: Optional[int] = None,
                   name: Optional[str] = None, **kwargs) -> Callable:
        """Decorator: register a message callback with optional filters.

        Accepts `id=` as an alias for `can_id=`.
        """
        if can_id is None and "id" in kwargs:
            can_id = kwargs.pop("id")

        def decorator(func: Callable):
            self._handle.callbacks.append(
                {"func": func, "id": can_id, "channel": channel, "name": name}
            )
            return func
        return decorator

    def send(self, arbitration_id: int, data: bytes, channel: int = 0,
             extended: bool = False, fd: bool = False):
        """Queue a CAN frame for transmission via the host application."""
        msg = CANMessage(
            timestamp=0.0,  # host stamps it on send
            channel=channel,
            arbitration_id=arbitration_id,
            is_extended_id=extended,
            is_fd=fd,
            dlc=len(data),
            data=bytes(data),
        )
        self._engine.emit("send_requested", msg)

    def log(self, text: str):
        """Write a line to the script log view."""
        self._engine.emit("script_log", self._handle.name, str(text))

    @property
    def dbc(self):
        """Access to the host DBC manager (may be None)."""
        return self._engine.dbc_manager


class ScriptHandle:
    """Runtime state of one loaded script."""

    def __init__(self, name: str, path: str):
        self.name = name
        self.path = path
        self.module = None
        self.callbacks: List[dict] = []
        self.enabled = False
        self.error_count = 0
        self.last_error = ""


class ScriptEngine(EventEmitter):
    """Loads, routes and isolates user scripts.

    Events: send_requested(CANMessage), script_log(name, text),
            script_error(name, error), script_state_changed(name)
    """

    def __init__(self, dbc_manager=None):
        super().__init__()
        self.dbc_manager = dbc_manager
        self._scripts: Dict[str, ScriptHandle] = {}

    # ------------------------------------------------------------ loading

    def load_script(self, path: str) -> Optional[str]:
        """Load a script file and call its setup(api). Returns script name."""
        path_obj = Path(path)
        name = path_obj.stem
        handle = ScriptHandle(name, str(path_obj))
        api = ScriptAPI(handle, self)

        try:
            spec = importlib.util.spec_from_file_location(
                f"canalyzer_script_{name}", path_obj
            )
            module = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = module
            spec.loader.exec_module(module)
            handle.module = module

            setup = getattr(module, "setup", None)
            if callable(setup):
                setup(api)
        except Exception as e:
            handle.last_error = f"{e}\n{traceback.format_exc(limit=5)}"
            self._scripts[name] = handle  # keep visible as errored
            self.emit("script_error", name, handle.last_error)
            logger.error(f"Script load failed: {name}: {e}")
            return None

        self._scripts[name] = handle
        handle.enabled = True
        self.emit("script_log", name,
                  f"Loaded ({len(handle.callbacks)} callback(s))")
        self.emit("script_state_changed", name)
        logger.info(f"Script loaded: {name} ({len(handle.callbacks)} callbacks)")
        return name

    def unload_script(self, name: str):
        handle = self._scripts.pop(name, None)
        if handle and handle.module:
            teardown = getattr(handle.module, "teardown", None)
            if callable(teardown):
                try:
                    teardown()
                except Exception as e:
                    self.emit("script_error", name, str(e))
        sys.modules.pop(f"canalyzer_script_{name}", None)
        self.emit("script_state_changed", name)

    def set_enabled(self, name: str, enabled: bool):
        handle = self._scripts.get(name)
        if handle:
            handle.enabled = enabled
            self.emit("script_state_changed", name)

    def get_scripts(self) -> List[ScriptHandle]:
        return list(self._scripts.values())

    def get_script(self, name: str) -> Optional[ScriptHandle]:
        return self._scripts.get(name)

    # ------------------------------------------------------------- routing

    def process_message(self, msg: CANMessage):
        """Route a decoded message to matching script callbacks.

        Called on the host's message path (GUI thread in the app). Every
        callback is wrapped in try/except for error isolation.
        """
        for handle in self._scripts.values():
            if not handle.enabled:
                continue
            for cb in handle.callbacks:
                if cb["id"] is not None and msg.arbitration_id != cb["id"]:
                    continue
                if cb["channel"] is not None and msg.channel != cb["channel"]:
                    continue
                if cb["name"] is not None and msg.name != cb["name"]:
                    continue
                try:
                    cb["func"](msg, ScriptAPI(handle, self))
                except Exception as e:
                    handle.error_count += 1
                    handle.last_error = f"{e}\n{traceback.format_exc(limit=5)}"
                    self.emit("script_error", handle.name, handle.last_error)
                    if handle.error_count >= _MAX_ERRORS:
                        handle.enabled = False
                        self.emit(
                            "script_log", handle.name,
                            f"Auto-disabled after {_MAX_ERRORS} errors",
                        )
                        self.emit("script_state_changed", handle.name)
