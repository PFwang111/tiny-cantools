# CANalyzer 测试项清单

**版本**: v0.4.0 | **适用对象**: 下游测试工程师
**测试环境**: Python 3.10+，`pip install -r requirements.txt`；可选 vcan0（SocketCAN 虚拟网卡）
**测试数据**: `resources/example.dbc`、`tests/demo.asc`（合成 60s）、`dbc/LQ_CHCAN Matrix_500K_V1.0.dbc` + `log/LQA1-DynamicTest-0702.blf`（真实 2M 帧/27min）

**约定**：
- 每项给出前置条件、步骤、预期结果
- 标注【自动化】的项已由脚本覆盖，可用命令复核：
  - `QT_QPA_PLATFORM=offscreen python scripts/regression_offscreen.py`（11 项功能回归）
  - `python tests/generate_demo_log.py`（重新生成测试日志）
- 结果记录：PASS / FAIL / BLOCK，FAIL 请附截图与 `logs/canalyzer.log`

---

## 1. 连接与收发（CONN）

| ID | 前置条件 | 步骤 | 预期结果 |
|---|---|---|---|
| CONN-001 | vcan0 已创建（`sudo ip link add dev vcan0 type vcan && sudo ip link set up vcan0`） | Ctrl+K → socketcan/vcan0/500k → Connect | 状态栏变绿 Connected + 500 kbps；工具栏 Connect 变 Connected |
| CONN-002 | 已连接 | `cangen vcan0 -g 10 -I 64 -L 8 -D r`（外部终端） | Trace 实时滚动；状态栏 RX 计数、msg/s、Load% 更新 |
| CONN-003 | 已连接 | Send Panel 发 ID 0x123 数据 `01 02 03 04`，Send Once | 对方终端 `candump vcan0` 收到；Trace 显示蓝色 TX 行 |
| CONN-004 | 已连接 | 勾选 Send Cyclic 100ms → 启动 → 停止 | 周期帧按 100ms 发出；停止后不再发送 |
| CONN-005 | 未连接 | Send Panel / Trace 右键发送 | 弹出 "Please connect to CAN bus first" 提示，不崩溃 |
| CONN-006 | 已连接 | Disconnect (Ctrl+D) | 状态栏变红 Disconnected，接收停止 |
| CONN-007 | 无 vcan0 | 连接不存在的通道 can9 | 连接失败提示，状态栏不变 Connected，不崩溃 |

## 2. Trace 报文列表（TRC）

| ID | 前置条件 | 步骤 | 预期结果 |
|---|---|---|---|
| TRC-001 | 回放 demo.asc | 观察 Trace 列 | 时间戳（相对秒）、通道、方向、ID、报文名、DLC、数据、周期、计数正确；悬停时间戳显示绝对时间 |
| TRC-002 | 回放 demo.asc | 过滤框输入 `0x064` | 仅剩 EngineStatus 行；输入 `vehiclespeed` 仅剩该报文；清空恢复全部 |
| TRC-003 | 回放 demo.asc | Pause → 继续回放 | Trace 停止刷新；Resume 后追平到最新 |
| TRC-004 | 任意报文 | 双击 EngineStatus 行 | 位级详情对话框：Byte0-1 蓝(EngineSpeed)、Byte2 绿(EngineTemp)、Byte3 橙(OilPressure)、Byte4-b0 紫(RunningStatus)；信号表物理/原始/单位/枚举正确 |
| TRC-005 | 位级详情打开 | 点击 Byte0 b0 位 | 下方信号表自动选中 EngineSpeed 行 |
| TRC-006 | 任意报文 | 右键 → Copy to clipboard | 剪贴板含格式化报文行 |
| TRC-007 | 高频注入（cangen -g 1） | 持续 30s 观察 | Trace 上限 10000 行自动裁剪，UI 不卡顿不崩溃 |
| TRC-008 | TX 报文（Send Panel 或仿真） | 观察方向着色 | TX 蓝色、RX 默认色、错误帧红字红底（构造错误帧时） |

