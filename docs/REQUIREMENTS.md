# CANalyzer - 需求与任务拆解文档

> **文档版本**: v0.2.1
> **最后更新**: 2026-07-15
> **用途**: 换环境继续开发的完整需求说明和任务拆解指南
> **关联文档**: [TODO.md](TODO.md)（进度跟踪） | [TESTING.md](TESTING.md)（测试指南）

---

## 1. 项目概述

### 1.1 目标
构建一个功能完整的 CAN 总线分析工具（CANalyzer 替代），支持：
- 实时 CAN 总线监控与录制
- 日志回放（ASC/BLF 格式）
- DBC 数据库解析与信号可视化
- J1939 协议支持（29 位扩展 ID）
- 多平台运行（Windows + Linux）

### 1.2 技术栈

| 层级 | 技术 | 说明 |
|------|------|------|
| 核心 | Python 3.12 | 纯 Python 事件驱动（无 Qt 依赖） |
| GUI | PySide6 6.11.1 | Qt 适配层桥接核心信号 |
| CAN 接口 | python-can 4.6.1 | 跨平台 CAN 接口抽象 |
| DBC 解析 | cantools 42.0.1 | DBC 文件解析 + 信号解码 |
| 绘图 | pyqtgraph 0.14.0 | 实时信号波形显示 |

### 1.3 架构设计

```
┌─────────────────────────────────────────┐
│  GUI 层 (PySide6)                       │
│  ┌─────┐ ┌──────┐ ┌──────┐ ┌──────┐    │
│  │Trace│ │Graphic│ │ DBC  │ │ Send │    │
│  │View │ │ View │ │ Panel│ │ Panel│    │
│  └─────┘ └──────┘ └──────┘ └──────┘    │
├─────────────────────────────────────────┤
│  GUI 适配层 (adapters.py)               │
│  QtCANCore ← ThreadSafeBus ← EventEmitter│
├─────────────────────────────────────────┤
│  核心层 (纯 Python)                     │
│  ┌────────┐ ┌─────────┐ ┌─────────┐   │
│  │CANCore │ │DBCManager│ │Filter   │   │
│  │LogManager│ │PlaybackEngine│       │   │
│  └────────┘ └─────────┘ └─────────┘   │
├─────────────────────────────────────────┤
│  协议层 (J1939)                         │
│  J1939Message + J1939Manager (TP重组)   │
├─────────────────────────────────────────┤
│  IO 层                                  │
│  ASC/BLF 读写 + 流式加载 (Phase 2)      │
└─────────────────────────────────────────┘
```

**核心设计原则**：
- `core/` 模块**完全不依赖 PySide6**（CLI 模式验证不加载 Qt）
- GUI 通过 `adapters.py` 桥接 `EventEmitter` → `Qt.Signal`
- 回放引擎使用 `Queue` 缓冲 + `QTimer` 批量拉取

---

## 2. Phase 2: 多通道录制 + 守护模式 + 录制增强 (P0)

**状态**: 待开发 | **预计工作量**: 高 | **预计周期**: 2~3 周

### 2.1 需求：多通道管理 (REC-002)

**背景**: 当前仅支持单通道。实际车载网络有 2~6 路 CAN，需要同时录制。

**详细需求**:

| 需求 ID | 需求描述 | 验收标准 | 关键文件 |
|---------|---------|---------|---------|
| REC-002-1 | MultiChannelManager 类 | 管理多个 CANCore 实例，每个独立配置 | `src/core/multi_channel.py` |
| REC-002-2 | 通道独立配置 | 每个通道可独立设置接口、波特率、过滤规则 | `config.py` 扩展 |
| REC-002-3 | 时间戳同步 | 多通道时间戳偏差 < 1ms | 使用系统 monotonic 时钟 |
| REC-002-4 | 通道映射 | 日志 CH1 → 物理 can0，可配置映射 | 回放时通道选择 |
| REC-002-5 | GUI 多通道连接 | 对话框选择多通道，显示连接状态 | `gui/channel_dialog.py` |
| REC-002-6 | Trace 通道标签 | 每行报文显示通道来源 | `trace_view.py` 增加列 |

**技术方案**:

