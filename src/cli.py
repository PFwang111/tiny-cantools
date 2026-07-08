"""CLI entry point for CANalyzer - supports record, playback, daemon, and extract modes.

No GUI dependency. Pure CLI operation for embedded/headless deployment.
Usage:
    python -m src --mode record --config config.json
    python -m src --mode playback --file data.asc --speed 1.0
    python -m src --mode daemon --config /etc/canrecorder/config.json
    python -m src --mode extract --dbc signals.dbc --log data.asc --signals RPM,Speed --output out.csv
"""

import argparse
import logging
import signal
import sys
import threading
import time
from pathlib import Path

from .config import AppConfig
from .core.can_core import CANCore
from .core.dbc_manager import DBCManager
from .core.log_manager import LogManager, ASCReader
from .core.message import CANMessage
from .core.signal_extractor import SignalExtractor, ExtractConfig

logger = logging.getLogger(__name__)


class CLICANRecorder:
    """CLI CAN recorder - headless recording mode."""

    def __init__(self, config: AppConfig):
        self.config = config
        self.cores: list = []
        self.log_manager = LogManager()
        self._running = False
        self._stop_event = threading.Event()

    def run(self):
        """Run the recorder."""
        self._running = True

        # Setup logging directory
        output_dir = Path(self.config.output.directory)
        output_dir.mkdir(parents=True, exist_ok=True)

        # Connect to all channels
        for ch in self.config.channels:
            core = CANCore()
            core.on('message_received', self._on_message)
            core.on('error_occurred', lambda e: logger.error(f"[{ch.name}] {e}"))

            success = core.connect(
                interface=ch.interface,
                channel=ch.name,
                bitrate=ch.bitrate,
                fd=ch.fd,
                data_bitrate=ch.data_bitrate
            )
            if not success:
                logger.error(f"Failed to connect to {ch.name}")
                continue
            self.cores.append(core)
            logger.info(f"Connected to {ch.name} ({ch.interface}) @ {ch.bitrate}bps")

        if not self.cores:
            logger.error("No channels connected, exiting")
            return 1

        # Start recording
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        filepath = output_dir / f"{self.config.output.file_prefix}_{timestamp}.asc"
        self.log_manager.start_recording(str(filepath))
        logger.info(f"Recording to: {filepath}")

        # Log status periodically
        try:
            while self._running and not self._stop_event.is_set():
                total_rx = sum(c.rx_count for c in self.cores)
                logger.info(f"Recording... RX: {total_rx} frames")
                self._stop_event.wait(5.0)
        except KeyboardInterrupt:
            logger.info("Interrupted by user")
        finally:
            self.stop()

        return 0

    def _on_message(self, msg: CANMessage):
        """Handle received message."""
        self.log_manager.write_message(msg)

    def stop(self):
        """Stop recording."""
        self._running = False
        self._stop_event.set()
        self.log_manager.stop_recording()
        for core in self.cores:
            core.disconnect()
        logger.info("Recording stopped")


class CLICANPlayback:
    """CLI CAN playback - headless playback mode."""

    def __init__(self, config: AppConfig):
        self.config = config
        self.log_manager = LogManager()

    def run(self):
        """Run playback."""
        filepath = self.config.playback_file
        if not Path(filepath).exists():
            logger.error(f"Playback file not found: {filepath}")
            return 1

        # Connect to first channel for playback
        ch = self.config.channels[0]
        core = CANCore()
        success = core.connect(
            interface=ch.interface,
            channel=ch.name,
            bitrate=ch.bitrate
        )
        if not success:
            logger.error(f"Failed to connect to {ch.name}")
            return 1

        # Send playback messages
        messages = ASCReader.read(filepath)
        logger.info(f"Loaded {len(messages)} messages from {filepath}")

        if not messages:
            logger.warning("No messages to playback")
            core.disconnect()
            return 0

        speed = self.config.playback_speed
        start_time = time.perf_counter()
        first_msg_time = messages[0].timestamp
        total = len(messages)

        for i, msg in enumerate(messages):
            target_time = (msg.timestamp - first_msg_time) / speed
            elapsed = time.perf_counter() - start_time

            if target_time > elapsed:
                time.sleep(target_time - elapsed)

            core.send_message(msg)

            if (i + 1) % 100 == 0 or i == total - 1:
                progress = (i + 1) / total * 100
                logger.info(f"Playback progress: {progress:.1f}% ({i+1}/{total})")

        core.disconnect()
        logger.info("Playback finished")
        return 0