## 3. DBC 管理（DBC）

| ID | 前置条件 | 步骤 | 预期结果 |
|---|---|---|---|
| DBC-001 | 无 | 加载 example.dbc | 树显示 db→节点→报文→信号层级；状态栏 DBC: 1 |
| DBC-002 | 已加载 example | 再加载 LQ_CHCAN dbc | 两库并存，报文按库分组；状态栏 DBC: 2 |
| DBC-003 | 已加载 | 选中库点 Unload | 树移除该库；相关信号解码停止 |
| DBC-004 | 无 | 加载损坏/非 DBC 文件 | 错误对话框提示，不崩溃 |
| DBC-005 | 已加载 | 解码验证：回放 demo.asc | 全部 2465 帧解码出信号（Trace 报文名非 Unknown） |
| DBC-006 | 已加载 LQ dbc | 回放真实 BLF，统计 Unknown 比例 | 约 68% 帧解码成功（其余为库外 J1939 PGN，属预期） |
| DBC-007 | 枚举信号（GearPosition） | 位级详情或监视面板查看 | 枚举信号物理值正确（非恒 0），Enum 列显示 P/R/N/D 文字 |

## 4. Graphic 绘图（GRAPH）

| ID | 前置条件 | 步骤 | 预期结果 |
|---|---|---|---|
| GRAPH-001 | 回放 demo.asc + DBC | 拖 EngineSpeed、Speed、GearPosition 到绘图区 | 三条曲线实时绘制；侧栏出现三行（色块/名称/Cur/Min/Max） |
| GRAPH-002 | 已加信号 | 重启应用 → 重新加载同 DBC | 绘图信号自动恢复，颜色与上次一致 |
| GRAPH-003 | 已加信号 | 侧栏取消勾选 → 再勾选 | 曲线隐藏/恢复，数据不丢失 |
| GRAPH-004 | 已加信号 | 侧栏右键 Remove；双击色块换色 | 信号移除；颜色即时更新并保持到下次启动 |
| GRAPH-005 | 已加信号 | 点 Lanes | 每信号独立泳道，X 联动；GearPosition 泳道 Y 轴显示 P/R/N/D 文字且为阶梯线 |
| GRAPH-006 | Lanes 模式 | 添加 10 个信号 | 泳道区可滚动，各泳道 Y 独立缩放 |
| GRAPH-007 | 任意模式 | 移动鼠标到曲线 | 十字光标跟随，读数行显示各信号当前值+单位 |
| GRAPH-008 | 任意模式 | Meas → 拖动两条虚线 | 读数行显示 Δt 与每信号 Δy；Lanes 模式虚线全泳道同步 |
| GRAPH-009 | 数据超窗口 | 拖动视图 → 观察 Follow | 手动操作后 Follow 自动取消勾选；重新勾选恢复跟随 |
| GRAPH-010 | 回放完成 | Fit | X 轴显示全部 0-60s 数据（不得只显示最后窗口段） |
| GRAPH-011 | 任意状态 | Base 切 Absolute | X 轴显示 HH:MM:SS 墙钟刻度（相对日志回退为秒数，不空白） |
| GRAPH-012 | 有曲线 | PNG 导出 | PNG 文件内容为当前视图（Overlay/Lanes 均支持） |
| GRAPH-013 | 有曲线 | CSV 导出 | CSV 首行 timestamp+信号名，数据行时间戳并集、无值留空 |
| GRAPH-014 | Zoom 模式 | 框选一段区间 | 视图缩放到框选范围；取消 Zoom 恢复平移 |
| GRAPH-015 | 高频数据 | cangen -g 1 -I 64 -L 8 -D r（约1000fps）+ 绘图 | UI 保持响应，绘图无死锁（降采样生效） |
| GRAPH-016 | 已加 4+ 信号 | 点 Free → New Tile → 拖 2 个信号到 tile；再拖 2 个到空白区 | 两个浮动窗口各自显示本组曲线；空白区拖放自动新建 tile |
| GRAPH-017 | Free 模式有 tile | 拖动 tile 标题栏移动、拖边角缩放、点 Tile/Cascade | 窗口自由布局；Tile 平铺整齐、Cascade 层叠 |
| GRAPH-018 | Free 模式 | 把某信号从一 tile 拖到另一 tile | 信号移动到新 tile（单 tile 归属），旧 tile 移除该曲线 |
| GRAPH-019 | Free 模式 | 关闭某 tile ✕ | tile 关闭，信号仍在绘图列表（Overlay/Lanes 仍可见） |
| GRAPH-020 | Free 模式自定义布局后 | 重启应用并加载同 DBC | tile 数量/信号分组/位置尺寸全部恢复 |

