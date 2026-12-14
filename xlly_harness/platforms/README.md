# `xlly_harness/platforms` —— 四平台适配层（win/linux/macos/termux）：业务代码只调适配器

> 人工维护：2026-10-20（sec-auditor）；自动骨架由 Lead 生成后人工校准。

## 职责

把「平台差异」（起进程/杀进程/发通知/打开文件/路径规则/包管理）收口成四个适配器，
业务层只调 `get_platform_adapter()`。**边界**：本目录不做业务编排；识别不了平台时**明确报错**，
绝不回落到 POSIX 命令硬跑（历史事故根因）。

## 关键文件

| 文件/目录 | 行数 | 作用 |
|---|---|---|
| `base.py` | 419 | `BasePlatform` 抽象基类 + `UnsupportedPlatformError` |
| `__init__.py` | 120 | 注册表/探测/单例：`get_platform_adapter`、`detect_platform_key`、`safe_*`、`reset_cache` |
| `posix.py` | 88 | POSIX 家族共享实现（Linux/macOS/Termux 复用） |
| `win/adapter.py` | 子包 | `WindowsAdapter`（cmd.exe、DETACHED_PROCESS、taskkill、winpython 优先） |
| `linux/adapter.py`、`macos/adapter.py`、`termux/adapter.py` | 子包 | 各自的 `LinuxAdapter`/`MacOSAdapter`/`TermuxAdapter` |

## 入口与数据流

- 业务唯一姿势（`__init__.py:5-15`）：`from ..platforms import get_platform_adapter` →
  `get_platform_adapter().spawn_restart()` 等。
- 判定：`detect_platform_key()`（`__init__.py:61-74`）按 `sys.platform/os.name/PREFIX` 分出四类；
  判不出抛 `UnsupportedPlatformError`（`:70-74`）。
- 加载：`_REGISTRY`（`__init__.py:36-41`）`win/linux/macos/termux` → 模块+类名 → 单例缓存
  （`:85-105`）；测试用 `reset_cache()` 清缓存。

## 依赖方向（实测 import）

- 被谁 import（12+ 处，实测）：`agents_lang/{caps,fleet,registry,service}.py`、`arch/port.py`、
  `boot/{daemon,health,resume}.py`、`cli/{repl,upgrade_cmd}.py`、`config_loader.py`、`safety/self_guard.py`。
- 本目录 import：仅标准库 + 平台子包（**不 import tools/agent/cli**，保证底层可独立用）。

## 相关测试

`tests/agents_lang_caps_test.py`、`tests/ai_docs_test.py`（文档一致性）、`tests/arch_port_test.py`、
`tests/arch_port_multi_test.py`、`tests/health_cross_device_test.py`、`tests/static_scan_guard_test.py`
（扫描「业务层直接写平台判断」的回归）。

## 坑 / 注意事项

- **四平台必须集中**：业务代码禁止 `platform.system()`、禁止平台命令字面量（`__init__.py:12-15`）；
  `static_scan_guard_test.py` 会抓回归。新平台要同时加 `_REGISTRY`、适配器子包、文档。
- **判不出平台必须抛错**：`detect_platform_key` 的 `UnsupportedPlatformError` 是设计要求（`:70-74`），
  不要改成回退 POSIX——历史事故就是用错命令硬跑导致死循环失败。
- 单例缓存：`reset_cache()` 只给测试用（`:116-120`）；跨平台双跑（如 adb 远程目标）时不要依赖进程内缓存，
  用 `arch/port.py` 的远程路径。
- 本目录有一个陈旧备份 `base.py.bak-preflight-1003-1331`（实测存在），**不要 import 它**、也不要复制其内容
  当新实现；清理需主人手动执行。
- Windows 适配器里 `find_python` 会优先便携运行时（runtime/winpython），与 `boot/bootstrap.py` 的
  `bundled_python/find_python` 有重叠——改 Python 探测要两处一起看。

## 维护提示

改适配器接口先改 `base.py` 再改四实现（抽象方法缺实现要显式 `NotImplementedError`）；跑
`python tests/run_quick.py` 与 `python tests/static_scan_guard_test.py`；平台能力变化后跑
`python scripts/gen_ai_docs.py --write` 同步 `docs/ai/` 的事实。
