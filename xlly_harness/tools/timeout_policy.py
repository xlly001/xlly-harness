# -*- coding: utf-8 -*-
"""工具超时预算的统一口径（2026-11-09 R136.64）。

三层执行者共用**同一套声明**，预算解析只认下面这个优先级：

    工具自申报 `@tool(timeout=N)`  >  `agent/parallel_tools._LONG_TOOL_TIMEOUTS`
    >  并行默认 `config.TOOL_TIMEOUT`（30s）  >  串行未声明 = 0（不套线程）

| 执行层 | 默认值 | 覆盖方式 | 超时后的返回 |
|---|---|---|---|
| 并行 `parallel_tools._run_one` | 30s | 自申报 > 长跑表 | `[超时] <tool> 超过 Ns 未返回` |
| 串行 `registry.execute` → `run_tool_body` | 0（不套线程） | 自申报 > 长跑表 | `[超时] 工具 <tool> 超过 Ns 未返回；任务仍在后台运行…` |
| 工具内部网络/子进程 | 工具自定 | 工具参数 `timeout=` | 也必须是 `[超时]` 前缀 |

【变更·2026-11-09 R136.70】串行层「0」的适用范围收窄为**交互式工具**
（`ask_user`/对话框/选文件等，见 `INTERACTIVE_TOOLS`）。其它串行工具在
agent 轮次内由 `agent/turn_budget.py` 的外层看门狗用
`serial_watchdog_limit()` 兜底，不再是「无上限」；`registry.execute` 的
历史行为本身不变（本轮不改该文件），变的是轮次层多了一道可中断观测点。
详见本文件末尾「串行工具外层看门狗」一节。

串行层为什么默认 0 而不是 30s：`registry.execute` 在主线程上跑，`ask_user` /
对话框一类工具依赖主线程阻塞等待输入；无条件套守护线程会改变这些工具的
线程语义（并给绝大多数毫秒级工具平白加一次线程创建）。所以串行层只对
**显式声明过预算**的工具套线程——这不是漏统一，而是有意的例外。

超时后的返回语义：
· 一律以 `TIMEOUT_PREFIX` 开头，`registry.result_ok` / 模型 / 日志都按前缀判失败；
· 必须说明「是放弃等待，不是强行中断」——Python 杀不掉线程；
· 不允许把超时混成普通 `[错误]` 或空字符串（那会让重试策略把超时当业务失败）。
"""
from __future__ import annotations

import socket
import subprocess

#: 所有工具超时回执的唯一前缀。
TIMEOUT_PREFIX = "[超时]"

# ── 长跑工具的等待上限（秒）──────────────────────────────────────
# [2026-11-10 下沉] 原表在 `agent/parallel_tools.py`，导致 tools 层为了读它
# 反向 import agent（`tools/timeout_policy.py::_longrun_timeout`、
# `tools/timeout_guard.py::tool_timeout_limit` 都是函数内 `from ..agent`）。
# 表中的工具名与秒数是**工具自身的预算事实**，归 tools 层；agent 需要时
# 向下取用（agent 4 > tools 2，方向正向）。
#
# 取值规则：**工具内部值 + 60 秒余量**（让工具自己先超时并给出它自己的错误，
# 而不是被 agent 层提前放弃）。证据在注释里逐条写明，并由
# `tests/tool_timeout_test.py` 对着各工具源码里的 `timeout=` 复核（防漂移）。
# 工具也可以在 `@tool(..., timeout=)` 里自己申报 —— 那个优先级更高。
LONG_TOOL_TIMEOUTS = {
    # 目录/文件同步：内部 timeout=1800（win_sync.py:57）
    "win_copy": 1860,
    # 全盘杀毒扫描：内部 timeout=900（win_admin.py:166/168）
    "win_defender": 960,
    # 以下内部 timeout=600
    "win_pkg": 660,          # win_admin.py:114 装机
    "win_clean": 660,        # win_clean.py:70 清理
    "win_dup": 660,          # win_search.py:110 找重复
    "win_zip": 660,          # win_file.py:113/120 打包
    "termux_backup": 660,    # android_sys.py:119 备份
    # 以下内部 timeout=300
    "win_big": 360,          # win_search.py:83 找大文件
    "audio_transcribe": 360,  # media.py:92/97 语音转写
    "smb_get": 360,          # pc_smb.py:220
    "smb_put": 360,          # pc_smb.py:249
    "pc_upload": 360,        # pc_link.py:391
    "pc_download": 360,      # pc_link.py:411
    "android_dialog": 360,   # android_more.py:291
    "pcrun_get": 360,        # pc_bootstrap.py:709
    "pcrun_put": 360,        # pc_bootstrap.py:739
    "pick_media": 360,       # media_picker.py:100 选图
    "pick_file": 360,        # media_picker.py:100 选文件
    # 以下内部 timeout=180
    "adb_pull": 240,         # device_link.py:218
    "adb_push": 240,         # device_link.py:236
}