## 5. 录制与回放（PLAY）

| ID | 前置条件 | 步骤 | 预期结果 |
|---|---|---|---|
| PLAY-001 | 连接 vcan0 有流量 | Ctrl+R 选 ASC → 录 10s → 停止 | ASC 文件可被 CANalyzer/CANoe 打开，帧数吻合 |
| PLAY-002 | 同上 | 格式选 BLF 录制 | BLF 可回放，时间戳/通道保留 |
| PLAY-003 | 无 | Ctrl+P 选 demo.asc | 时间轴出现（0-60s 密度图），进度条推进，Trace/绘图跟随 |
| PLAY-004 | 回放中 | Playback Options 设 5x | 回放速度约 5 倍（12s 播完 60s 日志） |
| PLAY-005 | 回放中 | 工具栏 Pause → Step ×5 | 暂停成功；每 Step 精确推进 1 帧（Trace/绘图各加一帧） |
| PLAY-006 | 回放中 | Options 设 Loop + 次数 3 + 间隔 1s | 完整播放 3 遍后自动停止，间隔约 1s |
| PLAY-007 | 回放中 | 时间轴拖选 20s-35s 区间 | 回放跳转到 20s 继续，绘图 X 聚焦 20-35s，Follow 自动关 |
| PLAY-008 | 真实 BLF（27min） | Ctrl+P 加载 | 约 7s 完成加载；时间轴 0-1627s；seek t=400 落点误差 <0.1s |
| PLAY-009 | 真实 BLF + 50x | 高速回放 60s | 无卡顿丢帧（Trace 截断正常），统计速率符合预期 |
| PLAY-010 | 连接 vcan0 接收实时数据 + 已绘图 | 再启动回放 demo.asc | 实时曲线保持亮色，回放曲线暗色影子叠加，时间轴各自从 0 对齐；停止回放后影子保留可查 |
| PLAY-011 | 回放过 epoch 时间戳日志 | 查看 Trace 首帧时间戳 | 显示 0.000000（归一化），悬停显示原始绝对时间 |
| PLAY-012 | 无 | Tools → Channel Mapping 加 0→2 → 回放 | Trace 通道列显示 3（CH2+1）；重启应用映射仍在 |
| PLAY-013 | 无 | 回放不存在/损坏文件 | 提示无消息或失败，不崩溃 |
| PLAY-014 | 回放 demo.asc | 观察 Log Signals 面板 | 自动分析完成：18 个信号，帧数精确（EngineSpeed=601），含 sparkline |
| PLAY-015 | 回放真实 BLF | 观察 Log Signals 面板 | ≤10s 内列出 200+ 信号，帧数为估计值（~N），状态行提示采样比例 |
| PLAY-016 | Log Signals 有结果 | 双击某信号行 | 该信号加入绘图（带 DBC 单位/枚举元数据） |
| PLAY-017 | Log Signals 有结果 | 过滤框输入 `engspd`；多选后 Plot Selected | 过滤生效；选中信号批量加入绘图 |
| PLAY-018 | 分析大日志中 | 点 Cancel | 分析终止，按钮恢复，可重新 Analyze |

## 6. 信号监视与告警（WCH）