```python
# src/core/multi_channel.py - 设计草案
class MultiChannelManager:
    def __init__(self):
        self._channels: Dict[str, CANCore] = {}
        self._master_timestamp = None
    
    def add_channel(self, name: str, interface: str, channel: str, bitrate: int):
        core = CANCore(interface, channel, bitrate)
        self._channels[name] = core
        core.on('message_received', lambda m, n=name: self._on_message(m, n))
    
    def _on_message(self, msg: CANMessage, channel_name: str):
        # 统一时间戳基准
        msg.channel = channel_name
        msg.timestamp = self._sync_timestamp(msg.timestamp)
        self.emit('message_received', msg)
```

**难点**:
- 不同接口（SocketCAN/PCAN/Vector）的时钟源可能不同，需要软件对齐
- 多通道同时录制时文件格式需要支持多通道标记（BLF 原生支持通道号）

---

### 2.2 需求：录制增强

| 需求 ID | 需求描述 | 验收标准 | 关键文件 |
|---------|---------|---------|---------|
| REC-003 | 触发录制模式 | 信号条件触发（如 EngineSpeed > 1000）开始录制，预触发 10s 缓冲 | `src/core/trigger_recorder.py` |
| REC-004 | 文件自动分割 | 按时间（每 1h）或文件大小（每 100MB）分割，自动命名 | `src/utils/log_rotator.py` |
| REC-005 | 录制过滤 | 按 ID/通道/方向/PGN 过滤，只录制匹配的报文 | `FilterManager` 扩展 |
| REC-008 | 资源监控 | 录制时监控磁盘/CPU/内存，低于阈值报警或停止 | `src/utils/resource_monitor.py` |

---

### 2.3 需求：守护模式 (REC-007)

**背景**: 服务器 7×24 录制，需要无 GUI 后台运行，支持状态查询和远程控制。

| 需求 ID | 需求描述 | 验收标准 | 关键文件 |
|---------|---------|---------|---------|
| ARC-003 | Unix Domain Socket | 创建 `/tmp/canrecorder.sock`，支持状态查询 | `src/utils/status_socket.py` |
| ARC-004 | 日志轮转 | 自动删除超过 N 天的旧文件，按磁盘配额管理 | `src/utils/log_rotator.py` |
| ARC-005 | 控制命令 | start/stop/reload 命令通过 socket 发送 | `src/daemon.py` |
| ARC-006 | 磁盘空间管理 | 低于阈值自动停止录制，发送告警 | 集成到资源监控 |
| ARC-007 | systemd 服务 | 完整配置文档 + 开机自启动 | `systemd/canrecorder.service` + 文档 |

**通信协议** (Unix Socket):

```json
// 请求
{"cmd": "status"}
{"cmd": "start", "config": "..."}
{"cmd": "stop"}
{"cmd": "reload"}

// 响应
{"status": "recording", "frames": 1234567, "file_size": "2.3GB", "channels": 2}
```

---

## 3. Phase 3: 回放增强 + 项目配置 + 时间段选择 (P1)

**状态**: 待开发 | **预计工作量**: 中 | **预计周期**: 1~2 周

### 3.1 需求：回放增强

| 需求 ID | 需求描述 | 验收标准 | 关键文件 |
|---------|---------|---------|---------|
| PLY-003 | 循环回放 | 设置循环次数（0=无限）和间隔时间 | `playback_engine.py` 扩展 |
| PLY-004 | 时间段选择 | 时间轴滑块选择回放起止点，可视化显示 | `gui/timeline_widget.py` |
| PLY-005 | 通道映射 UI | 选择日志通道映射到哪个物理通道发送 | 回放对话框 |
| PLY-006 | 在线叠加 | 回放数据 + 实时数据同时显示，不同颜色区分 | Trace View + Graphic View |
| PLY-002 | 单步回放 | 逐帧发送，每步等待用户确认 | 播放控制按钮 |

### 3.2 需求：项目配置 (PRJ-001)

| 需求 ID | 需求描述 | 验收标准 | 关键文件 |
|---------|---------|---------|---------|
| PRJ-001-1 | 项目文件保存 | `.crsproj` JSON 格式，包含 DBC 列表、通道配置、窗口布局 | `src/project.py` |
| PRJ-001-2 | 项目文件加载 | 打开项目后恢复所有配置和窗口布局 | `main_window.py` 扩展 |
| PRJ-001-3 | 最近项目列表 | 菜单显示最近 10 个项目 | `gui/menu.py` |
| PRJ-001-4 | 配置导入导出 | 支持 JSON/CSV 格式导入导出 | `config.py` 扩展 |

