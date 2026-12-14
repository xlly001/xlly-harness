# `xlly_harness/capabilities/host` —— 宿主能力包（本机探测类工具）。

> 本说明由 `scripts/gen_dir_readmes.py（本文件位于 .eval-20261020/lead/，可复制进 scripts/）` 于 2026-10-20 自动生成（只读源码：模块 docstring / 文件清单 / import 图）。
> 目的：让接手的人先知道「这个目录负责什么、从哪进、依赖谁」；细节以源码与 `xlly-harness/docs/ai/` 为准。
> 可以手工改写本文件并去掉本段「自动生成」标记——生成器不会覆盖已存在的 README.md。

## 职责

宿主能力包（本机探测类工具）。

## 文件清单（12 个）

| 文件 | 行数 | 作用（docstring 首行） |
|---|---|---|
| `__init__.py` | 0 | — |
| `apps.py` | 385 | 应用与文件启动层：打开文件 / 打开网址 / 启应用 / 列已装软件 / 装包。 |
| `audio.py` | 231 | 系统音量控制（Windows / Linux / macOS，Android 降级）。 |
| `browser.py` | 167 | 浏览器控制：走 Chrome DevTools Protocol（CDP）。 |
| `guiauto.py` | 390 | 桌面自动化：键盘 / 鼠标 / 剪贴板 / 截屏 / 窗口列表。 |
| `notify.py` | 160 | 桌面通知与语音朗读（Windows / Linux / macOS，Android 降级）。 |
| `power.py` | 200 | 电源 / 会话控制：锁屏、睡眠、关机、重启、注销。 |
| `power_cmd.py` | 64 | delay -> 命令参数 的纯映射层（无 IO、无平台探测、无副作用）。 |
| `probe.py` | 264 | 主机探测：识别当前操作系统与可用能力。 |
| `proc.py` | 175 | 跨平台进程 / 端口查询与控制。 |
| `sysinfo.py` | 296 | 系统信息：磁盘 / 内存 / 网络 / 开机时长 / 电池。 |
| `tools.py` | 348 | 桌面能力工具注册（Windows / Linux / macOS）。 |

## 对外入口 / 主要符号（静态）

- 类：无（或非 Python 目录）
- 顶层函数 99 个；代表：`_as_quote`、`_dispatch`、`_done`、`_esc`、`_g`、`_gate`、`_hint`、`_installer_chain`、`_m`、`_mb`、`_mem_line`、`_missing`、`_num`、`_ps`、`_ps_quote` …

## 依赖方向（静态，基于 import 图）

- 本目录（子包）import 了：`tools`、`utils`
- 被这些子包 import：（无）

## 相关测试

- `tests/host_deps_test.py`

## 开发提示

- 数据根由 `config.XLLY_DATA` / `config.ROOT_DIR` 决定；不要在模块里写死盘符或 `~/.xlly_harness`。
- 错误处理优先接入 `quiet.note()`，库代码不打 `print`；吞异常要留可观测线索。
- 改动前先读根目录 `xlly.md` / `xlly-harness/AGENTS.md` 的硬约束与 `xlly-harness/docs/ai/` 的生成事实表。
- 本目录共 12 个 Python 文件、约 2680 行；改完跑 `python tests/run_quick.py`（离线快组）。

---

*生成器只做静态摘要（不含代码细节与密钥）；如与源码冲突，以源码为准。*
