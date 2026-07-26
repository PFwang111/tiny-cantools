# PyInstaller spec for CANalyzer (Windows / Linux)
#
# Build (run from project root):
#   pyinstaller packaging/canalyzer.spec --distpath dist --workpath build --clean
#
# Output:
#   dist/CANalyzer/          onedir bundle (recommended)
#   dist/CANalyzer.exe|CANalyzer  (when ONE_FILE=True env is set)

import os

ONE_FILE = os.environ.get("ONE_FILE", "0") == "1"

# Project root (this spec lives in packaging/)
ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

block_cipher = None


def _d(*parts):
    return os.path.join(ROOT, *parts)


# Data files bundled next to the executable
# (target paths are relative to the bundle root: _internal/ in onedir,
# the temp dir in onefile — see src resource resolution note in PACKAGING.md)
datas = [
    (_d("resources"), "resources"),
    (_d("examples"), "examples"),
    # ready-to-run demo log for offline evaluation
    (_d("tests", "demo.asc"), "resources"),
]

hiddenimports = [
    # python-can backends loaded dynamically by name
    "can.interfaces.socketcan",
    "can.interfaces.virtual",
    "can.interfaces.slcan",
    "can.interfaces.serial",
    "can.interfaces.pcan",
    "can.interfaces.kvaser",
    # cantools submodules
    "cantools.database",
    "cantools.database.can",
    "cantools.database.diagnostics",
    "cantools.j1939",
    # pyqtgraph pieces sometimes missed by static analysis
    "pyqtgraph.exporters",
    "pyqtgraph.ThreadsafeTimer",
]

a = Analysis(
    [_d("run.py")],
    pathex=[ROOT],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # slim the bundle: unused Qt bindings and heavy optional deps
        "PyQt5", "PyQt6", "PySide2",
        "matplotlib", "pandas", "scipy", "IPython", "jupyter",
        "tkinter", "PIL", "cv2",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

if ONE_FILE:
    exe = EXE(
        pyz, a.scripts, a.binaries, a.zipfiles, a.datas, [],
        name="CANalyzer",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=False,          # GUI app; set True for a debug console
        disable_windowed_traceback=False,
        icon=None,
    )
else:
    exe = EXE(
        pyz, a.scripts, [],
        name="CANalyzer",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=False,          # GUI app; set True for a debug console
        disable_windowed_traceback=False,
        icon=None,
        exclude_binaries=True,
    )
    coll = COLLECT(
        exe, a.binaries, a.zipfiles, a.datas,
        strip=False,
        upx=False,
        name="CANalyzer",
    )
