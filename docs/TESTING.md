# CANalyzer - SocketCAN 测试指南

> **文档版本**: v0.2.1
> **最后更新**: 2026-07-15
> **适用平台**: Linux (Ubuntu/Debian/CentOS)
> **关联文档**: [REQUIREMENTS.md](REQUIREMENTS.md) | [TODO.md](TODO.md)

---

## 1. 环境准备

### 1.1 硬件要求

| 项目 | 推荐配置 | 说明 |
|------|---------|------|
| 操作系统 | Ubuntu 22.04+ / Debian 12+ | 内核需支持 CAN 子系统 |
| 内核版本 | 5.10+ | `can` 和 `vcan` 模块 |
| CAN 接口 | USB-CAN 适配器 (如 PCAN-USB) | 或 SocketCAN 原生接口 |
| 内存 | 4GB+ | 录制/回放大文件时需要 |

### 1.2 检查内核支持

```bash
# 检查 CAN 模块是否已加载
lsmod | grep can
# 应看到: can, can_raw, can_dev, vcan 等

# 如果没有，加载模块
sudo modprobe can
sudo modprobe can_raw
sudo modprobe can_dev
sudo modprobe vcan

# 验证模块加载成功
ip link show | grep can
```

### 1.3 安装依赖

```bash
# 安装 python-can 和 SocketCAN 依赖
sudo apt-get update
sudo apt-get install -y can-utils

# 在 Python 虚拟环境中
pip install python-can cantools
```

---

## 2. 虚拟 CAN 接口 (vcan) - 无硬件测试

**推荐**: 开发和测试阶段使用 `vcan`（虚拟 CAN），无需物理硬件。

### 2.1 创建 vcan 接口

```bash
# 创建 vcan0 接口
sudo ip link add dev vcan0 type vcan
sudo ip link set up vcan0

# 验证
ip link show vcan0
# 应看到: <NOARP,UP,LOWER_UP> ... vcan0

# 创建多个虚拟通道（多通道测试）
sudo ip link add dev vcan1 type vcan
sudo ip link set up vcan1
```

### 2.2 删除 vcan 接口

```bash
sudo ip link delete vcan0
sudo ip link delete vcan1
```

### 2.3 设置开机自动创建 vcan（可选）

```bash
# 创建 systemd 服务
sudo tee /etc/systemd/system/vcan0.service > /dev/null <<EOF
[Unit]
Description=Virtual CAN interface vcan0
After=network.target

[Service]
Type=oneshot
ExecStart=/sbin/ip link add dev vcan0 type vcan
ExecStart=/sbin/ip link set up vcan0
ExecStop=/sbin/ip link delete vcan0
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl enable vcan0
sudo systemctl start vcan0
```

---

## 3. 物理 CAN 接口配置（SocketCAN 原生）

### 3.1 配置 CAN 接口（以 can0 为例）

```bash
# 假设 CAN 设备是 can0（通常是内置 CAN 或 USB-CAN 适配器）
sudo ip link set can0 type can bitrate 500000
sudo ip link set up can0

# 查看状态
candump can0 &
# 按 Ctrl+C 停止
```

### 3.2 常用 CAN 接口配置参数

```bash
# 500K 波特率（标准配置）
sudo ip link set can0 type can bitrate 500000

# 250K 波特率（J1939 常用）
sudo ip link set can0 type can bitrate 250000

# 1M 波特率（CAN FD）
sudo ip link set can0 type can bitrate 1000000 dbitrate 5000000 fd on

# 启用监听模式（不发送 ACK）
sudo ip link set can0 type can bitrate 500000 listen-only on

# 重启接口
sudo ip link set can0 down
sudo ip link set can0 up
```

---

## 4. 测试场景

### 4.1 场景 1: 录制 + 回放（最常用）

**目标**: 录制真实 CAN 数据，然后回放并验证解码。

```bash
# 步骤 1: 准备 vcan（无硬件）
sudo ip link add dev vcan0 type vcan
sudo ip link set up vcan0

# 步骤 2: 启动 CANalyzer GUI 录制
cd /path/to/canalyzer
source venv/bin/activate
python -m src
# 在 GUI 中: Connection → Interface: socketcan, Channel: vcan0, Bitrate: 500000
# 点击 Connect，然后 Start Recording

# 步骤 3: 在另一个终端发送测试报文（模拟真实数据）
cansend vcan0 123#DEADBEEF
# 或使用 candump 生成数据
# 或使用 BLF 文件回放
```

**使用 can-utils 发送测试数据**:

```bash
# 发送标准帧（11 位 ID）
cansend vcan0 123#DEADBEEF

# 发送扩展帧（29 位 ID，J1939）
cansend vcan0 18FF0000#0102030405060708

# 发送 CAN FD 帧（64 字节数据）
cansend vcan0 123##DEADBEEF00112233

# 批量发送（用于压力测试）
while true; do cansend vcan0 123#$(openssl rand -hex 8); sleep 0.01; done
```

### 4.2 场景 2: BLF 文件回放（通过 SocketCAN 发送）

**目标**: 将录制的 BLF 文件通过 SocketCAN 回放到总线。

```bash
# 方法 1: 使用 CANalyzer CLI 回放
python -m src --mode playback \
    --input logs/LQA1-DynamicTest-0702.blf \
    --interface socketcan \
    --channel vcan0 \
    --speed 1.0

# 方法 2: 使用 canplayer（can-utils）
# 先将 BLF 转为 ASC（CANalyzer 另存为），然后:
canplayer -I vcan0 recording.asc

# 方法 3: 使用 python-can 脚本回放
python -c "
import can
from can import BLFReader

bus = can.Bus(interface='socketcan', channel='vcan0', bitrate=500000)
for msg in BLFReader('logs/LQA1-DynamicTest-0702.blf'):
    bus.send(msg)
    # 可选: 保持原始时间间隔
    # import time; time.sleep(msg.timestamp - prev_timestamp)
"
```

### 4.3 场景 3: 监控 + 验证（DBC 解码）

**目标**: 实时录制 CAN 数据并验证 DBC 解码。

```bash
# 步骤 1: 启动 GUI 并加载 DBC
python -m src
# File → Load DBC → 选择 dbc/LQ_CHCAN Matrix_500K_V1.0.dbc
# Connection → 配置 socketcan + vcan0
# 点击 Connect

# 步骤 2: 在另一个终端发送已知报文（验证解码）
# 示例: PGN 0xFF00 (65280), SA=0, DA=全局
# 29 位 ID: 0x18FF0000 (优先级=6, PGN=0xFF00, SA=0x00)
cansend vcan0 18FF0000#0102030405060708

# 步骤 3: 在 GUI 中查看 Trace View
# 应看到解码后的信号值（如 EngineSpeed, VehicleSpeed 等）
# 如果未解码，检查 DBC 是否包含该 PGN
```

### 4.4 场景 4: CLI 录制（服务器/守护模式）

**目标**: 无 GUI 环境下录制 CAN 数据。

```bash
# 准备配置文件 config.json
{
  "interface": "socketcan",
  "channel": "vcan0",
  "bitrate": 500000,
  "output_format": "blf",
  "output_dir": "./recordings",
  "auto_split": true,
  "split_size_mb": 100
}

# CLI 录制
python -m src --mode record --config config.json

# 在另一个终端发送测试数据
while true; do 
    cansend vcan0 18FF0000#$(openssl rand -hex 8)
    sleep 0.1
done

# 停止录制（Ctrl+C）
# 检查录制文件
ls -lh recordings/
```

### 4.5 场景 5: 多通道测试（Phase 2 准备）

```bash
# 创建多个 vcan 接口
sudo ip link add dev vcan0 type vcan
sudo ip link add dev vcan1 type vcan
sudo ip link set up vcan0
sudo ip link set up vcan1

# 验证双通道
candump vcan0 vcan1 &

# 发送不同通道的数据
cansend vcan0 123#AAAAAAA
sleep 0.5
cansend vcan1 456#BBBBBBBB
```

---

## 5. 故障排查

### 5.1 常见问题

| 问题 | 原因 | 解决方案 |
|------|------|---------|
| `ip link add: file exists` | vcan 已存在 | `sudo ip link delete vcan0` 后重建 |
| `Network is down` | 接口未 up | `sudo ip link set up vcan0` |
| `Permission denied` | 权限不足 | 使用 `sudo` 或加入 `can` 用户组 |
| `No such device` | 内核模块未加载 | `sudo modprobe vcan can can_raw` |
| `BLF 回放卡顿` | 回放引擎未缓冲 | 确认使用 `PlaybackEngine` 缓冲模式 |
| `DBC 解码失败` | PGN 不在 DBC 中 | 检查 DBC 覆盖范围，31.7% 未解码属正常 |
| `python-can 连接失败` | 接口名错误 | 确认使用 `socketcan` 而非 `socketcan_native` |

### 5.2 诊断命令