**项目文件结构**:

```json
{
  "version": "1.0",
  "name": "LQ_A1_Dynamic_Test",
  "dbc_files": ["dbc/LQ_CHCAN.dbc"],
  "channels": [
    {"name": "CH1", "interface": "socketcan", "channel": "can0", "bitrate": 500000}
  ],
  "filters": {"id_list": [0x18FF0000], "direction": "both"},
  "layout": {"trace_splitter": 0.6, "graphic_splitter": 0.4}
}
```

---

## 4. Phase 4: Python 脚本接口 + CyberRT 验证 (P1)

**状态**: 待开发 | **预计工作量**: 高 | **预计周期**: 2~3 周

### 4.1 需求：脚本接口 (SCR-001)

**背景**: 用户需要自定义验证逻辑，如 CyberRT 信号与 CAN 信号对比。

| 需求 ID | 需求描述 | 验收标准 | 关键文件 |
|---------|---------|---------|---------|
| SCR-001-1 | 脚本加载器 | 动态加载用户 Python 脚本，提供 API 接口 | `src/scripts/engine.py` |
| SCR-001-2 | 回调注册 | 脚本注册回调：`on_message(id, lambda msg: ...)` | 脚本 API |
| SCR-001-3 | 发送报文 | 脚本调用 `send_message(id, data)` 发送 CAN 报文 | 脚本 API |
| SCR-001-4 | 访问信号 | 脚本访问 DBC 解码后的信号值：`msg.signals['EngineSpeed'].physical_value` | 脚本 API |
| SCR-001-5 | 错误隔离 | 脚本崩溃不影响主程序，超时自动终止 | `subprocess` + 超时机制 |
| SCR-001-6 | 脚本日志 | 脚本输出定向到专用日志面板 | `gui/script_log_panel.py` |

**脚本 API 草案**:

```python
# 用户脚本示例: scripts/cyberrt_validator.py
canalyzer = get_api()

canalyzer.on_message(0x18FF0000, lambda msg: {
    cyber_value = cyberrt.read("/vehicle/steering_angle"),
    can_value = msg.signals['SteeringAngle'].physical_value,
    if abs(cyber_value - can_value) > 0.5:
        canalyzer.log("ERROR", f"SteeringAngle mismatch: CAN={can_value}, CyberRT={cyber_value}")
})

canalyzer.on_start(lambda: print("Script started"))
canalyzer.on_stop(lambda: print("Script stopped"))
```

### 4.2 需求：CyberRT 验证 (SCR-002)

| 需求 ID | 需求描述 | 验收标准 | 关键文件 |
|---------|---------|---------|---------|
| SCR-002-1 | CyberRT 读取 | 脚本通过 CyberRT Python API 读取 channel 数据 | 示例脚本 |
| SCR-002-2 | 信号比对 | 对比 CAN 信号和 CyberRT 信号，输出验证结果 | 示例脚本 |
| SCR-002-3 | 报告生成 | 输出 CSV/JSON 验证报告（Pass/Fail 统计） | 示例脚本 |
| SCR-002-4 | 无原生依赖 | 不依赖 CyberRT 原生集成，纯脚本实现 | 设计约束 |

---

## 5. Phase 5: 节点仿真器 + 故障注入 + 虚拟按键面板 (P2)

**状态**: 第二版 (延期) | **预计工作量**: 高 | **预计周期**: 3~4 周

### 5.1 需求：ECU 节点仿真 (SIM-001)

| 需求 ID | 需求描述 | 验收标准 | 关键文件 |
|---------|---------|---------|---------|
| SIM-001-1 | 节点选择 | 从 DBC 中选择仿真节点，自动加载该节点发送的所有报文 | `gui/simulator_panel.py` |
| SIM-001-2 | 周期发送 | 按 DBC 定义的周期自动发送报文 | `src/simulator/ecu_simulator.py` |
| SIM-001-3 | 多节点仿真 | 同时仿真多个 ECU 节点 | 多实例管理 |
| SIM-001-4 | 信号值配置 | 手动输入、CSV 导入、录制文件提取信号值 | 配置对话框 |
| SIM-001-5 | 信号关联 | 信号间公式关联（如车速=转速*gear_ratio/常数） | 公式引擎 |