| ID | 前置条件 | 步骤 | 预期结果 |
|---|---|---|---|
| WCH-001 | 回放 demo.asc | 右键 SOC → Watch signal | Watch 表出现 SOC 行：值/单位/Min/Max/sparkline 实时更新 |
| WCH-002 | 已监视 | 观察 sparkline | 趋势折线随数据变化，最近点高亮 |
| WCH-003 | 已监视 SOC | Edit thresholds 设 75-78 | SOC=71 时值变红 + ALM 亮 + 状态栏告警；sparkline 变红 |
| WCH-004 | 告警中 | 数据回到范围内（或改阈值涵盖当前值） | 红色消除，ALM 灭；再次越限可重新触发 |
| WCH-005 | 已监视 | 右键 Remove from watch | 行移除，不再更新 |

## 7. 总线统计（STATS）

| ID | 前置条件 | 步骤 | 预期结果 |
|---|---|---|---|
| STATS-001 | 回放 demo.asc | Bus Statistics 面板 | 5 个 ID 行；EngineStatus 周期 100ms、VehicleSpeed 50ms、BatteryStatus 500ms（±1ms 容差） |
| STATS-002 | 回放中 | 汇总行 | Total 持续增长、Errors: 0、Rate 与日志速率吻合（约41msg/s @1x） |
| STATS-003 | 连接 vcan0 cangen | 状态栏 Load | 显示 Load% + msg/s；停止 cangen 后 1s 内回落 |
| STATS-004 | 任意 | Reset | 全部计数清零 |

## 8. ECU 节点仿真（SIM）

| ID | 前置条件 | 步骤 | 预期结果 |
|---|---|---|---|
| SIM-001 | 加载 example.dbc | Node Simulator: Node=Engine → Add → Start | EngineStatus 按 100ms 周期出现在 Trace（TX 蓝色）；TX 计数递增 |
| SIM-002 | 仿真中 | 双击 EngineSpeed Value 改 3000 | 下一周期起发送新值（绘图/监视同步 3000） |
| SIM-003 | 仿真中 | Expression 列写 `EngineSpeed / 1000`（OilPressure） | OilPressure 随 EngineSpeed 联动变化 |
| SIM-004 | 加载 LQ dbc | 添加 Vector_XXX 节点 | 39 个报文加载；周期列 10/20/50/100/200/500/1000ms 与 DBC 一致 |
| SIM-005 | 多节点 | 同时 Add 两个节点并 Start | 两节点并发发送，互不干扰 |
| SIM-006 | 仿真中（未连接总线） | 观察绘图 | 绘图/监视/统计均能看到仿真数据（离线演示闭环） |
| SIM-007 | 仿真中 | 取消勾选某报文 | 该报文停止发送，其余继续 |

## 9. 虚拟控件（CTRL）

| ID | 前置条件 | 步骤 | 预期结果 |
|---|---|---|---|
| CTRL-001 | 仿真节点已添加 | Controls → Add Control → Slider 绑 EngineSpeed (0-3000) | 出现滑条控件；拖动即改变发送值 |
| CTRL-002 | 已建 Slider + VehSpd 表达式关联 | 拖滑条到 2400 | VehSpd 曲线联动到 7.2（表达式生效） |
| CTRL-003 | 已建控件 | Toggle 控件切换 | 信号值在 ON/OFF 间切换，按钮文本同步 |
| CTRL-004 | 已建控件 | Button 按住/松开 | 按住写 ON 值，松开回 OFF 值 |
| CTRL-005 | 已建控件 | 保存项目 → 重启 → 打开项目 | 控件恢复且绑定有效 |

## 10. 事件规则与故障注入（RULE/FAULT）