```bash
# 查看 CAN 接口统计
ip -s link show vcan0

# 实时监控报文（原始格式）
candump -L vcan0
# 输出格式: (timestamp) interface  ID#DATA

# 监控并过滤特定 ID
candump vcan0,123:7FF
# 只显示 ID 0x123（11 位掩码 0x7FF）

# 监控扩展帧
candump vcan0,18FF0000:1FFFFFFF
# 只显示 29 位 ID 0x18FF0000

# 统计报文频率
candump vcan0 | while read line; do echo $(date +%s); done | uniq -c

# 生成测试负载（1000 fps）
cangen -g 1 -v vcan0
# -g 1: 每 1ms 发送一帧
# -v: 显示发送的报文
```

### 5.3 性能测试

```bash
# 测试最大帧率（10000 fps 压力测试）
cangen -g 0.1 -I 123 -L 8 -v vcan0 &
# 持续发送，观察 CANalyzer 是否丢帧

# 查看 CAN 接口负载
watch -n 1 'ip -s link show vcan0'

# 检查是否有丢帧（TX errors）
ip -s link show vcan0 | grep -A 5 "TX:"
```

---

## 6. 自动化测试脚本

### 6.1 完整测试流程脚本

```bash
#!/bin/bash
# test_socketcan.sh - 完整 SocketCAN 测试流程

set -e

CAN_IF="vcan0"
DBC_FILE="dbc/LQ_CHCAN Matrix_500K_V1.0.dbc"
BLF_FILE="logs/LQA1-DynamicTest-0702.blf"

echo "=== CANalyzer SocketCAN 测试 ==="

# 1. 创建 vcan 接口
echo "[1/5] 创建 $CAN_IF ..."
sudo ip link add dev $CAN_IF type vcan 2>/dev/null || true
sudo ip link set up $CAN_IF
ip link show $CAN_IF | grep -q "UP" && echo "✓ $CAN_IF 已启动" || exit 1

# 2. 验证 DBC 加载
echo "[2/5] 验证 DBC 文件..."
python -c "import cantools; db = cantools.database.load('$DBC_FILE'); print(f'✓ DBC: {len(db.messages)} messages, {sum(len(m.signals) for m in db.messages)} signals')"

# 3. 验证 BLF 文件
echo "[3/5] 验证 BLF 文件..."
python -c "from can import BLFReader; msgs = list(BLFReader('$BLF_FILE')); print(f'✓ BLF: {len(msgs)} messages')" 2>/dev/null || echo "⚠ BLF 文件不存在或无法读取"

# 4. 发送测试报文
echo "[4/5] 发送测试报文..."
cansend $CAN_IF 18FF0000#0102030405060708
sleep 1

# 5. 监控验证
echo "[5/5] 监控报文（5秒）..."
timeout 5 candump -L $CAN_IF || true

echo "=== 测试完成 ==="
```

### 6.2 运行测试脚本

```bash
chmod +x test_socketcan.sh
./test_socketcan.sh
```

---

## 7. 守护模式测试（Phase 2 准备）

```bash
# 1. 配置守护模式
# 编辑 config/daemon.json
{
  "interface": "socketcan",
  "channel": "can0",
  "bitrate": 500000,
  "output_dir": "/var/log/canbus",
  "auto_split": true,
  "split_size_mb": 500,
  "retention_days": 7
}

# 2. 启动守护进程
python -m src --mode daemon --config config/daemon.json

# 3. 通过 Unix Socket 查询状态
# 在另一个终端
socat - UNIX-CONNECT:/tmp/canrecorder.sock
# 发送: {"cmd":"status"}
# 响应: {"status":"recording","frames":1234567,"file_size":"2.3GB"}

# 4. 停止录制
# 发送: {"cmd":"stop"}
```

---

## 8. 快速命令速查表

| 任务 | 命令 |
|------|------|
| 创建 vcan | `sudo ip link add dev vcan0 type vcan && sudo ip link set up vcan0` |
| 删除 vcan | `sudo ip link delete vcan0` |
| 发送标准帧 | `cansend vcan0 123#DEADBEEF` |
| 发送扩展帧 | `cansend vcan0 18FF0000#0102030405060708` |
| 监控报文 | `candump vcan0` |
| 带时间戳监控 | `candump -t A vcan0` |
| 过滤 ID | `candump vcan0,123:7FF` |
| 生成测试负载 | `cangen -g 1 vcan0` |
| 接口统计 | `ip -s link show vcan0` |
| GUI 启动 | `cd canalyzer && python -m src` |
| CLI 录制 | `python -m src --mode record --interface socketcan --channel vcan0` |
| CLI 回放 | `python -m src --mode playback --input test.blf --interface socketcan --channel vcan0` |

---

*此文档与项目代码同步更新，如有问题请参考 [REQUIREMENTS.md](REQUIREMENTS.md) 获取接口契约。*
