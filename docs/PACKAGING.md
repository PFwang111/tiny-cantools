# CANalyzer 打包指南（Windows / Ubuntu 可执行文件）

使用 **PyInstaller** 把应用打成免 Python 环境的独立可执行文件。
**原则：在哪个平台上构建，就得到哪个平台的可执行文件**（Windows 上构建出 `.exe`，Ubuntu/WSL 上构建出 Linux ELF）。PyInstaller 不支持交叉编译。

---

## 1. 快速开始

### Ubuntu / Debian（含 WSL2）

```bash
cd tiny-cantools
packaging/build_linux.sh            # onedir 目录包（推荐，启动快）
packaging/build_linux.sh --onefile  # 单文件（便于分发，启动稍慢）
```

产物：

```
dist/CANalyzer/CANalyzer     # onedir：整个 dist/CANalyzer/ 目录一起分发
dist/CANalyzer               # onefile：单个可执行文件
```

运行：

```bash
./dist/CANalyzer/CANalyzer          # onedir
./dist/CANalyzer                    # onefile
```

分发给其他 Ubuntu 机器：onedir 整个目录打包 `tar czf canalyzer-linux.tar.gz -C dist CANalyzer`；目标机器需 glibc ≥ 构建机版本（建议在目标环境能用的**最低版本 Ubuntu** 上构建，如 Ubuntu 20.04，可覆盖 20.04/22.04/24.04）。

### Windows

> 必须在 Windows 上构建（不能在 WSL 里产出 exe）。

```bat
REM 1. 安装 Python 3.10+（勾选 Add to PATH）
REM 2. 在项目根目录执行：
pip install -r requirements.txt pyinstaller
packaging\build_windows.bat            REM onedir（推荐）
packaging\build_windows.bat --onefile  REM 单文件 CANalyzer.exe
```

产物：`dist\CANalyzer\CANalyzer.exe`（onedir，整目录分发）或 `dist\CANalyzer.exe`（onefile，单文件分发）。双击即用，无需安装 Python。

---

## 2. onedir vs onefile 怎么选

| | onedir（默认，推荐） | onefile |
|---|---|---|
| 启动速度 | 快（~2s） | 慢（~5-10s，先解压到临时目录） |
| 分发 | zip 一个目录 | 单个 exe/elf |
| 杀软误报 | 低 | 较高（自解压特征） |
| 调试 | 方便（可直接看依赖） | 不便 |

## 3. 包内容说明

打包自动包含：

- 全部应用代码与 Qt 运行时（PySide6/pyqtgraph）
- `resources/`（含 `example.dbc` 与演示日志 `demo.asc`）
- `examples/`（脚本示例，Scripts 面板可直接加载）
- python-can 常用后端：socketcan、virtual、slcan、serial、pcan、kvaser

**注意**：
- **PCAN / Kvaser / Vector 硬件**：打包只含 Python 绑定，目标机器仍需安装对应**厂商驱动**（PEAK PCAN-Basic、Kvaser CANlib、Vector XL Driver），这与 python-can 的要求一致。SocketCAN（Linux 内置）无额外依赖。
- 用户真实 DBC/日志不打入包内，由用户自行加载。

## 4. 构建排错

| 问题 | 处理 |
|---|---|
| 启动闪退无窗口 | 临时把 `packaging/canalyzer.spec` 中 `console=False` 改为 `True` 重新构建，从终端运行查看 traceback |
| `ModuleNotFoundError: can.interfaces.xxx` | 在 spec 的 `hiddenimports` 中补充对应后端 |
| 体积过大（当前 ~450MB） | 主要来自 PySide6/numpy；可在 spec `excludes` 追加不用的 Qt 模块（QtWebEngine 等已默认排除大部分），或改用 UPX（`upx=True`，需自行安装 upx） |
| onefile 被杀软拦截 | 换 onedir；或对 exe 做代码签名；或将哈希提交给杀软白名单 |
| Linux 目标机报 GLIBC_2.xx not found | 在更低版本 Ubuntu（或对应 manylinux 容器）里重新构建 |

## 5. 验证构建产物

```bash
# 无显示环境下冒烟（应打印 "CANalyzer started successfully"）
QT_QPA_PLATFORM=offscreen ./dist/CANalyzer/CANalyzer
```

有显示环境直接运行，按 `docs/USER_MANUAL.md` 1.2 节三分钟流程验收（加载 `resources/example.dbc` → 回放 `resources/demo.asc` → 拖信号绘图）。

## 6. 进阶：做成系统安装包（可选）

- **Ubuntu deb/AppImage**：onedir 产物 + 一个 `.desktop` 文件即可；AppImage 可用 `appimagetool` 套壳
- **Windows 安装程序**：用 [Inno Setup](https://jrsoftware.org/isinfo.php) 或 NSIS 把 onedir 目录打包成安装向导，自动创建桌面快捷方式

需要时可以在后续版本补充这两类脚本。
