# CANalyzer 用户使用说明书

**版本**: v0.4.0 | **适用对象**: CAN 总线开发/测试工程师

CANalyzer 是一款 CANoe 风格的 CAN 报文分析工具，支持实时报文监控、DBC 信号解码、在线曲线绘制（Graphic）、日志录制与回放、ECU 节点仿真和用户 Python 脚本扩展。

---

## 1. 快速上手

### 1.1 启动

```bash
cd tiny-cantools
python run.py
```

环境要求：Python 3.10+，依赖见 `requirements.txt`（PySide6、pyqtgraph、python-can、cantools、numpy）。WSL2/Windows 下 GUI 通过 WSLg 直接显示。

### 1.2 三分钟体验（无需 CAN 硬件）

1. **加载 DBC**：`File → Load DBC`（Ctrl+O）→ 选择 `resources/example.dbc`（演示库）或 `dbc/LQ_CHCAN Matrix_500K_V1.0.dbc`（真实重卡库）
2. **回放日志**：`File → Playback Log`（Ctrl+P）→ 选择 `tests/demo.asc`（60 秒合成演示数据）或 `log/LQA1-DynamicTest-0702.blf`（27 分钟真实路试数据）
3. **添加曲线**：左侧 DBC 树展开报文 → 按住 Ctrl 多选信号 → **拖到下方绘图区**（或右键 → Plot signal）
4. **切换泳道**：绘图工具栏点 `Lanes` → 每个信号独立一条泳道，挡位等枚举信号显示文字刻度
5. **测量**：点 `Meas` → 拖动两条虚线光标，上方读数行显示 Δt 和各信号 Δy

### 1.3 界面总览

```
┌────────────┬──────────────────────────────┬────────────────┐
│ DBC 数据库  │ Trace 报文列表                │ 右侧面板区      │
│ (树形浏览)  │ ──────────────────────────   │ (标签页切换):   │
│            │ 时间轴 Timeline (回放时)      │ Send Panel     │
│            │ ──────────────────────────   │ Test Automation│
│            │ Graphic 绘图区                │ Signal Watch   │
│            │ (信号侧栏 | 曲线区)           │ Bus Statistics │
│            │                              │ Scripts        │
│            │                              │ Node Simulator │
│            │                              │ Controls       │
├────────────┴──────────────────────────────┴────────────────┤
│ 状态栏: 连接状态 | 波特率 | RX/TX | 总线负载 | REC | DBC数   │
└─────────────────────────────────────────────────────────────┘
```

---

## 2. 连接与收发

### 2.1 连接 CAN 总线

`Connection → Connect`（Ctrl+K）或工具栏 **Connect**，对话框中选择：

| 配置项 | 说明 |
|---|---|
| Interface | socketcan / pcan / kvaser / vector / virtual 等（python-can 后端） |
| Channel | 通道名（如 can0、vcan0） |
| Bitrate | 波特率（250k/500k/1M 预设） |
| CAN FD | 勾选后可配置数据段波特率 |

WSL2 无硬件测试：`sudo ip link add dev vcan0 type vcan && sudo ip link set up vcan0`，interface 选 `socketcan`，channel 填 `vcan0`。

### 2.2 发送报文（Send Panel）

- **手动发送**：填 CAN ID（hex 或十进制）、数据（hex 字节空格分隔）、DLC → `Send Once`
- **周期发送**：勾选 `Send Cyclic`，配置周期（ms）和次数（0=无限）
- 发送历史保留在下方表格

### 2.3 Trace 报文列表

- **列**：时间戳（悬停显示绝对时间）、通道、方向（TX 蓝色）、ID、报文名、DLC、数据、周期、计数
- **过滤**：右上角输入框，支持 hex ID（`0x18FEF100` 或 `18fef100`）、报文名（如 `ccvs1`）、通道号，输入即过滤
- **右键**：Send same message / Copy to clipboard / View details
- **双击**：打开**位级详情**——字节位网格按信号着色（Intel/Motorola 位序均正确），点任意位可定位到对应信号行
- `Pause` 暂停刷新（数据继续接收），`Clear`（Ctrl+L）清空

---

## 3. Graphic 曲线绘制（核心功能）

### 3.1 添加信号