| ID | 前置条件 | 步骤 | 预期结果 |
|---|---|---|---|
| RULE-001 | 仿真 Vector_XXX + 回放真实 BLF | 加规则: 触发 0x18FEF100, 条件 `CCVS1_WheelBasedVehSpd > 2.0`, set VCU_Status.VCU_ReadyStatus=1 | 回放经过超速段时规则触发（Fired 计数增长），ReadyStatus 置 1 |
| RULE-002 | 同上 | 加规则 action=send | 触发时指定帧出现在 Trace（TX） |
| RULE-003 | 条件不满足 | 回放低速段 | 规则不触发，Fired 不增 |
| FAULT-001 | 仿真中 | EEC1 右键 Inject fault → drop 100% | 该报文从 Trace 消失（绘图曲线停更），TX 计数仍增；Clear fault 后恢复 |
| FAULT-002 | 仿真中 | bitflip bit=3 rate=100% | 接收端解码值与设定值差一个 bit |
| FAULT-003 | 仿真中 | freeze | 信号值改不动（发送首次捕获值） |
| FAULT-004 | 仿真中 | outofrange（EngineSpeed DBC 上限 8000） | 发送值约 10000（超 DBC 范围），监视面板显示超限 |
| FAULT-005 | 仿真中 | cycle factor=2 | 该报文周期变为 2 倍 |
| FAULT-006 | 仿真中 | duration=3s 注入 drop | 3 秒后自动恢复发送，FAULT 标记消失 |
| FAULT-007 | 故障中 | 观察报文行 | 红色 FAULT 标记显示在故障报文行 |

## 11. 用户脚本（SCR）

| ID | 前置条件 | 步骤 | 预期结果 |
|---|---|---|---|
| SCR-001 | 回放 demo.asc + DBC | Scripts → Load examples/speed_watch.py | 日志视图滚动 High RPM / SOC 行；面板显示 running + 2 callbacks |
| SCR-002 | 已连接 vcan0 + 脚本运行 | 触发 EngineSpeed>4000 | vcan0 收到脚本发送的 0x200 帧；Trace 显示 TX |
| SCR-003 | 加载会抛异常的脚本 | 回放任意数据 | 面板 Errors 计数增长，10 次后自动禁用并标红；主程序和其他脚本不受影响 |
| SCR-004 | 脚本运行中 | Start/Stop 切换 | 停止后回调不再触发；启动恢复 |
| SCR-005 | 无 CyberRT 环境 | 加载 cyberrt_speed_validation.py 回放 demo.asc | stub 模式运行；卸载后生成 CSV+JSON 报告，pass_rate=1.0 |
| SCR-006 | 无 | 加载语法错误的 .py | 面板显示错误，不崩溃 |

## 12. 项目文件与配置（PROJ）

| ID | 前置条件 | 步骤 | 预期结果 |
|---|---|---|---|
| PROJ-001 | 配置好 DBC+绘图+Watch+通道映射+控件 | Ctrl+S 保存 demo.crsproj | 文件含 dbc_files/graphic/watch/controls/channel_map/window_state |
| PROJ-002 | 重启应用 | Ctrl+Shift+O 打开 | 全部恢复：DBC、绘图信号及颜色、Watch 及阈值、映射、控件、布局 |
| PROJ-003 | 项目引用的 DBC 被移走 | 打开项目 | 非模态提示缺失文件，其余正常恢复 |
| PROJ-004 | 保存过 3 个项目 | File → Recent Projects | 列出最近项目（最多 5 条，最新在前），点击可打开 |
| PROJ-005 | 修改绘图窗口/跟随/泳道/时间基 | 退出重启 | 视图设置保持（QSettings） |
| PROJ-006 | 任意 | View → Dark Theme 切换 | 界面/绘图主题即时切换，重启保持 |

## 13. 性能与稳定性（PERF）

| ID | 前置条件 | 步骤 | 预期结果 |
|---|---|---|---|
| PERF-001 | 真实 BLF 2M 帧 | 加载回放全程 | 加载 ≤10s；回放流畅；无内存暴涨（常驻 <1.5GB） |
| PERF-002 | cangen 1000fps + 绘图 6 信号 + Trace | 持续 5 分钟 | UI 响应正常，无死锁无崩溃，帧率稳定 |
| PERF-003 | 仿真 2 节点（78 报文含 10ms 周期） | 连续运行 10 分钟 | 无事件积压（Trace 增量稳定），CPU 占用稳定 |
| PERF-004 | 连续开关回放 20 次（不同日志） | 反复操作 | 无内存泄漏迹象，无线程残留（日志无异常） |
| PERF-005 | 高频下快速切换 Lanes/Overlay 50 次 | 连续切换 | 不崩溃，数据不丢失，视图范围保持合理 |

