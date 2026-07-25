# CANalyzer - TODO 清单

> **最后更新**: 2026-07-15
> **当前版本**: v0.2.2 (feature/test-automation 已 push)
> **Git 提交**: 52dd4e0 (feature/test-automation)

---

## ✅ 已完成的 Phase 1: 架构重构 + CLI + J1939 基础 + 性能优化

| 模块 | 状态 | 备注 |
|------|------|------|
| 核心基类 (EventEmitter + ThreadSafeBus) | ✅ | `core/base.py` |
| 4 个核心引擎去 Qt 化 | ✅ | CANCore/DBCManager/FilterManager/LogManager |
| GUI 适配层 (Qt 信号桥接) | ✅ | `gui/adapters.py` |
| CLI 入口 (record/playback/daemon/extract) | ✅ | `cli.py` + 命令行参数 |
| JSON 配置系统 (AppConfig) | ✅ | `config.py` + 配置验证 |
| J1939 基础支持 | ✅ | PGN/SA/DA 解析 + TP 会话管理 |
| 真实数据验证 (DBC + BLF) | ✅ | 205 万帧测试通过 |
| **BLF 回放支持** | ✅ | `python-can` BLFReader + 回放引擎 |
| **回放卡顿优化** | ✅ | 缓冲回放引擎 + 批量 GUI 更新 (50ms batch) |
| **DBC 信号提取到 CSV** | ✅ | `core/signal_extractor.py` + GUI 面板 + CLI `extract` 模式 |
| **CyberRT/ROS 桥接** | ✅ | `bridges/` 真实 + Stub 双模式 |
| **信号映射验证引擎** | ✅ | `validator/validation_engine.py` + SafeEvaluator |
| **测试协调器 + GUI 面板** | ✅ | `test_orchestrator.py` + `gui/test_panel.py` |
| systemd 服务模板 | ✅ | `systemd/canrecorder.service` |

---

## 📋 Phase 2: 多通道录制 + 守护模式 + 录制增强

**优先级**: P0 | **状态**: 待开发 | **预计工作量**: 高

### 2.1 多通道管理 (REC-002)
- [ ] **MultiChannelManager** - 管理多个 CANCore 实例
- [ ] 每个通道独立配置 (接口/波特率/过滤)
- [ ] 多通道时间戳同步 (< 1ms)
- [ ] 通道映射配置 (日志 CH1 → 物理 can0/can1)
- [ ] GUI: 多通道连接对话框
- [ ] GUI: 通道标签显示在 Trace View 中

### 2.2 录制增强
- [x] **BLF 格式录制** (REC-001) - 写入 BLF 文件
- [ ] **文件自动分割** (REC-004) - 按时间/大小分割
- [ ] **录制触发模式** (REC-003) - 信号触发 + 预触发缓冲
- [ ] **录制过滤** (REC-005) - 按 ID/通道/方向/PGN 过滤
- [ ] **资源监控** (REC-008) - 磁盘/CPU/内存监控

### 2.3 守护模式 (REC-007)
- [ ] **Unix Domain Socket 状态查询** (ARC-003)
- [ ] 状态命令: 当前状态、帧数、文件大小、通道状态
- [ ] 控制命令: 开始/停止录制、重新加载配置
- [ ] 日志轮转 (ARC-004) - 自动删除旧文件
- [ ] 磁盘空间管理 - 低于阈值自动停止
- [ ] systemd 服务完整配置文档

---

## 📋 Phase 3: 回放增强 + 项目配置 + 时间段选择

**优先级**: P1 | **状态**: 待开发 | **预计工作量**: 中

### 3.1 回放增强
- [x] **BLF 回放支持** (PLY-001) - 已支持 ASC + BLF
- [x] **循环回放** (PLY-003) - 循环次数/间隔配置 ✅ v0.3.0 (Playback Options 对话框)
- [x] **时间段选择** (PLY-004) - 时间轴可视化选择 ✅ v0.3.0 (TimelineWidget: 密度直方图 + 区间拖动 seek)
- [x] **通道映射** (PLY-005) - 日志 CH → 物理通道映射 UI ✅ v0.3.0 (Tools → Channel Mapping)
- [x] **在线叠加模式** (PLY-006) - 回放 + 实时混合显示 ✅ v0.3.0 (回放影子曲线 alpha 110 叠加实时)
- [x] **单步回放** (PLY-002) - 逐帧发送 ✅ v0.3.0 (工具栏 Pause/Step)

### 3.2 项目配置 (PRJ-001)
- [x] JSON 项目文件保存/加载 (`.crsproj`) ✅ v0.3.0
- [x] 保存: DBC 列表、绘图配置、监视列表、窗口布局 ✅ v0.3.0 (通道配置/映射规则待 PLY-005)
- [x] 最近打开项目列表 ✅ v0.3.0 (File → Recent Projects, 5 条)
- [ ] 配置导入导出 (JSON/CSV)