三种方式：
1. DBC 树**拖拽**信号到绘图区（支持多选）
2. DBC 树右键 → `Plot signal` / `Plot N selected signals`
3. 重启自动恢复（绘图配置随应用退出自动保存，加载对应 DBC 后自动重建）

### 3.2 信号侧栏

左侧列表每个信号一行：色块（双击换色）、信号名（悬停看全名）、当前值、Min、Max。

- **勾选框**：显示/隐藏曲线
- **右键**：Remove（移除）/ Clear data（清数据）/ Change color（换色）

颜色由 12 色固定调色板分配，多次启动保持一致。

### 3.3 显示模式

| 模式 | 说明 |
|---|---|
| Overlay（默认） | 所有信号叠加在一个坐标系，Y 轴自动缩放 |
| Lanes | 每信号一条独立泳道，X 轴联动，Y 轴按 DBC 范围或运行值自适应；枚举/布尔信号显示阶梯线和文字刻度（P/R/N/D 等） |
| Free（自由布局） | 多个可**拖拽/缩放**的浮动绘图窗口（tile），每个 tile 放一组信号，自由摆放到任意位置 |

切换按钮：`Lanes` / `Free`（互斥，都不选即 Overlay）。切换时保持当前时间范围。信号多于 8 条时泳道区可滚动。

**Free 模式用法**：
- `New Tile` 建空窗口，从 DBC 树**拖信号到窗口上**即加入该组；**拖到空白区**自动新建窗口
- 每个 tile 可自由拖动标题栏移动、拖边角缩放、点 ✕ 关闭（信号保留在绘图列表中）
- `Tile` 一键平铺 / `Cascade` 层叠 / `Close All` 关闭全部 tile
- 同一信号只能属于一个 tile（再次拖入其他 tile 会移动过去）；tile 布局随绘图配置自动保存恢复

### 3.4 工具栏

| 按钮 | 功能 |
|---|---|
| Pause/Resume | 暂停/恢复数据采集进图 |
| Clear | 清空所有曲线数据并重置时间基 |
| Follow | 跟随模式：X 轴自动滚动显示最新窗口。**手动拖动/缩放视图会自动解除** |
| Zoom | 框选缩放模式（再次点击回到平移模式） |
| Meas | 双测量光标：拖动两条虚线，读数行显示 Δt 和每个可见信号的 Δy |
| Fit | 显示全部数据 |
| PNG | 导出当前视图（Overlay 或 Lanes）为 PNG 图片 |
| CSV | 导出所有已绘图信号数据为 CSV（时间戳并集，空值留空） |
| Base | 时间基准：Relative（相对秒）/ Absolute（墙钟 HH:MM:SS，回放日志用原始绝对时间） |
| Window | 跟随模式的显示窗口（1-300 秒） |

### 3.5 十字光标

鼠标在曲线上移动时显示十字线，下方读数行实时显示光标处各信号值（`信号名: 值 单位`）。

### 3.6 性能说明

- 每信号环形缓冲 10000 点，20Hz 刷新
- 峰值降采样（保留尖峰）+ 可视区裁剪默认开启
- 高频总线（1000+ fps）下 UI 保持流畅；如遇极端场景可在 `View → OpenGL Acceleration` 开启 OpenGL（需重启）

---

## 4. 录制与回放

### 4.1 录制

`File → Start Recording`（Ctrl+R），选 `.asc` 或 `.blf` 格式。状态栏显示 `● REC: 文件名`。Ctrl+Shift+R 停止。

### 4.2 回放

`File → Playback Log`（Ctrl+P）选择 ASC/BLF 文件。回放相关功能：

| 功能 | 位置 | 说明 |
|---|---|---|
| 速度/循环 | `File → Playback Options` | 0.1-100x 速度；循环开关、次数（0=无限）、循环间隔（秒） |
| 暂停/单步 | 工具栏 `Pause` / `Step` | 暂停后 Step 逐帧推进 |
| 时间轴 | Trace 下方蓝色条 | 报文密度直方图；**拖选区间** → 回放跳转到起点且绘图区聚焦该区间 |
| 通道映射 | `Tools → Channel Mapping` | 日志通道→显示通道重映射（如日志 CH0 显示为 CH2），持久保存并随项目文件携带 |
| 在线叠加 | 回放时若已连接总线 | 回放曲线以暗色影子叠加在实时曲线上（各自从 0 秒对齐），便于路试数据与台架实时数据对比 |

