"""Main entry point for CANalyzer package.

Supports both GUI and CLI modes:
  - GUI mode:     python -m src
  - CLI record:   python -m src --mode record --config config.json
  - CLI playback: python -m src --mode playback --file data.asc
  - Daemon mode:  python -m src --mode daemon --config config.json
"""

import sys


def main():
    """Main entry point - routes to GUI or CLI based on arguments."""
    # Check if CLI mode is requested
    cli_modes = ('record', 'playback', 'daemon')
    is_cli = any(arg.startswith('--mode') for arg in sys.argv)
    if is_cli:
        for i, arg in enumerate(sys.argv):
            if arg == '--mode' and i + 1 < len(sys.argv) and sys.argv[i + 1] in cli_modes:
                is_cli = True
                break

    if is_cli:
        # CLI mode - no PySide6 dependency
        from .cli import main as cli_main
        return cli_main()
    else:
        # GUI mode
        from .main import main as gui_main
        return gui_main()


if __name__ == "__main__":
    sys.exit(main())