## 14. 健壮性（ROB）

| ID | 前置条件 | 步骤 | 预期结果 |
|---|---|---|---|
| ROB-001 | 无 | 启动即回放（未加载 DBC） | 正常回放原始帧，Unknown 报文名，不崩溃 |
| ROB-002 | 无 DBC | 拖信号/添加绘图 | 无法操作或有友好提示，不崩溃 |
| ROB-003 | 回放中 | 直接关闭应用 | 正常退出，线程回收，无 hang |
| ROB-004 | 仿真运行中 | 关闭应用 | 正常退出，仿真线程停止 |
| ROB-005 | 任意 | 反复加载/卸载 DBC 20 次 | 无崩溃，树显示正确 |
| ROB-006 | 长时间运行 | 挂机 1 小时（仿真+回放循环） | 无内存/句柄泄漏，日志无异常刷屏 |

## 15. CLI 模式（CLI）

| ID | 前置条件 | 步骤 | 预期结果 |
|---|---|---|---|
| CLI-001 | 无 | `python -m src.cli --mode extract --log tests/demo.asc --dbc resources/example.dbc --all -o /tmp/out.csv` | CSV 含全部信号时间序列，行数与日志吻合 |
| CLI-002 | 无 | extract 指定 `--signals "EEC1.EEC1_EngSpd"`（LQ 库） | 仅该信号列，数值正确（首值 ≈566 附近） |
| CLI-003 | vcan0 | `--mode record -c config/example_config.json` 运行 10s | 按配置输出 ASC 日志文件 |
| CLI-004 | 无 | `--mode playback -f tests/demo.asc --speed 2.0` | 终端打印进度并播完，无异常 |
| CLI-005 | 无 | 参数错误（缺文件） | 明确报错非 traceback 崩溃 |

---

## 附录 A：自动化回归对照

`scripts/regression_offscreen.py` 覆盖（对应上表 ID）：

| 自动化检查 | 覆盖 ID |
|---|---|
| demo log 全解码 | DBC-005 |
| DBC 元数据（unit/discrete/enum） | DBC-007, GRAPH-001 |
| 批处理摄取+运行统计+阶梯线 | GRAPH-001, GRAPH-005 |
| 泳道曲线/X 联动/DBC Y 范围 | GRAPH-005 |
| Fit All 全量数据 | GRAPH-010 |
| 测量光标 Δt/Δy + 泳道镜像 | GRAPH-008 |
| Trace 过滤 | TRC-002 |
| 在线叠加影子/纯回放主曲线 | PLAY-010 |
| 回放时间戳归一化 + 时间轴范围 | PLAY-008, PLAY-011 |
| 曲线性能选项 | PERF-002（部分） |
| 配置持久化往返 + 惰性 DBC 恢复 | GRAPH-002, PROJ-005 |

执行方式：

```bash
QT_QPA_PLATFORM=offscreen python scripts/regression_offscreen.py
# 预期输出: 11/11 checks passed
```

## 附录 B：已知限制（非缺陷）

1. 多路复用（Multiplexed）信号支持有限，复合信号可能解码不全
2. BLF 回放为全量加载内存，超大日志（>200MB）建议先 extract
3. OpenGL 加速默认关闭（个别驱动有渲染瑕疵），需手动开启并重启
4. 绘图信号缓冲 10000 点/信号，超长回放早期数据会滚出缓冲（可用 Fit 前先 Pause）
5. 故障注入 CRC 错误不适用 CAN 帧级（由控制器硬件生成）
6. 预置按键组（Power/Mode/档位模板）、仿真信号值 CSV 导入未实现（可用通用控件与表达式替代）
