"""Entry point to run CANalyzer application."""

import sys
from pathlib import Path

# Project root is on sys.path automatically when run as a script;
# keep it explicit so frozen (PyInstaller) builds resolve the same way.
sys.path.insert(0, str(Path(__file__).parent))

from src.main import main

if __name__ == "__main__":
    main()
