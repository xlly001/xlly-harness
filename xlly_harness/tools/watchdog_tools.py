# -*- coding: utf-8 -*-
"""进度看门狗工具：让 agent 自己看「当前回合是不是卡住了」。

底层是 `boot/watchdog.py`（纯规则，不调模型）：只报告，不杀进程、不重启。
"""
from .registry import tool


@tool("progress_status",
      "查看当前回合的进度看门狗：在推进 / 卡步 / 进程已退出 / 空闲。"
      "返回步号、心跳年龄、最近工具；卡步时给处理建议（本工具只报告，不动进程）。",
      {"threshold": {"type": "integer",
                     "description": "可选：卡步阈值秒（默认 900，最小 30）"}},
      [])
def _progress_status(threshold=0):
    try:
        from ..boot import watchdog
    except Exception as e:                                   # noqa: BLE001
        return "[异常] 看门狗模块不可用：%s: %s" % (type(e).__name__, e)
    try:
        th = int(threshold or 0) or None
        res = watchdog.check(th)
        text = watchdog.describe(res)
        if res["state"] == "stalled":
            text += ("\n建议：确认该回合的工具是否卡死；可中断后由 boot/resume 续接。"
                     "（progress_status 只报告，不杀进程）")
        elif res["state"] == "leftover":
            text += "\n建议：进程已退出，重启后 boot/resume 会按 journal 续接。"
        return text
    except Exception as e:                                   # noqa: BLE001
        return "[异常] progress_status: %s: %s" % (type(e).__name__, e)