### 5.2 需求：虚拟按键面板 (SIM-003)

| 需求 ID | 需求描述 | 验收标准 | 关键文件 |
|---------|---------|---------|---------|
| SIM-003-1 | Power 按键 | Power On/Off 按钮，按下发送对应报文 | `gui/virtual_panel.py` |
| SIM-003-2 | Mode 切换 | Sport/Normal/Eco 模式切换按钮 | GUI 按钮 |
| SIM-003-3 | 档位按键 | P/R/N/D/M 档位按钮，按下触发报文变化 | GUI 按钮 |
| SIM-003-4 | 状态显示 | 按键状态实时显示在按钮上 | 状态反馈 |

### 5.3 需求：动态信号修改 (SIM-004)

| 需求 ID | 需求描述 | 验收标准 | 关键文件 |
|---------|---------|---------|---------|
| SIM-004-1 | 实时修改 | 运行时通过滑块/输入框修改数值信号 | 信号编辑器 |
| SIM-004-2 | 立即生效 | 修改后下一帧发送时立即使用新值 | 信号缓存 |
| SIM-004-3 | 历史记录 | 记录信号修改历史，可撤销 | 历史栈 |

### 5.4 需求：事件响应仿真 (SIM-005)

| 需求 ID | 需求描述 | 验收标准 | 关键文件 |
|---------|---------|---------|---------|
| SIM-005-1 | 触发条件 | 收到指定 ID 且信号满足条件（如 PowerOn=1） | 规则引擎 |
| SIM-005-2 | 响应动作 | 修改信号值或发送新报文 | 动作执行器 |
| SIM-005-3 | 示例场景 | 收到 PowerOn 后发送 Ready 状态 | 示例配置 |

### 5.5 需求：故障注入 (SIM-006)

| 需求 ID | 需求描述 | 验收标准 | 关键文件 |
|---------|---------|---------|---------|
| SIM-006-1 | CRC 错误 | 故意发送错误 CRC 的报文 | 报文构造器 |
| SIM-006-2 | 报文超时 | 停止发送周期报文，模拟节点离线 | 发送控制器 |
| SIM-006-3 | 周期异常 | 缩短或延长报文发送周期 | 定时器调整 |
| SIM-006-4 | 信号超范围 | 发送超出 DBC 定义范围的信号值 | 信号编码器 |
| SIM-006-5 | 故障配置 | 配置故障持续时间、恢复条件 | 配置对话框 |

---

## 6. 信号映射验证 (VAL) - 第二版 (P2)

| 需求 ID | 需求描述 | 验收标准 | 关键文件 |
|---------|---------|---------|---------|
| VAL-001 | 映射规则 | 输入信号 → 输出信号的映射配置 | `src/validator/rules.py` |
| VAL-002 | 转换公式 | 物理值转换公式（如物理值=原始值*0.01） | 公式引擎 |
| VAL-003 | 容差配置 | 绝对容差（±0.5）和相对容差（±5%） | 容差配置 |
| VAL-004 | 实时验证 | 输入信号变化时自动检查输出信号 | 实时引擎 |
| VAL-005 | 验证报告 | Pass/Fail 统计 + 失败详情时间戳 | 报告生成器 |
| VAL-006 | 报告导出 | CSV/HTML 格式导出验证报告 | 导出功能 |
| VAL-007 | 批量导入 | 从 JSON/CSV 导入验证规则 | 导入功能 |

---

## 7. 接口契约 (API Reference)

### 7.1 EventEmitter 事件

```python
# core/base.py - 所有核心类继承
class EventEmitter:
    def on(event: str, callback: Callable) -> Callable
    def off(event: str, callback: Optional[Callable] = None)
    def emit(event: str, *args)
    def once(event: str, callback: Callable)
```

**标准事件列表**:

| 事件名 | 发射者 | 参数 | 说明 |
|--------|--------|------|------|
| `message_received` | CANCore | `CANMessage` | 收到报文 |
| `message_sent` | CANCore | `CANMessage` | 发送报文 |
| `state_changed` | CANCore | `ConnectionState` | 连接状态变化 |
| `error` | CANCore | `str` | 错误信息 |
| `dbc_loaded` | DBCManager | `str` | DBC 文件路径 |
| `message_decoded` | DBCManager | `CANMessage` | 解码完成 |
| `playback_started` | PlaybackEngine | - | 回放开始 |
| `playback_stopped` | PlaybackEngine | `bool` | 回放停止 (是否自然结束) |
| `playback_progress` | PlaybackEngine | `float` | 回放进度 (0.0~1.0) |
| `playback_error` | PlaybackEngine | `str` | 回放错误 |
| `filter_applied` | FilterManager | `FilterConfig` | 过滤应用 |
| `recording_started` | LogManager | `str` | 录制文件路径 |
| `recording_stopped` | LogManager | `str` | 录制文件路径 |
| `recording_error` | LogManager | `str` | 录制错误 |

