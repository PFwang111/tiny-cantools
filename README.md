# CANalyzer - CAN Bus Analysis Tool

A lightweight, open-source CAN bus analysis tool providing core features similar to Vector CANoe/CANalyzer.

> 📘 **文档**: [用户使用说明书](docs/USER_MANUAL.md) | [测试项清单](docs/TEST_PLAN.md) | [打包指南](docs/PACKAGING.md) | [TODO/Roadmap](docs/TODO.md)
>
> **v0.4.0**: CANoe 风格 Graphic（泳道/叠加、测量光标、阶梯线、导出）、深色主题、时间轴回放、在线叠加、信号监视告警、总线统计、ECU 节点仿真、虚拟控件、事件规则、故障注入、Python 脚本扩展。

## Features

- **Real-time CAN Message Monitoring** (Trace View)
  - Display CAN/CAN FD messages with timestamp, ID, DLC, data
  - Color-coded: TX (blue), RX (black), Error frames (red)
  - Cycle time calculation and message counting
  - Pause/resume and clear functionality

- **DBC File Support**
  - Load multiple DBC databases simultaneously
  - Tree-structured database browser
  - Automatic signal decoding from raw CAN data
  - Signal drag-and-drop to plot

- **Signal Plotting** (Graphic View)
  - Real-time signal value plotting using PyQtGraph
  - Multiple signals on same plot with auto-scaling
  - Time window control and follow mode
  - Pause and clear functionality

- **Message Sending** (Send Panel)
  - Manual message sending with hex data input
  - Support for Extended ID and CAN FD
  - Cyclic sending with configurable interval

- **Log Recording & Playback**
  - Record CAN messages to ASC format
  - Playback ASC files with time-accurate replay
  - Playback progress indicator

- **Multi-Interface Support**
  - SocketCAN (Linux)
  - PCAN (Windows)
  - Kvaser, IXXAT, SLCAN, and more via python-can
  - Virtual CAN interface for testing

## Requirements

- Python 3.10+
- PySide6 >= 6.5.0
- python-can >= 4.3.0
- cantools >= 39.0
- pyqtgraph >= 0.13.0
- numpy >= 1.24.0

## Installation

```bash
# Clone or download the project
cd canalyzer

# Create virtual environment
python -m venv venv

# Activate virtual environment
# Windows:
venv\Scripts\activate
# Linux/macOS:
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

## Usage

```bash
# Run the application
cd canalyzer
python -m src

# Or use the run script
python run.py
```

### Quick Start

1. **Connect to CAN Bus**: Click "Connect" button or use `Ctrl+K`
   - Select interface (virtual, socketcan, pcan, etc.)
   - Set channel and bitrate
   - Click OK to connect

2. **Load DBC File**: Use `File -> Load DBC` or click "Load DBC" in DBC Browser
   - DBC files provide message/signal definitions for decoding

3. **Monitor Messages**: View real-time messages in the Trace View
   - Messages are automatically decoded if DBC is loaded

4. **Plot Signals**: Drag signals from DBC Browser to Graphic View
   - Or use right-click context menu on signals

5. **Send Messages**: Use the Send Panel to transmit custom messages

6. **Record Logs**: Use `Ctrl+R` to start recording to ASC file

## Project Structure

```
canalyzer/
├── src/                          # Source code
│   ├── __init__.py
│   ├── __main__.py              # Package entry point
│   ├── main.py                  # Application entry
│   ├── core/                    # Core business logic
│   │   ├── can_core.py          # CAN engine (connect/send/receive)
│   │   ├── dbc_manager.py       # DBC parsing & management
│   │   ├── log_manager.py       # ASC recording & playback
│   │   ├── filter_manager.py    # Message filtering
│   │   └── message.py           # Data models (CANMessage, SignalValue)
│   ├── gui/                     # User interface
│   │   ├── main_window.py       # Main window
│   │   ├── trace_view.py        # Message trace table
│   │   ├── graphic_view.py      # Signal plotting
│   │   ├── dbc_browser.py       # DBC tree browser
│   │   ├── send_panel.py        # Message send panel
│   │   └── connection_dialog.py # CAN connection dialog
│   └── io/                      # File I/O (future expansion)
├── tests/                        # Unit tests
├── docs/                         # Documentation
├── resources/                    # Icons, styles
├── requirements.txt             # Dependencies
├── run.py                        # Alternative entry point
└── README.md                     # This file
```

## Development Roadmap

### Phase 1 (Current) - Foundation ✅
- [x] Project framework setup
- [x] CAN interface connection/disconnection
- [x] Real-time message trace view
- [x] DBC loading and parsing
- [x] ASC recording and playback
- [x] Signal plotting
- [x] Send panel

### Phase 2 - Core Features
- [ ] Advanced filters (ID, signal value, name)
- [ ] BLF format support
- [ ] Multi-channel support
- [ ] Bus load monitoring
- [ ] CSV signal export

### Phase 3 - Advanced Features
- [ ] Dashboard panel (gauges, LEDs, switches)
- [ ] Periodic message transmission
- [ ] Project file save/load
- [ ] Script engine (Python automation)

### Phase 4 - Extensions
- [ ] UDS diagnostic support
- [ ] J1939 protocol support
- [ ] Plugin system
- [ ] MAT file export

## License

MIT License - Open source and free to use.

## Acknowledgments

- [python-can](https://github.com/hardbyte/python-can) - CAN communication library
- [cantools](https://github.com/cantools/cantools) - DBC parsing library
- [PySide6](https://doc.qt.io/qtforpython/) - Qt6 Python bindings
- [PyQtGraph](https://pyqtgraph.org/) - High-performance plotting

## Troubleshooting

**Windows: No CAN interface found**
- Use "virtual" interface for testing without hardware
- Install PCAN drivers for PCAN-USB devices
- For SocketCAN on Windows, use WSL2

**Linux: Permission denied on SocketCAN**
```bash
sudo ip link set can0 up type can bitrate 500000
sudo chmod 666 /dev/can0  # Or add user to can group
```

**DBC file not loading**
- Ensure file is valid DBC format (ASCII text)
- Check for unsupported features (multiplexed signals may have limited support)

## Contributing

Contributions are welcome! Please submit issues and pull requests.

---

*CANalyzer v0.1.0 - Built with Python, PySide6, and love for CAN bus analysis*
