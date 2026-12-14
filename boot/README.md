> 人工维护：2026-10-20（test-auditor）；自动骨架由 Lead 生成后人工校准。

# xlly-harness/boot —— 当前主启动链（U 盘主入口）

## 职责
`boot/bootstrap.py` 是跨平台启动器：解析参数 → 设备探测 → 运行时校验 → 配置合并 → 环境变量注入 →
首次运行向导 → 按模式派发（web / tui / serial）。`boot/adapters/` 是启动层的平台适配（设备终端/进程组差异）。
业务层平台适配以 `xlly_harness/platforms/`（4 平台、未知平台抛 `UnsupportedPlatformError`）为准，别混用。

## 关键文件 / 入口表
| 文件 | 作用 / 用法 |
|---|---|
| `bootstrap.py`（11,470B） | 主入口：`python boot/bootstrap.py [--mode auto|web|tui|serial]`；构造盘根路径、合并配置、注入 `XLLY_DATA`/`PYTHONPATH` |
| `device_probe.py`（3,006B） | 设备识别（串口/平台/缓存 `.device_cache`） |
| `runtime_check.py`（6,871B） | 运行时检查与依赖隔离（缺依赖时给可照做的修法） |
| `adapters/{__init__,base,windows,linux,macos,termux,mcu}.py` | 启动层平台适配：Windows `cmd.exe`/进程组，POSIX `setsid`/`nohup`，`mcu.py` 是 ESP32/STM32 阶段 4 骨架（"只作被控端"，未实现） |
| `bootstrap.py.bak-1006-1715` | 历史备份，勿当入口 |

## 怎么跑（真实命令）
```bash
cd C:\xlly\xlly-portable\xlly-harness
python boot/bootstrap.py                  # 自动挑界面（有 TTY + wui 可用时会挑 wui）
python boot/bootstrap.py --mode web       # 强制 Web 工作台
python boot/bootstrap.py --mode tui       # 强制全屏 TUI
```
从盘根进入时更常用的是：`启动-Windows.bat` / `bash 启动-Linux.sh` / `bash 启动-Termux.sh`（委托 `launchers/`→harness 入口），
或 `entry/run_windows.bat`（直接 `python boot/bootstrap.py`）。

## 依赖与平台差异
- 零第三方依赖；FAT32 无 venv，依赖隔离走 `PYTHONPATH=runtime/py-libs`。
- Windows 便携运行时 `runtime/winpython` 带 `python312._pth`，会覆盖 `sys.path`；`bootstrap.py:20-30` 显式把自己的目录加回 `sys.path`（否则 `import adapters` 在便携入口 ModuleNotFoundError）。
- 平台差异集中在 `adapters/`：Windows 进程组/终端、Termux wake-lock、macOS `open`、Linux `xdg-open`；`mcu` 仅在串口设备存在时可选。

## 相关测试
- `tests/smoke_test.py`（核心模块导入/工具注册）、`tests/import_all_modules_test.py`（全模块导入）、
  `tests/data_root_test.py`（数据根契约）、`tests/host_deps_test.py`（外部命令体检）。
- `tests/resume_test.py`、`reconnect_test.py` 在 FULL 组（真实等待超时，慢）。
- **boot 没有专属单测**：改 `bootstrap.py` 后至少跑 `python -c "import boot.bootstrap"` + smoke_test，再用目标平台入口真跑一次。

## 坑 / 注意事项
1. **根 `boot/` 与 `xlly-harness/boot/` 是两个不同目录**：`bootstrap.py`/`device_probe.py` 当前字节相同，但根 `runtime_check.py`（8,301B）是旧版、已与 harness 版（6,871B）分叉；改一处必须核对另一处，优先改 harness 版。
2. 启动链禁止重依赖/重导入（xlly.md §3b 的启动优化）：新增顶层 import 前先量 `scripts/xlly_startup_bench.py`。
3. 首次运行会写 `data/.first_run`、`.device_cache`；跨设备同步时不要把这些机器专属文件推给对端。
4. 启动失败必须给可照做的修法（缺 python/缺运行时/缺依赖分别怎么写），不要只抛 traceback。

## 维护提示
改 bootstrap/adapters 属于"启动链变更"：跑启动 benchmark 记录前后数字 + `python tests/run_quick.py` 里相关套件；
平台差异一律下沉到 `adapters/` 或 `xlly_harness/platforms/`，不要把 `platform.system()` 写进业务代码。