def longrun_timeout(name):
    """长跑表里的值（秒）；表里没有返回 0。"""
    return float(LONG_TOOL_TIMEOUTS.get(name) or 0.0)


def is_timeout_error(exc):
    """判断异常是否是「超时」而不是普通业务错误。

    `socket.timeout` 在 Python 3.10+ 就是 `TimeoutError` 的别名；
    `urllib` 的连接超时有时被包成 `URLError(reason=TimeoutError|"timed out")`；
    `subprocess` 用独立的 `TimeoutExpired`（不是 `TimeoutError` 子类）。
    """
    if isinstance(exc, (TimeoutError, subprocess.TimeoutExpired)):
        return True
    reason = getattr(exc, "reason", None)
    if isinstance(reason, TimeoutError):
        return True
    if reason is not None and "timed out" in str(reason).lower():
        return True
    return False


def timeout_text(tool, seconds, detail=""):
    """生成统一超时回执（i18n key：`tool.timeout.body`）。

    i18n 缺条目时 `t()` 会原样返回 key（或以异常收场），两者都会让回执失去
    `[超时]` 前缀——那不是超时语义。所以这里带前缀兜底：拿到的译文不以
    `TIMEOUT_PREFIX` 开头就退回内置中文，保证 `result_ok()` 永远判失败。
    """
    try:
        seconds = "%.3g" % float(seconds)
    except (TypeError, ValueError):
        seconds = "?"
    body = ""
    try:
        from ..i18n import t
        body = t("tool.timeout.body", tool=tool, seconds=seconds)
        if not str(body).startswith(TIMEOUT_PREFIX):
            body = ""
    except Exception:                                        # noqa: BLE001
        body = ""
    if not body:
        body = "%s %s 超过 %s 秒未返回" % (TIMEOUT_PREFIX, tool, seconds)
    if detail:
        body = "%s：%s" % (body, detail)
    return body


# ── 串行工具外层看门狗（2026-11-09 R136.70）──────────────────────────
#: 交互式工具：必须留在调用线程等用户/权限，外层看门狗一律豁免。
#: 这是「串行未声明 = 0」唯一保留的适用面，其余串行工具交给
#: `agent/turn_budget.py` 的看门狗兜底。
INTERACTIVE_TOOLS = frozenset({
    "ask_user",
    "ask_raw",
    "ask_inline",
    "ask_dialog",
    "win_ask_dialog",
    "request_approval",
    "pick_file",
    "pick_media",
    "win_pick_file",
    "win_pick_media",
})

#: 串行工具在外层看门狗里的默认上限（秒）。0 表示不设（仅交互式工具会拿到
#: 这个值）。取 600s 的原因：它必须**明显长于**任何正常串行工具（编译、
#: 安装、长时间抓取都够用），只用来说明「不是没有上限」，真正的主力闸是
#: 单轮总时间预算（默认 900s）。
SERIAL_WATCHDOG_DEFAULT = 600.0


def is_interactive_tool(name):
    """是否是「等人」类工具（这些工具不套外层看门狗、不计入时间预算）。"""
    return str(name or "") in INTERACTIVE_TOOLS


def serial_watchdog_limit(name, default=None):
    """串行工具的外层看门狗上限（秒；0 = 不设）。

    优先级：交互式豁免(0)  >  工具自申报 `@tool(timeout=N)`
            >  `parallel_tools._LONG_TOOL_TIMEOUTS`  >  `default`。

    注意：这里返回的是**外层观测上限**，不会改变工具自身的超时实现；它只
    决定轮次层等多久后放弃等待。自申报值可能很长（如 `win_copy` 1860s），
    但轮次总时间预算（默认 900s）会在更早的位置把它截住。
    """
    if is_interactive_tool(name):
        return 0.0
    declared = _declared_timeout(name)
    if declared > 0:
        return declared
    longrun = _longrun_timeout(name)
    if longrun > 0:
        return longrun
    if default is None:
        default = SERIAL_WATCHDOG_DEFAULT
    try:
        return max(0.0, float(default))
    except (TypeError, ValueError):
        return 0.0


def _declared_timeout(name):
    """工具自申报的 `@tool(timeout=N)`；拿不到返回 0。"""
    try:
        from .registry import TOOL_MAP
        fn = TOOL_MAP.get(name)
        val = getattr(fn, "_tool_timeout", None)
        return max(0.0, float(val)) if val else 0.0
    except Exception:                                        # noqa: BLE001
        return 0.0


def _longrun_timeout(name):
    """长跑表里的值；拿不到返回 0。"""
    try:
        return max(0.0, longrun_timeout(name))
    except Exception:                                        # noqa: BLE001
        return 0.0