回放日志的时间戳自动归一化为 0 起始相对时间，Trace 悬停可查看原始绝对时间。

### 4.3 从日志挑信号（Log Signals 面板）

加载回放日志后，右侧面板 `Log Signals` 自动在**后台采样分析**整个日志（200 万帧约 2 秒）：

- 表格列出日志中**真实存在**的全部信号：所属报文、ID、帧数（采样时为估计值 ~N）、Min、Max、单位、**迷你趋势图**
- 一眼看出哪些信号有数据、什么波形，不用去 DBC 树里逐个翻找
- **双击**加入绘图，或选中多行点 `Plot Selected` 批量添加（自动带上 DBC 单位/枚举元数据）
- 支持排序（点列头）、过滤框、手动重新分析（Analyze Log）和取消

---

## 5. 信号监视与告警（Signal Watch）

右侧面板 `Signal Watch` 标签：

1. DBC 树右键信号 → `Watch signal`（支持多选批量）
2. 表格实时显示：当前值、单位、Min、Max、**迷你趋势图**（sparkline）、ALM 标志
3. **阈值告警**：默认取 DBC 定义范围，右键 → `Edit thresholds` 可自定义上下限；越限时值变红 + ALM 点亮 + 状态栏告警，回到范围内后自动重新武装

---

## 6. 总线统计（Bus Statistics）

右侧面板 `Bus Statistics` 标签：

- 汇总行：总帧数、错误帧数、总速率（msg/s）
- per-ID 表：ID、报文名、帧数、错误数、速率、平均周期（与 DBC GenMsgCycleTime 可对照验证）
- 状态栏常驻：总线负载估算（%，按帧位宽 ÷ 波特率）+ 瞬时 msg/s
- `Reset` 清零重计

---

## 7. ECU 节点仿真（Node Simulator + Controls）

无需硬件即可模拟整个 ECU 节点按 DBC 定义发报文。

### 7.1 节点仿真（Node Simulator 面板）

1. 加载 DBC 后，`Node:` 下拉选择发送节点（如 `Vector_XXX`）→ `Add`
2. 树中显示该节点所有发送报文（按 DBC GenMsgCycleTime 周期）及各信号当前值
3. **双击 Value 列**编辑信号值；**Expression 列**可写表达式关联其他信号（如 `EEC1_EngSpd * 0.003`，支持 +、-、*、/、abs/min/max/round）
4. 勾选框控制节点/报文启停；`Start Simulation` 开始周期发送
5. TX 帧：连接总线时发到总线；未连接时也进入 Trace（蓝色 TX），绘图/监视/统计同步可见——**离线演示完整可用**

### 7.2 虚拟按键面板（Controls 面板）

`Add Control...` 绑定任意仿真信号，三种控件：

| 类型 | 行为 |
|---|---|
| Button (momentary) | 按下写 ON 值，松开写 OFF 值 |
| Toggle | 开关切换写 ON/OFF 值 |
| Slider | 连续写 min~max 之间的值 |

操作立即生效，关联表达式同步跟随（如拖转速滑条，车速曲线联动）。控件配置随项目文件保存。

### 7.3 事件响应规则（Event Rules）

仿真面板下方 `Event Rules` → `Add`：

- **Trigger ID**：触发报文（hex）
- **Condition**：条件表达式（可选，如 `CCVS1_WheelBasedVehSpd > 2.0`）
- **Action**：`set`（写目标信号值）或 `send`（发送额外报文）

典型用例："收到车速>2km/h 后 → VCU_ReadyStatus 置 1"。Fired 列显示触发次数。

### 7.4 故障注入

仿真树中**右键报文行** → `Inject fault...`：

| 模式 | 效果 |
|---|---|
| drop / timeout | 丢弃帧（模拟报文超时） |
| freeze | 冻结发送首次捕获的数据 |
| random | 随机数据 |
| bitflip | 翻转指定 bit |
| outofrange | 信号值推至 DBC 范围之外（超上限 25%，受位宽钳制） |
| cycle | 周期乘以系数（>1 变慢，<1 变快） |

