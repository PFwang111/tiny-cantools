"""CLI entry point for CANalyzer - supports record, playback, daemon modes.

No GUI dependency. Pure CLI operation for embedded/headless deployment.
Usage:
    python -m src --mode record --config config.json
    python -m src --mode playback --file data.asc --speed 1.0
    python -m src --mode daemon --config /etc/canrecorder/config.json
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

  # Quick record (single channel)
  python -m src --mode record --interface socketcan --channel can0 --output /tmp/logs
        """
    )
    parser.add_argument('--mode', choices=['gui', 'record', 'playback', 'daemon'],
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
    args = parser.parse_args()

    # Setup logging
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        handlers=[logging.StreamHandler(sys.stdout)]
    )

    # Load or build config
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