class CLICANDaemon:
    """CLI CAN daemon - background recording service."""

    def __init__(self, config: AppConfig):
        self.config = config
        self.recorder = CLICANRecorder(config)

    def run(self):
        """Run daemon mode."""
        logger.info("Starting daemon mode...")

        # Setup signal handlers
        def signal_handler(signum, frame):
            logger.info(f"Received signal {signum}, shutting down...")
            self.recorder.stop()

        signal.signal(signal.SIGTERM, signal_handler)
        signal.signal(signal.SIGINT, signal_handler)

        # Run recorder
        return self.recorder.run()


class CLISignalExtractor:
    """CLI signal extraction - extract DBC signals from log to CSV."""

    def __init__(self, config: ExtractConfig):
        self.config = config
        self.extractor = SignalExtractor()

    def _progress_callback(self, progress: float, msg_count: int, row_count: int):
        """Print progress to console."""
        bar_len = 40
        filled = int(bar_len * progress / 100)
        bar = '=' * filled + '-' * (bar_len - filled)
        sys.stdout.write(f'\r[{bar}] {progress:.1f}% | Messages: {msg_count} | Rows: {row_count}')
        sys.stdout.flush()

    def run(self):
        """Run signal extraction."""
        logger.info(f"Starting signal extraction...")
        logger.info(f"  DBC: {self.config.dbc_path}")
        logger.info(f"  Log: {self.config.log_path}")
        logger.info(f"  Output: {self.config.output_path}")
        logger.info(f"  Signals: {self.config.signals if not self.config.all_signals else 'ALL'}")

        # Validate
        errors = self.config.validate()
        if errors:
            for err in errors:
                logger.error(f"Validation error: {err}")
            return 1

        # Run extraction
        result = self.extractor.extract(self.config, self._progress_callback)

        # Print final newline after progress bar
        sys.stdout.write('\n')
        sys.stdout.flush()

        if result['success']:
            logger.info(f"Extraction complete!")
            logger.info(f"  Rows written: {result['rows_written']}")
            logger.info(f"  Messages processed: {result['messages_processed']}")
            logger.info(f"  Unique signals found: {result['signals_found']}")
            logger.info(f"  Output: {result['output_path']}")
            return 0
        else:
            logger.error("Extraction failed!")
            for err in result['errors']:
                logger.error(f"  Error: {err}")
            return 1