参数：Rate（触发概率 %）、Duration（持续时间，0=持续到手动清除，到时自动恢复）。故障中的报文行显示红色 FAULT 标记；TX 计数含被丢弃的尝试。

---

## 8. 用户脚本（Scripts 面板）

加载自定义 Python 脚本扩展功能：`Load Script` 选择 `.py` 文件。

```python
def setup(api):
    @api.on_message(id=0x18FEF100)          # 过滤: id/channel/name
    def on_ccvs(msg, api):
        speed = msg.signals["CCVS1_WheelBasedVehSpd"].physical_value
        api.log(f"speed={speed}")
        if speed > 60:
            api.send(0x500, bytes([1, 2, 3, 4]))  # 发送自定义帧
```

- **错误隔离**：脚本异常被捕获计数，10 次后自动禁用，不影响主程序和其他脚本
- **日志**：`api.log()` 输出到面板日志视图
- **DBC 访问**：`api.dbc` 获取解码器
- 示例：`examples/speed_watch.py`（入门）、`examples/cyberrt_speed_validation.py`（CyberRT 信号比对 + CSV/JSON 验证报告，无 CyberRT 时自动 stub）
- 完整 API 文档：`examples/README.md`

---

## 9. 项目文件与个性化

### 9.1 项目文件（.crsproj）

`File → Save Project`（Ctrl+S）保存当前工作现场：

- DBC 文件列表
- 绘图配置（信号、颜色、可见性、窗口、模式、时间基）
- Watch 监视列表及阈值
- 通道映射
- Controls 虚拟控件配置
- 窗口布局

`File → Open Project`（Ctrl+Shift+O）恢复；`File → Recent Projects` 快速打开最近 5 个项目。缺失的 DBC 会给出提示并跳过。

### 9.2 主题

`View → Dark Theme`：深色（默认）/浅色切换，绘图区背景同步，重启后保持。

### 9.3 快捷键

| 快捷键 | 功能 |
|---|---|
| Ctrl+O | Load DBC |
| Ctrl+K / Ctrl+D | Connect / Disconnect |
| Ctrl+R / Ctrl+Shift+R | 开始/停止录制 |
| Ctrl+P / Ctrl+Shift+P | 回放/停止回放 |
| Ctrl+S / Ctrl+Shift+O | 保存/打开项目 |
| Ctrl+L | 清空 Trace |
| Ctrl+E | 提取信号到 CSV |

---

## 10. 命令行模式

```bash
python -m src.cli --mode record -c config/example_config.json    # 记录
python -m src.cli --mode playback -f tests/demo.asc --speed 2.0  # 回放
python -m src.cli --mode extract --log log/LQA1-DynamicTest-0702.blf \
    --dbc "dbc/LQ_CHCAN Matrix_500K_V1.0.dbc" --all -o signals.csv # 提取信号
python -m src.cli --mode daemon -c config/example_config.json    # 守护进程
```

`extract` 支持 `--all` 全部信号或 `--signals "EEC1.EEC1_EngSpd,CCVS1.CCVS1_WheelBasedVehSpd"`，输出时间序列 CSV。

---

## 11. 常见问题

**Q: 回放 BLF 很大（20MB+）会卡吗？**
A: 23MB（200 万帧）加载约 7 秒，之后回放流畅（支持 50x 加速）。更大的文件建议先用 extract 提取关注信号。

**Q: 为什么有些帧显示 Unknown？**
A: 总线上存在 DBC 中未定义的 ID（如 J1939 PGN 帧）。Trace 正常显示原始数据，只是没有解码信号。

**Q: 绘图曲线为什么每次启动颜色不同？**
A: v0.4.0 起使用固定调色板，同一批信号多次启动颜色一致。颜色来自加载顺序，可在侧栏双击色块自定义，并随配置保存。

**Q: 枚举信号（挡位等）数值是 0？**
A: v0.4.0 起枚举信号正确映射为数值并显示文字（泳道模式 Y 轴直接显示 P/R/N/D）。

**Q: WSL2 里按钮显示方框？**
A: v0.4.0 已将全部 emoji 按钮替换为文本/标准图标。如仍有个别字符异常，请更新到最新版本。
