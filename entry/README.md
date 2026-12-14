> 人工维护：2026-10-20（test-auditor）；自动骨架由 Lead 生成后人工校准。

# xlly-harness/entry —— harness 侧跨平台启动入口（薄壳）

## 职责
只负责"找到解释器并把参数转交给启动链"：Windows 的 `.bat` 优先盘上便携 `runtime/winpython`，
POSIX 的 `.sh/.command` 同样**盘上运行时优先**（`runtime/linux` / `runtime/macos`），
再退系统 `python3`（跳过 Windows 商店的假壳），最后 `exec "$PY" boot/bootstrap.py "$@"`。
[2026-11-09 修正] 此前 POSIX 侧只认系统 `python3`，盘上运行时形同虚设。
真正的解释器优先级、`PYTHONPATH`、数据根与模式派发在 `xlly-harness/xlly.sh` / `xlly.bat` 与 `boot/bootstrap.py`。

## 关键文件 / 入口表
| 文件 | 平台 | 作用 / 用法 |
|---|---|---|
| `run_windows.bat` | Windows | 便携 winpython 优先（含 `..\runtime` 回退）→ `%PYEXE% boot\bootstrap.py %*`；`chcp 65001` |
| `run_wui_windows.bat` | Windows | 全屏 WUI（浏览器工作台）：设 `TERM=xterm-256color`/`COLORTERM=truecolor` 后进 bootstrap |
| `run_linux.sh` | Linux | `bash entry/run_linux.sh [args]`；`runtime/linux/bin/python3*` → 系统 `python3`（跳过 WindowsApps 假壳）→ `exec "$PY" boot/bootstrap.py "$@"` |
| `run_macos.command` | macOS | 双击可用（FAT32 丢执行位时改 `bash entry/run_macos.command`）；`runtime/macos/bin/python3` → brew → 系统 `python3` |
| `run_termux.sh` | Android/Termux | shebang 指 Termux 前缀，惯例 `bash entry/run_termux.sh` |
| `run_ssh_tunnel.bat` / `run_ssh_tunnel.sh` | Win/POSIX | 内网机只跑界面：SSH 把 B 机 8765 映射过来。`.sh` 用法 `bash entry/run_ssh_tunnel.sh 10.1.36.42 xlly`（B 机需 `python run_server.py` + sshd） |
| `*.bak-1006-1715` | — | 历史备份，勿当入口 |

## 怎么跑
```bash
cd C:\xlly\xlly-portable\xlly-harness
entry\run_windows.bat                      # Windows 启动 bootstrap（自动挑界面）
bash entry/run_linux.sh                     # Linux
bash entry/run_ssh_tunnel.sh 10.1.36.42 xlly  # 内网机：只跑界面，模型调用在 B 机
```
**官方入口是 U 盘根目录的 4 个 `启动-*`**（`启动-Windows.bat`/`启动-Linux.sh`/`启动-macOS.command`/`启动-Termux.sh`），
它们委托到 `launchers/` 或 `xlly-harness/xlly.*`；本目录是"从 harness 内部直接起"的备用入口。

## 依赖与平台差异
- 零第三方依赖；Python 版本：Windows 便携运行时 3.12.8，POSIX 盘上运行时或系统 `python3` ≥ 3.10（README_CROSS_PLATFORM 口径）。
- Windows `.bat` 不得混用编码：本目录入口是 UTF-8（配套 `chcp 65001`），`run_tests.bat` / 网关 `start-windows.bat` 是 GBK；改动前先确认目标文件原编码，别整文件转码。POSIX `.sh` 用 bash 特性（`set -u`/数组）不保证 dash 可跑。
- SSH 隧道入口会写盘根 `.ssh-last`（不入库、不含密码），需要目标机 sshd 与本机 `ssh` 客户端。

## 相关测试
- `tests/launcher_cli_test.py`：在 U 盘上真跑 `xlly run/sessions`（非 Windows 时跳过 cmd 实测）。
- `tests/behavior_test.py`：启动参数/模式派发的行为覆盖。
- `tests/launcher_menu_standard_test.py` 的 T6 覆盖本目录与根 `entry/` 两份入口的
  「存在性 / 走 bootstrap / 参数透传 / 便携运行时优先」静态断言（2026-11-09 增补）；
  它只读文本，真跑仍需在目标平台手动验证一次。

## 坑 / 注意事项
1. 不要在 `entry/` 里加业务逻辑（薄壳原则）；要加先想清楚为什么不放 `xlly.sh`/`bootstrap.py`。
2. `run_windows.bat` 对 `runtime\winpython` 的探测顺序不能反（否则抓到宿主机系统 Python，`portable=False`，与手机端行为不一致）。
3. 根目录 `entry/` 是早期布局副本；[2026-11-09] 两份入口已对齐（同一探测顺序、同一参数透传），由 T6 守卫钉住，改一份必须同时改另一份。
4. `.command` 在 FAT32/exFAT 上经常没有执行位，文档里"双击"只是理想路径，真跑建议 `bash` 显式调用。

## 维护提示
入口只做解释器探测与转交；新增平台入口时同步更新根 `启动-*` 与 `launchers/README.md`，并保证失败时给出可照做的修法（缺 Python 装什么、缺运行时怎么补）。