### 7.2 CANMessage 数据结构

```python
@dataclass
class CANMessage:
    timestamp: float           # 秒（monotonic clock）
    arbitration_id: int        # 11 位或 29 位 ID
    data: bytes               # 0~8 字节（CAN FD 最大 64）
    dlc: int                   # 数据长度
    is_extended_id: bool      # 是否 29 位 ID
    is_fd: bool               # 是否 CAN FD
    channel: Optional[str] = None  # 通道名（Phase 2）
    direction: str = "RX"     # RX 或 TX
    
    # DBC 解码后填充
    signals: Optional[Dict[str, SignalValue]] = None
    dbc_message: Optional[Message] = None
    
    # J1939 解析后填充
    j1939_pgn: Optional[int] = None
    j1939_sa: Optional[int] = None
    j1939_da: Optional[int] = None

@dataclass
class SignalValue:
    raw_value: int
    physical_value: float
    unit: str
    enum_str: Optional[str] = None  # 枚举值字符串
```

---

## 8. 换环境继续开发指南

### 8.1 环境搭建

```bash
# 1. 克隆仓库
git clone <repository-url> canalyzer
cd canalyzer

# 2. 创建虚拟环境
python -m venv venv

# Windows
venv\Scripts\activate

# Linux/macOS
source venv/bin/activate

# 3. 安装依赖
pip install -r requirements.txt
```

### 8.2 依赖清单 (requirements.txt)

```
python-can>=4.6.0
cantools>=42.0.0
PySide6>=6.11.0
pyqtgraph>=0.14.0
numpy>=1.26.0
```

### 8.3 运行方式

```bash
# GUI 模式
cd canalyzer
python -m src

# CLI 录制模式
python -m src --mode record --interface socketcan --channel can0 --output test.blf

# CLI 回放模式
python -m src --mode playback --input test.blf --speed 1.0

# 守护模式（Linux 服务器）
python -m src --mode daemon --config config.json
```

### 8.4 测试数据

项目根目录已包含真实测试数据：
- `dbc/LQ_CHCAN Matrix_500K_V1.0.dbc` - 45 报文 / 295 信号（J1939 协议）
- `logs/LQA1-DynamicTest-0702.blf` - 23MB / 205 万帧（已验证）

### 8.5 关键文件速查

| 文件 | 用途 | 开发注意 |
|------|------|---------|
| `src/core/base.py` | EventEmitter + ThreadSafeBus | 纯 Python，禁止引入 Qt |
| `src/core/cancore.py` | CAN 核心（收发/状态管理） | 使用 `EventEmitter` 而非 `pyqtSignal` |
| `src/core/dbc_manager.py` | DBC 解析 + 信号解码 | 缓存解析结果，避免重复加载 |
| `src/core/log_manager.py` | 录制/回放管理 | 回放使用 `PlaybackEngine`（缓冲模式） |
| `src/core/playback_engine.py` | 缓冲回放引擎 | 线程安全，批量推送 |
| `src/gui/main_window.py` | 主窗口 + 信号连接 | 通过 `adapters.py` 桥接核心 |
| `src/gui/adapters.py` | Qt 信号适配层 | 唯一允许 `core` 导入 `Qt` 的地方 |
| `src/gui/trace_view.py` | Trace 表格视图 | 批量插入 `add_messages()` 性能关键 |
| `src/gui/graphic_view.py` | 信号波形图 | 批量更新 `process_messages()` |
| `src/j1939/` | J1939 协议解析 | 29 位 ID 专用 |
| `src/cli.py` | CLI 入口 | 无 Qt 依赖 |
| `src/config.py` | JSON 配置系统 | 加载时验证 schema |

---

*此文档与 TODO.md 同步更新，每次 Phase 完成或重大需求变更时更新。*