### 3.3 Trace View 增强
- [x] **报文详情对话框** (TRC-004) - 双击查看二进制位 + 信号值 ✅ v0.3.0 (位级着色网格)
- [x] **统计信息显示** (TRC-005) - 总线负载、帧率、错误帧计数 ✅ v0.3.0 (状态栏负载 + Bus Statistics 面板)
- [ ] J1939 PGN/SA/DA 在 Trace 中显示

### 3.4 信号监视增强
- [x] **Graphic 视图 CANoe 化** ✅ v0.3.0 - 信号侧栏/固定调色板/十字光标/测量光标/阶梯线/拖拽多选/泳道+叠加切换/PNG+CSV 导出/配置持久化/深色主题
- [x] **迷你趋势图** (WCH-002) - Sparkline 嵌入信号列表 ✅ v0.3.0 (WatchPanel + SparklineDelegate)
- [x] **告警阈值** (WCH-003) - 上下限阈值 + 告警 ✅ v0.3.0 (默认取 DBC min/max，可编辑)

---

## 📋 Phase 4: Python 脚本接口 + CyberRT 验证

**优先级**: P1 | **状态**: 待开发 | **预计工作量**: 高

### 4.1 脚本接口 (SCR-001)
- [x] Python 脚本加载器 - 动态加载用户脚本 ✅ v0.3.0
- [x] 脚本注册回调 - 收到指定报文时触发 ✅ v0.3.0 (on_message id/channel/name 过滤)
- [x] 脚本发送自定义报文 ✅ v0.3.0 (api.send)
- [x] 脚本访问 DBC 解码后的信号值 ✅ v0.3.0 (msg.signals / api.dbc)
- [x] 脚本错误隔离 - 崩溃不影响主程序 ✅ v0.3.0 (10 次错误自动禁用)
- [x] 脚本日志输出管理 ✅ v0.3.0 (Scripts 面板日志视图)

### 4.2 CyberRT 验证 (SCR-002)
- [x] 示例脚本: 读取 CyberRT channel，比对 CAN 信号 ✅ v0.3.0 (examples/cyberrt_speed_validation.py)
- [x] 脚本输出验证结果到 CSV/JSON ✅ v0.3.0
- [x] 不依赖 CyberRT 原生集成，纯脚本实现 ✅ v0.3.0 (stub reader 回退)
- [x] 验证报告生成 ✅ v0.3.0 (CSV + JSON summary)

---

## 📋 Phase 5: 节点仿真器 + 故障注入 + 虚拟按键面板

**优先级**: P2 | **状态**: 第二版 | **预计工作量**: 高

### 5.1 ECU 节点仿真 (SIM-001)
- [x] 从 DBC 选择仿真节点 ✅ v0.4.0
- [x] 自动加载节点发送的所有报文定义 ✅ v0.4.0
- [x] 按 DBC 周期自动发送 ✅ v0.4.0 (5ms tick, 批处理 TX 防事件风暴)
- [x] 多节点同时仿真 ✅ v0.4.0
- [x] 信号值配置 (手动输入) ✅ v0.4.0 (CV导入/录制提取待后续)
- [x] 信号间关联 (如车速=转速*gear_ratio) ✅ v0.4.0 (SafeEvaluator 表达式)

### 5.2 虚拟按键面板 (SIM-003)
- [x] 按键面板 (Button/Toggle/Slider 绑定任意仿真信号) ✅ v0.4.0 (Controls dock)
- [x] 按键按下触发对应报文变化 ✅ v0.4.0
- [x] 按键状态实时显示 ✅ v0.4.0 (on/off 值显示)
- [ ] 预置按键组 (Power/Mode/档位) — 可用通用控件手动配置，预置模板待后续

### 5.3 动态信号修改 (SIM-004)
- [x] 运行时实时修改信号值 ✅ v0.4.0 (树内编辑 + 滑块)
- [x] 滑块/输入框修改数值信号 ✅ v0.4.0
- [x] 修改后立即生效 ✅ v0.4.0 (下一周期即编码新值)
- [x] 修改历史记录 ✅ v0.4.0 (Signal Write History, 50 条环形)

### 5.4 事件响应仿真 (SIM-005)
- [x] 触发条件: 收到指定 ID 且信号满足条件 ✅ v0.4.0 (SafeEvaluator 条件表达式)
- [x] 响应动作: 修改信号值或发送新报文 ✅ v0.4.0 (set/send 动作)
- [x] 示例: 收到车速>2km/h 后置 Ready 状态 ✅ v0.4.0 (真实 BLF 回测 392 次触发)

