import subprocess
import shutil
import threading
from .. import logger


def run_action(rule, event):
    action = rule.get("action", "notify")
    params = rule.get("params") or {}
    fn = ACTIONS.get(action)
    if not fn:
        logger.log(f"未知 action：{action}")
        return
    try:
        fn(params, event)
    except Exception as e:
        logger.log(f"action {action} 失败：{e}")


def _format(text, event):
    from .triggers import format_template
    return format_template(text, event)


def _notify(params, event):
    title = _format(params.get("title", "Agent 事件"), event)
    content = _format(params.get("content", "{kind}"), event)
    if shutil.which("termux-notification"):
        subprocess.run(["termux-notification", "--title", title,
                        "--content", content[:300], "--id", "agent-evt"],
                       check=False, timeout=8)
    logger.log(f"NOTIFY {title}: {content}")


def _vibrate(params, event):
    if shutil.which("termux-vibrate"):
        subprocess.run(["termux-vibrate", "-d",
                        str(params.get("ms", 500))], check=False, timeout=8)


def _tts(params, event):
    text = _format(params.get("text", ""), event)
    if text and shutil.which("termux-tts-speak"):
        subprocess.run(["termux-tts-speak", text], check=False, timeout=8)


def _shell(params, event):
    cmd = _format(params.get("command", ""), event)
    if not cmd:
        return
    from ..utils.os_compat import shell_popen, popen_platform_kwargs
    argv, sh = shell_popen(cmd)
    subprocess.Popen(argv, shell=sh, **popen_platform_kwargs())


def _agent(params, event):
    prompt = _format(params.get("prompt", ""), event)
    if not prompt:
        return
    role = params.get("role", "general")

    def _run():
        from ..agents.orchestrator import run_one
        try:
            _, result = run_one({"task": prompt, "role": role, "id": "evt"})
            logger.log(f"AGENT action result: {result[:200]}")
            if params.get("notify_result", True) and shutil.which("termux-notification"):
                subprocess.run(["termux-notification",
                                "--title", f"事件：{event.kind}",
                                "--content", result[:300],
                                "--id", "agent-evt-result"], check=False, timeout=8)
        except Exception as e:
            logger.log(f"AGENT action error: {e}")

    threading.Thread(target=_run, daemon=True).start()


def _fleet_health(params, event):
    """[2026-10-17 新增·v2 M3] 编队体检：跑 scripts/xlly_dual_health.py --json 并汇报。

    **opt-in**：只有规则里显式写 action="fleet_health" 才会跑（默认没有任何 schedule）。
    params：
      · script      覆盖脚本路径（测试注入桩用；默认仓库内 scripts/xlly_dual_health.py）
      · local_only  true = 只跑本机（连不上 adb 的场景；默认 false，远端未取到如实说）
      · timeout     秒（默认 180）
    结论写收件箱（kind=fleet-health）+ 日志；跑不动就如实报错，不编数字。
    """
    import os
    import sys
    script = str(params.get("script") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "scripts", "xlly_dual_health.py"))
    if not os.path.isfile(script):
        logger.log(f"FLEET-HEALTH 脚本不存在：{script}")
        return
    argv = [sys.executable, script, "--json"]
    if params.get("local_only"):
        argv.append("--local-only")
    try:
        to = max(5, int(params.get("timeout") or 180))
    except (TypeError, ValueError):
        to = 180
    text = ""
    status = "ok"
    try:
        import json
        r = subprocess.run(argv, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=to)
        rep = json.loads(r.stdout or "{}")
        loc = rep.get("local") or {}
        rem = rep.get("remote") or {}
        text = "本机 %s/%s 通过" % (loc.get("passed", 0),
                                    int(loc.get("passed", 0)) + int(loc.get("failed", 0)))
        if rem.get("ok"):
            text += "；对端 %s/%s 通过" % (rem.get("passed", 0),
                                          int(rem.get("passed", 0)) + int(rem.get("failed", 0)))
        else:
            text += "；对端未取到（%s）" % (rem.get("reason") or "未知原因")
    except Exception as e:                                       # noqa: BLE001
        status = "error"
        text = "体检跑失败：%s: %s" % (type(e).__name__, e)
    logger.log("FLEET-HEALTH " + text[:400])
    try:
        from ..agents_lang import registry as _R
        _R.push_inbox({"ts": _R._now_str(), "kind": "fleet-health", "from": "events",
                       "text": text[:4000], "status": status})
    except Exception as e2:                                      # noqa: BLE001
        from ..quiet import note as _qnote
        _qnote(e2, "events/actions:_fleet_health inbox")


def _proactive(params, event):
    """主动提醒落地：outbox（可追溯）+ bus→SSE（界面立刻可见）。

    [2026-11-03 主动闸门接渠道] 规则写 `action = "proactive"` 时用这条：
    params: title（默认「主动提醒」）、content（默认事件 kind）。
    与 `notify` 的分工：notify 是「终端通知/手机通知」渠道，proactive 是
    「界面 + 可追溯出件箱」，且已过主动闸门（不会刷屏）。
    """
    title = _format(params.get("title", "主动提醒"), event)
    content = _format(params.get("content", "{kind}"), event)
    try:
        from . import channels as _ch
        _ch.push(title, content, data={"kind": getattr(event, "kind", ""),
                                       "rule": ""},
                 source="event")
    except Exception as e:                                       # noqa: BLE001
        from ..quiet import note as _qnote
        _qnote(e, "events/actions:_proactive")


ACTIONS = {
    "notify": _notify,
    "vibrate": _vibrate,
    "tts": _tts,
    "shell": _shell,
    "agent": _agent,
    "fleet_health": _fleet_health,
    "proactive": _proactive,
}