def _build_extract_parser(subparsers):
    """Build the extract subcommand parser."""
    extract_parser = subparsers.add_parser(
        'extract',
        help='Extract DBC signals from CAN log to CSV',
        description='Extract decoded signal values from ASC/BLF log files using a DBC database.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Extract specific signals
  python -m src extract --dbc signals.dbc --log data.asc --signals RPM,Speed --output out.csv

  # Extract all signals from DBC
  python -m src extract --dbc signals.dbc --log data.blf --all --output out.csv

  # Relative timestamps, custom delimiter
  python -m src extract --dbc signals.dbc --log data.asc --all --output out.csv --relative --delimiter ';'

  # Preview available signals in DBC
  python -m src extract --dbc signals.dbc --preview-signals
        """
    )
    extract_parser.add_argument('--dbc', required=True, help='Path to DBC file')
    extract_parser.add_argument('--log', '-l', help='Path to CAN log file (ASC or BLF)')
    extract_parser.add_argument('--output', '-o', help='Output CSV file path')
    extract_parser.add_argument(
        '--signals', '-s',
        help='Comma-separated signal names to extract (e.g., "Message.Signal1,Message.Signal2")'
    )
    extract_parser.add_argument(
        '--all', action='store_true', dest='all_signals',
        help='Extract all signals from DBC (ignore --signals)'
    )
    extract_parser.add_argument(
        '--relative', action='store_true',
        help='Use relative timestamps (first message = 0)'
    )
    extract_parser.add_argument(
        '--delimiter', default=',',
        help='CSV delimiter (default: comma)'
    )
    extract_parser.add_argument(
        '--no-raw', action='store_true',
        help='Exclude raw value column'
    )
    extract_parser.add_argument(
        '--no-physical', action='store_true',
        help='Exclude physical value column'
    )
    extract_parser.add_argument(
        '--no-unit', action='store_true',
        help='Exclude unit column'
    )
    extract_parser.add_argument(
        '--no-enum', action='store_true',
        help='Exclude enum value column'
    )
    extract_parser.add_argument(
        '--include-message', action='store_true',
        help='Include message name column'
    )
    extract_parser.add_argument(
        '--include-can-id', action='store_true',
        help='Include CAN ID column'
    )
    extract_parser.add_argument(
        '--decimals', type=int, default=6,
        help='Decimal places for float values (default: 6)'
    )
    extract_parser.add_argument(
        '--preview-signals', action='store_true',
        help='Preview all signals in DBC and exit'
    )
    extract_parser.add_argument(
        '--preview-log', action='store_true',
        help='Preview decoded messages from log and exit'
    )
    return extract_parser


def _run_extract_command(args) -> int:
    """Execute the extract subcommand."""
    extractor = SignalExtractor()

    # Preview signals mode
    if args.preview_signals:
        signals = extractor.preview_signals(args.dbc)
        if not signals:
            logger.error(f"Failed to load DBC or no signals found: {args.dbc}")
            return 1

        print(f"\nSignals in DBC: {args.dbc}")
        print(f"{'Full Name':<40} {'Unit':<10} {'Start':<6} {'Len':<5} {'Factor':<12} {'Offset':<10}")
        print("-" * 90)
        for sig in signals:
            print(f"{sig['full_name']:<40} {sig['unit']:<10} {sig['start_bit']:<6} "
                  f"{sig['length']:<5} {sig['factor']:<12} {sig['offset']:<10}")
        print(f"\nTotal: {len(signals)} signals\n")
        return 0

    # Preview log mode
    if args.preview_log:
        if not args.log:
            logger.error("--log is required for --preview-log")
            return 1
        previews = extractor.preview_log(args.log, args.dbc, max_messages=20)
        if not previews:
            logger.error("Failed to preview log or no decodable messages found")
            return 1

        print(f"\nPreview of decoded messages from: {args.log}")
        for p in previews:
            print(f"\n[{p['timestamp']:.6f}] {p['can_id']} {p['message_name']}")
            for sig_name, val in p['signals'].items():
                print(f"  {sig_name}: {val}")
        print()
        return 0

    # Build extract config
    signals = []
    if args.signals:
        signals = [s.strip() for s in args.signals.split(',')]

    config = ExtractConfig(
        dbc_path=args.dbc,
        log_path=args.log,
        output_path=args.output,
        signals=signals,
        all_signals=args.all_signals,
        include_raw=not args.no_raw,
        include_physical=not args.no_physical,
        include_unit=not args.no_unit,
        include_enum=not args.no_enum,
        include_message_name=args.include_message,
        include_can_id=args.include_can_id,
        time_format='relative' if args.relative else 'absolute',
        delimiter=args.delimiter,
        decimal_places=args.decimals
    )

    cli_extractor = CLISignalExtractor(config)
    return cli_extractor.run()


def main():
    """CLI main entry point."""
    parser = argparse.ArgumentParser(
        description="CANalyzer - CAN Recorder & Simulator (CLI)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Record mode with config file
  python -m src --mode record --config config.json

  # Playback mode
  python -m src --mode playback --file data.asc --speed 1.0

  # Daemon mode
  python -m src --mode daemon --config /etc/canrecorder/config.json

  # Extract signals (subcommand style)
  python -m src extract --dbc signals.dbc --log data.asc --signals RPM,Speed --output out.csv

  # Extract all signals
  python -m src extract --dbc signals.dbc --log data.blf --all --output out.csv

  # Quick record (single channel)
  python -m src --mode record --interface socketcan --channel can0 --output /tmp/logs
        """
    )
    parser.add_argument('--mode', choices=['gui', 'record', 'playback', 'daemon', 'extract'],
                        default='gui', help='Operation mode (default: gui)')
    parser.add_argument('--config', '-c', help='Path to JSON config file')
    parser.add_argument('--interface', '-i', default='socketcan',
                        help='CAN interface type')
    parser.add_argument('--channel', default='can0', help='CAN channel name')
    parser.add_argument('--bitrate', type=int, default=500000, help='CAN bitrate')
    parser.add_argument('--output', '-o', default='/tmp/canlogs', help='Output directory')
    parser.add_argument('--file', '-f', help='Playback file path')
    parser.add_argument('--speed', type=float, default=1.0, help='Playback speed')
    parser.add_argument('--log-level', default='INFO',
                        choices=['DEBUG', 'INFO', 'WARNING', 'ERROR'],
                        help='Logging level')

    # Extract mode arguments (also used as subcommand)
    parser.add_argument('--dbc', help='Path to DBC file (extract mode)')
    parser.add_argument('--log', '-l', help='Path to CAN log file (extract mode)')
    parser.add_argument('--signals', '-s',
                        help='Comma-separated signal names (extract mode)')
    parser.add_argument('--all', action='store_true', dest='all_signals',
                        help='Extract all signals (extract mode)')
    parser.add_argument('--relative', action='store_true',
                        help='Use relative timestamps (extract mode)')
    parser.add_argument('--delimiter', default=',',
                        help='CSV delimiter (extract mode)')
    parser.add_argument('--no-raw', action='store_true',
                        help='Exclude raw value (extract mode)')
    parser.add_argument('--no-physical', action='store_true',
                        help='Exclude physical value (extract mode)')
    parser.add_argument('--no-unit', action='store_true',
                        help='Exclude unit column (extract mode)')
    parser.add_argument('--no-enum', action='store_true',
                        help='Exclude enum column (extract mode)')
    parser.add_argument('--include-message', action='store_true',
                        help='Include message name (extract mode)')
    parser.add_argument('--include-can-id', action='store_true',
                        help='Include CAN ID (extract mode)')
    parser.add_argument('--decimals', type=int, default=6,
                        help='Decimal places (extract mode)')
    parser.add_argument('--preview-signals', action='store_true',
                        help='Preview signals in DBC (extract mode)')
    parser.add_argument('--preview-log', action='store_true',
                        help='Preview log decoding (extract mode)')

    args = parser.parse_args()

    # Setup logging
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        handlers=[logging.StreamHandler(sys.stdout)]
    )

    # Extract mode can be invoked via --mode extract or via subcommand
    # Check if this is a subcommand invocation
    if len(sys.argv) > 1 and sys.argv[1] == 'extract':
        # Subcommand style: python -m src extract ...
        # Re-parse with subparsers
        sub_parser = argparse.ArgumentParser(
            description="CANalyzer - CAN Recorder & Simulator",
            prog="python -m src"
        )
        subparsers = sub_parser.add_subparsers(dest='subcommand')
        _build_extract_parser(subparsers)
        sub_args = sub_parser.parse_args(sys.argv[2:])
        sub_args.mode = 'extract'
        return _run_extract_command(sub_args)

    # Standard mode-based routing
    if args.mode == 'extract':
        return _run_extract_command(args)

    # Load or build config for non-extract modes
    if args.config:
        config = AppConfig.from_file(args.config)
    else:
        config = AppConfig(mode=args.mode)
        if args.mode in ('record', 'daemon'):
            config.channels[0].interface = args.interface
            config.channels[0].name = args.channel
            config.channels[0].bitrate = args.bitrate
            config.output.directory = args.output
        elif args.mode == 'playback':
            config.playback_file = args.file or ''
            config.playback_speed = args.speed
            config.channels[0].interface = args.interface
            config.channels[0].name = args.channel
            config.channels[0].bitrate = args.bitrate

    # Validate config
    errors = config.validate()
    if errors:
        for err in errors:
            logger.error(f"Config error: {err}")
        return 1

    # Route to mode handler
    if args.mode == 'gui':
        # Import GUI only when needed (lazy import)
        from .main import main as gui_main
        return gui_main()
    elif args.mode == 'record':
        recorder = CLICANRecorder(config)
        return recorder.run()
    elif args.mode == 'playback':
        playback = CLICANPlayback(config)
        return playback.run()
    elif args.mode == 'daemon':
        daemon = CLICANDaemon(config)
        return daemon.run()

    return 0


if __name__ == '__main__':
    sys.exit(main())

