"""Signal Extractor for CANalyzer - extracts DBC signal values from CAN log files to CSV.

Pure Python module with no PySide6 dependency. Can be used from CLI and GUI.
"""

import csv
import logging
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Callable, Any, Set

from .dbc_manager import DBCManager
from .log_manager import ASCReader, BLFReader
from .message import CANMessage, SignalValue

logger = logging.getLogger(__name__)


@dataclass
class ExtractConfig:
    """Configuration for signal extraction."""
    dbc_path: str = ""                    # Path to DBC file
    log_path: str = ""                    # Path to log file (ASC/BLF)
    output_path: str = ""                 # Path to output CSV file
    signals: List[str] = field(default_factory=list)  # Signal names to extract (full names: "Message.Signal")
    all_signals: bool = False             # Extract all signals from DBC
    include_raw: bool = True              # Include raw value column
    include_physical: bool = True         # Include physical value column
    include_unit: bool = True             # Include unit column
    include_enum: bool = True             # Include enum value column
    include_message_name: bool = False    # Include message name column
    include_can_id: bool = False          # Include CAN ID column
    time_format: str = "absolute"         # "absolute" or "relative" (first message = 0)
    delimiter: str = ","                 # CSV delimiter
    decimal_places: int = 6               # Decimal places for float values

    def validate(self) -> List[str]:
        """Validate configuration and return list of errors."""
        errors = []
        if not self.dbc_path:
            errors.append("dbc_path is required")
        elif not Path(self.dbc_path).exists():
            errors.append(f"DBC file not found: {self.dbc_path}")

        if not self.log_path:
            errors.append("log_path is required")
        elif not Path(self.log_path).exists():
            errors.append(f"Log file not found: {self.log_path}")

        if not self.output_path:
            errors.append("output_path is required")

        if not self.all_signals and not self.signals:
            errors.append("Either specify signals or set all_signals=True")

        ext = Path(self.log_path).suffix.lower()
        if ext not in ('.asc', '.blf'):
            errors.append(f"Unsupported log format: {ext}. Supported: .asc, .blf")

        return errors


@dataclass
class ExtractedSignalRow:
    """Single row of extracted signal data for CSV output."""
    timestamp: float
    signal_name: str
    physical_value: float
    raw_value: int = 0
    unit: str = ""
    enum_value: str = ""
    message_name: str = ""
    can_id: str = ""

    def to_dict(self, config: ExtractConfig) -> Dict[str, str]:
        """Convert to dictionary for CSV writing, respecting config."""
        result = {}
        fmt = f"{{:.{config.decimal_places}f}}"
        result["timestamp"] = fmt.format(self.timestamp)
        result["signal_name"] = self.signal_name
        if config.include_physical:
            result["physical_value"] = fmt.format(self.physical_value)
        if config.include_raw:
            result["raw_value"] = str(self.raw_value)
        if config.include_unit:
            result["unit"] = self.unit
        if config.include_enum:
            result["enum_value"] = self.enum_value
        if config.include_message_name:
            result["message_name"] = self.message_name
        if config.include_can_id:
            result["can_id"] = self.can_id
        return result


