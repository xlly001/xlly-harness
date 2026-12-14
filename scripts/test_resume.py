# -*- coding: utf-8 -*-
"""验证 /resume 的核心逻辑：列会话、统计轮数、回放渲染。"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from xlly_harness.storage import sessions as ss   # noqa: E402
from xlly_harness.cli.inputbox import _user_box   # noqa: E402
from xlly_harness.ui import C                     # noqa: E402

ws = os.environ.get("XLLY_WS") or "default"
print("工作区 =", ws)
names = ss.list_sessions(ws)
print("会话数 =", len(names))
print()
print("=== 列表模式（/resume 无参数）===")
cur = ""
try:
    cur = ss.get_current_session(ws)
except Exception:
    pass
for i, n in enumerate(names[:12], 1):
    try:
        h = ss.load(ws, n) or []
    except Exception as e:
        print("  [!!] 读 %s 失败：%s" % (n, e))
        continue
    turns = sum(1 for m in h if m.get("role") == "user")
    first = ""
    for m in h:
        if m.get("role") != "user":
            continue
        c = str(m.get("content") or "")
        if c.startswith(("当前会话：", "当前会话:", "[系统", "（系统", "(系统")):
            continue
        first = c.replace("\n", " ")[:34]
        break
    try:
        ts = time.strftime("%m-%d %H:%M", time.localtime(
            os.path.getmtime(ss._path(ws, n))))
    except Exception:
        ts = "  --  --  "
    mk = "*" if n == cur else " "
    print("  [%s] %2d. %-16s %3d 轮  %s  %s" % (mk, i, n[:16], turns, ts, first))

print()
print("=== 回放模式（全量 + 计时，挑消息最多的会话压测）===")
import time as _t
_cand = []
for n in names:
    h = ss.load(ws, n) or []
    _cand.append((len(h), n, h))
_cand.sort(reverse=True)
for cnt, n, h in _cand[:2]:
    if not h:
        continue
    t0 = _t.time()
    buf = []
    n_user = n_asst = 0
    total_chars = 0
    for m in h:
        role = m.get("role")
        txt = str(m.get("content") or "")
        if not txt.strip():
            continue
        total_chars += len(txt)
        if role == "user":
            n_user += 1
            buf.append(_user_box(txt, tag="你"))
        elif role == "assistant":
            n_asst += 1
            for l in txt.split("\n"):
                buf.append(f"{C.GREEN}\u2588{C.RESET} {l}")
    out = "\n".join(buf)
    dt = _t.time() - t0
    print("会话 %s：" % n)
    print("  消息 %d 条（你 %d / agent %d），原始 %d 字符"
          % (len(h), n_user, n_asst, total_chars))
    print("  渲染后 %d 字符 / %d 行，耗时 %.3f 秒  <- 「一瞬间」的实测值"
          % (len(out), out.count("\n") + 1, dt))
    print("  开头 3 行预览：")
    for l in out.split("\n")[:3]:
        print("    " + l[:96])
    print()