### 5.5 故障注入 (SIM-006)
- [x] 报文超时 - drop/timeout 模式停止发送 ✅ v0.4.0
- [x] 周期异常 - cycle 模式 cycle_factor 缩放周期 ✅ v0.4.0
- [x] 信号超范围 - outofrange 模式超 DBC 范围编码 ✅ v0.4.0
- [x] 故障注入配置: 持续时间、恢复条件 ✅ v0.4.0 (duration_s 自动恢复 + rate 概率)
- [x] 附加模式: freeze/random/bitflip ✅ v0.4.0
- [ ] CRC 错误 - CAN 帧级 CRC 由控制器生成，仿真层不适用 (J1939 DM1 类应用层 CRC 待具体需求)

---

## 📋 信号映射验证 (VAL) - 第二版

**优先级**: P2 | **状态**: 待开发

- [ ] 映射规则配置 (输入信号 → 输出信号)
- [ ] 转换公式配置 (物理值=原始值*0.01)
- [ ] 容差配置 (绝对/相对容差)
- [ ] 实时验证 - 输入变化时自动检查输出
- [ ] 验证报告 (Pass/Fail 统计 + 失败详情)
- [ ] CSV/HTML 报告导出
- [ ] 批量验证规则导入 (JSON/CSV)

---

## 🔧 已知问题 / 改进点

| 优先级 | 问题 | 说明 | 计划修复 |
|--------|------|------|---------|
| P1 | ~~BLF 回放未实现~~ | ✅ 已修复 - LogManager 支持 ASC + BLF 录制和回放 | 完成 |
| P1 | ~~回放卡顿/CPU飙升~~ | ✅ 已修复 - 缓冲回放引擎 + 批量更新 (50ms batch) | 完成 |
| P1 | ~~DBC 信号提取~~ | ✅ 已修复 -  CLI + GUI 面板 +  | 完成 |
| P1 | ~~CyberRT/ROS 桥接~~ | ✅ 已修复 -  + 验证引擎 + 测试协调器 | 完成 |
| P1 | 大文件加载 | 23MB BLF 全量加载内存压力大 | Phase 2 (流式加载) |
| P2 | 未解码报文 31.7% | DBC 覆盖不完整，部分 PGN 无定义 | 补充 DBC 或标记为 Unknown |
| P2 | 信号单位为空 | 部分 DBC 信号未定义 unit 字段 | 不影响功能，UI 显示优化 |
| P2 | 多通道未实现 | 当前仅单通道 | Phase 2 |
| P2 | 录制过滤未实现 | 录制时无法过滤 ID | Phase 2 |
| P3 | 无项目文件保存 | 窗口布局/配置重启后丢失 | Phase 3 |
| P3 | Trace 无统计信息 | 缺少总线负载、帧率显示 | Phase 3 |
| P3 | 无信号阈值告警 | 信号超出范围无提示 | Phase 3 |

---

## 🧪 测试待办 (硬件连接后)

- [ ] SocketCAN 实际连接测试 (Linux)
- [ ] PCAN-USB 连接测试 (Windows)
- [ ] 多通道同时录制测试
- [ ] 长时间录制 (24h+) 稳定性测试
- [ ] 回放精度测试 (< 1ms 误差)
- [ ] 守护模式 systemctl 测试
- [ ] CLI 模式无 GUI 依赖验证
- [ ] J1939 TP 多包重组测试 (需要实际 TP 报文)
- [ ] 性能测试: 5000fps 不丢帧
- [ ] 内存泄漏测试 (72h 连续运行)

---

## 📁 文件变更追踪

| 新增文件 | 状态 | 用途 |
|---------|------|------|
| `src/core/base.py` | ✅ | 事件系统 |
| `src/cli.py` | ✅ | CLI 入口 |
| `src/config.py` | ✅ | 配置系统 |
| `src/gui/adapters.py` | ✅ | Qt 适配层 |
| `src/j1939/j1939_message.py` | ✅ | J1939 解析 |
| `src/j1939/j1939_manager.py` | ✅ | TP 会话管理 |
| `config/example_config.json` | ✅ | 示例配置 |
| `systemd/canrecorder.service` | ✅ | systemd 模板 |
| `docs/TODO.md` | ✅ | 本文档 |
| `src/io/blf_handler.py` | ✅ | BLF 读写 (已集成到 log_manager.py) |
| `src/daemon.py` | ⏳ | 守护模式 (Phase 2) |
| `src/utils/status_socket.py` | ⏳ | Unix Socket (Phase 2) |
| `src/utils/log_rotator.py` | ⏳ | 日志轮转 (Phase 2) |
| `src/scripts/` | ⏳ | 脚本接口 (Phase 4) |
| `src/simulator/` | ⏳ | 仿真器 (Phase 5) |
| `src/validator/` | ⏳ | 验证器 (Phase 5) |

---

*此文档随开发进度持续更新。*