class SignalExtractor:
    """Extracts DBC signal values from CAN log files to CSV.

    Usage:
        extractor = SignalExtractor()
        config = ExtractConfig(
            dbc_path="signals.dbc",
            log_path="data.asc",
            output_path="output.csv",
            signals=["EngineData.RPM", "Vehicle.Speed"]
        )
        result = extractor.extract(config)
        print(f"Extracted {result['rows_written']} rows")
    """

    def __init__(self):
        self.dbc_manager = DBCManager()
        self._cancelled = False

    def cancel(self):
        """Cancel an ongoing extraction."""
        self._cancelled = True

    def reset_cancel(self):
        """Reset cancellation flag."""
        self._cancelled = False

    def _read_log(self, filepath: str) -> List[CANMessage]:
        """Read CAN messages from ASC or BLF file."""
        path = Path(filepath)
        ext = path.suffix.lower()

        if ext == '.asc':
            return ASCReader.read(filepath)
        elif ext == '.blf':
            return BLFReader.read(filepath)
        else:
            raise ValueError(f"Unsupported log format: {ext}")

    def _resolve_signals(self, config: ExtractConfig) -> Set[str]:
        """Resolve signal names to extract. Returns set of full signal names."""
        if config.all_signals:
            return set(self.dbc_manager.signal_map.keys())
        return set(config.signals)

    def _build_csv_headers(self, config: ExtractConfig) -> List[str]:
        """Build CSV header row based on config."""
        headers = ["timestamp", "signal_name"]
        if config.include_physical:
            headers.append("physical_value")
        if config.include_raw:
            headers.append("raw_value")
        if config.include_unit:
            headers.append("unit")
        if config.include_enum:
            headers.append("enum_value")
        if config.include_message_name:
            headers.append("message_name")
        if config.include_can_id:
            headers.append("can_id")
        return headers

    def extract(self, config: ExtractConfig,
                progress_callback: Optional[Callable] = None) -> Dict[str, Any]:
        """Extract signals from log file and write to CSV.

        Args:
            config: Extraction configuration
            progress_callback: Optional callback(progress_pct, msg_count, row_count)

        Returns:
            Dictionary with extraction statistics:
            {
                'success': bool,
                'rows_written': int,
                'messages_processed': int,
                'signals_found': int,
                'errors': List[str],
                'output_path': str
            }
        """
        self.reset_cancel()
        result = {
            'success': False,
            'rows_written': 0,
            'messages_processed': 0,
            'signals_found': 0,
            'errors': [],
            'output_path': config.output_path
        }

        # Validate config
        errors = config.validate()
        if errors:
            result['errors'] = errors
            logger.error(f"Validation errors: {errors}")
            return result

        # Load DBC
        db_name = self.dbc_manager.load_database(config.dbc_path)
        if not db_name:
            result['errors'].append(f"Failed to load DBC: {config.dbc_path}")
            return result

        try:
            # Resolve signals to extract
            target_signals = self._resolve_signals(config)
            if not target_signals:
                result['errors'].append("No signals to extract")
                return result

            # Read log file
            logger.info(f"Reading log file: {config.log_path}")
            messages = self._read_log(config.log_path)
            if not messages:
                result['errors'].append("No messages found in log file")
                return result

            total_messages = len(messages)
            logger.info(f"Loaded {total_messages} messages")

            # Determine time base
            first_timestamp = messages[0].timestamp if messages else 0.0
            use_relative = config.time_format == "relative"

            # Prepare output
            output_path = Path(config.output_path)
            output_path.parent.mkdir(parents=True, exist_ok=True)

            headers = self._build_csv_headers(config)
            rows_written = 0
            messages_processed = 0
            signals_found = set()

            with open(output_path, 'w', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(
                    f,
                    fieldnames=headers,
                    delimiter=config.delimiter
                )
                writer.writeheader()

                for i, msg in enumerate(messages):
                    if self._cancelled:
                        logger.info("Extraction cancelled by user")
                        break

                    messages_processed += 1

                    # Decode message using DBC
                    decoded = self.dbc_manager.decode_message(
                        msg.arbitration_id,
                        msg.data
                    )

                    if not decoded:
                        continue

                    # Get message name for output
                    msg_def = self.dbc_manager.get_message_by_id(msg.arbitration_id)
                    message_name = msg_def.name if msg_def else ""
                    can_id = msg.id_hex

                    # Calculate timestamp
                    timestamp = msg.timestamp - first_timestamp if use_relative else msg.timestamp

                    for sig_name, sig_value in decoded.items():
                        full_name = f"{message_name}.{sig_name}" if message_name else sig_name

                        # Check if this signal is in our target list
                        # Support matching by full name "Message.Signal" or just "Signal"
                        if full_name not in target_signals and sig_name not in target_signals:
                            continue

                        signals_found.add(full_name)

                        row = ExtractedSignalRow(
                            timestamp=timestamp,
                            signal_name=full_name,
                            physical_value=sig_value.physical_value,
                            raw_value=sig_value.raw_value,
                            unit=sig_value.unit,
                            enum_value=sig_value.enum_value,
                            message_name=message_name,
                            can_id=can_id
                        )

                        writer.writerow(row.to_dict(config))
                        rows_written += 1

                    # Progress callback
                    if progress_callback and (i + 1) % 1000 == 0:
                        progress = (i + 1) / total_messages * 100
                        progress_callback(progress, i + 1, rows_written)

            # Final progress callback
            if progress_callback:
                progress_callback(100.0, messages_processed, rows_written)

            result.update({
                'success': True,
                'rows_written': rows_written,
                'messages_processed': messages_processed,
                'signals_found': len(signals_found)
            })

            logger.info(
                f"Extraction complete: {rows_written} rows written, "
                f"{messages_processed} messages processed, "
                f"{len(signals_found)} unique signals"
            )

        except Exception as e:
            logger.exception("Extraction failed")
            result['errors'].append(str(e))
        finally:
            self.dbc_manager.clear()

        return result

    def preview_signals(self, dbc_path: str) -> List[Dict[str, str]]:
        """Preview all available signals in a DBC file.

        Returns list of signal info dicts with keys:
        - full_name: "Message.Signal"
        - message_name
        - signal_name
        - unit
        - start_bit
        - length
        - factor
        - offset
        - minimum
        - maximum
        """
        signals = []
        db_name = self.dbc_manager.load_database(dbc_path)
        if not db_name:
            return signals

        try:
            for full_name, sig in self.dbc_manager.signal_map.items():
                parts = full_name.split('.', 1)
                message_name = parts[0] if len(parts) > 1 else ""
                signal_name = parts[1] if len(parts) > 1 else full_name

                signals.append({
                    'full_name': full_name,
                    'message_name': message_name,
                    'signal_name': signal_name,
                    'unit': getattr(sig, 'unit', '') or '',
                    'start_bit': str(getattr(sig, 'start', 0)),
                    'length': str(getattr(sig, 'length', 0)),
                    'factor': str(getattr(sig, 'scale', 1.0)),
                    'offset': str(getattr(sig, 'offset', 0.0)),
                    'minimum': str(getattr(sig, 'minimum', '') or ''),
                    'maximum': str(getattr(sig, 'maximum', '') or '')
                })
        finally:
            self.dbc_manager.clear()

        return signals

    def preview_log(self, log_path: str, dbc_path: str, max_messages: int = 100) -> List[Dict[str, Any]]:
        """Preview decoded messages from a log file.

        Returns list of preview dicts with keys:
        - timestamp
        - can_id
        - message_name
        - signals: dict of signal_name -> physical_value
        """
        previews = []
        db_name = self.dbc_manager.load_database(dbc_path)
        if not db_name:
            return previews

        try:
            messages = self._read_log(log_path)
            for msg in messages[:max_messages]:
                decoded = self.dbc_manager.decode_message(
                    msg.arbitration_id,
                    msg.data
                )
                if not decoded:
                    continue

                msg_def = self.dbc_manager.get_message_by_id(msg.arbitration_id)
                message_name = msg_def.name if msg_def else "Unknown"

                previews.append({
                    'timestamp': msg.timestamp,
                    'can_id': msg.id_hex,
                    'message_name': message_name,
                    'signals': {
                        name: sig.physical_value
                        for name, sig in decoded.items()
                    }
                })
        except Exception as e:
            logger.error(f"Preview failed: {e}")
        finally:
            self.dbc_manager.clear()

        return previews
