# -*- coding: utf-8 -*-
"""主动提醒的**落点渠道**（2026-11-03）：把「该开口了」变成用户真的能看到的东西。

背景：主动闸门（agents/proactive.py + events/triggers.py 的 `proactive: true`）
只做了「该不该行动」的判定与记账；`_fire` 之后执行的是规则自己的 action
（notify/shell/agent…）。桌面上没有一条「把主动提醒送到界面」的路：
  · `notify` action 只会在有 termux-notification 时弹手机通知；
  · 触发引擎 publish 的 bus 事件，服务端 SSE 也读不到（两套队列互不相通）。

本模块是主动提醒的统一出口（无第三方依赖）：
  · **outbox**：追加到 `<数据根>/proactive_outbox.jsonl`（原子行、跨重启可查，
    后续接 IM/邮件等真渠道时从这里消费即可）；
  · **bus → SSE**：publish 一个 `proactive` 事件；服务端启动时注册的转发器会把它
    桥到 `/v1/events/stream`，已连接的 CLI/TUI/WebUI 立刻收到（见 server/app.py）；
  · 失败只留痕、绝不打断触发链路（渠道是旁路，不是回合的一部分）。

对外：push / read / clear / outbox_path
"""
from __future__ import annotations

import json
import os
import threading
import time

_LOCK = threading.RLock()
#: outbox 文件上限（超过就保留最近 200 行，防长跑无限膨胀）
MAX_BYTES = 512 * 1024
KEEP_LINES = 200
MAX_CONTENT = 2000
#: webhook 单次投递超时（秒）。失败**不重试**：主动提醒是旁路，
#: 重试风暴比漏一两条更伤（outbox 已落盘，可事后补偿）。
WEBHOOK_TIMEOUT = 5


def webhook_url():
    """可选 webhook 地址：config.toml `[agent].proactive_webhook` 优先，
    `XLLY_PROACTIVE_WEBHOOK` 环境变量兜底；空 = 关闭（默认）。"""
    try:
        from .. import config
        u = str(getattr(config, "PROACTIVE_WEBHOOK", "") or "").strip()
    except Exception:                                        # noqa: BLE001
        u = ""
    if u:
        return u
    try:
        return str(os.environ.get("XLLY_PROACTIVE_WEBHOOK", "") or "").strip()
    except Exception:                                        # noqa: BLE001
        return ""


def _post_webhook(rec):
    """把一条提醒 POST 给 webhook；返回 {sent, status|error|reason}，从不抛。

    安全：只允许 http/https（拒绝 file:// / ftp:// 等；也不想让配置项变成
    "读服务器上任意文件"的入口）。失败只留痕，不影响 outbox/界面。
    """
    url = webhook_url()
    if not url:
        return {"sent": False, "reason": "未配置"}
    low = url.lower()
    if not (low.startswith("http://") or low.startswith("https://")):
        return {"sent": False, "reason": "只支持 http(s) URL", "url": url}
    payload = json.dumps({"event": "proactive", **rec},
                         ensure_ascii=False).encode("utf-8")
    try:
        import urllib.request
        req = urllib.request.Request(
            url, data=payload,
            headers={"Content-Type": "application/json; charset=utf-8",
                     "User-Agent": "xlly-harness/proactive"})
        with urllib.request.urlopen(req, timeout=WEBHOOK_TIMEOUT) as r:
            status = int(getattr(r, "status", 200) or 200)
        ok = 200 <= status < 300
        if not ok:
            try:
                from ..quiet import note as _qnote
                _qnote(RuntimeError("webhook HTTP %d" % status),
                       "events/channels:webhook")
            except Exception:                                # noqa: BLE001
                pass
        return {"sent": ok, "status": status}
    except Exception as e:                                   # noqa: BLE001
        try:
            from ..quiet import note as _qnote
            _qnote(e, "events/channels:webhook")
        except Exception:                                    # noqa: BLE001
            pass
        return {"sent": False, "error": "%s: %s" % (type(e).__name__, e)}


def outbox_path():
    try:
        from .. import config
        return os.path.join(config.ROOT_DIR, "proactive_outbox.jsonl")
    except Exception:                                        # noqa: BLE001
        return os.path.join(os.getcwd(), "proactive_outbox.jsonl")


def _trim(path):
    try:
        if os.path.getsize(path) <= MAX_BYTES:
            return
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.writelines(lines[-KEEP_LINES:])
    except OSError:
        pass


def push(title, content, data=None, source="proactive"):
    """投递一条主动提醒：落 outbox + 发 bus 事件（服务端会桥到 SSE）。

    返回 {"outbox": bool, "delivered": int, "event": {...}}；任何异常都不抛。
    """
    rec = {
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "title": str(title or "主动提醒")[:200],
        "content": str(content or "")[:MAX_CONTENT],
        "source": str(source or "proactive"),
        "data": data if isinstance(data, dict) else {},
    }
    ok = False
    try:
        path = outbox_path()
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with _LOCK:
            _trim(path)
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                f.flush()
                try:
                    os.fsync(f.fileno())
                except OSError:
                    pass
        ok = True
    except Exception as _e:                                  # noqa: BLE001
        from ..quiet import note as _qnote
        _qnote(_e, "events/channels:push:outbox")
    delivered = 0
    try:
        from . import publish as _publish
        delivered = int(_publish("proactive", {
            "title": rec["title"], "content": rec["content"],
            "source": rec["source"], "data": rec["data"],
        }, source=rec["source"]) or 0)
    except Exception as _e:                                  # noqa: BLE001
        from ..quiet import note as _qnote
        _qnote(_e, "events/channels:push:bus")
    try:
        from .. import logger
        logger.log("PROACTIVE %s: %s" % (rec["title"], rec["content"][:200]))
    except Exception:                                        # noqa: BLE001
        pass
    # 可选外送：webhook 失败只留痕，不影响 outbox/界面/触发链路
    webhook = _post_webhook(rec)
    return {"outbox": ok, "delivered": delivered, "event": rec,
            "webhook": webhook}


def read(limit=20):
    """读最近 N 条主动提醒（新的在后）；坏行跳过，文件不存在返回 []。"""
    path = outbox_path()
    if not os.path.isfile(path):
        return []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except OSError:
        return []
    out = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict):
            out.append(rec)
    return out[-max(1, int(limit or 20)):]


def clear():
    """清空 outbox（测试/用户手动清理用）；返回是否真的删了。"""
    try:
        os.unlink(outbox_path())
        return True
    except OSError:
        return False
