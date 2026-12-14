# -*- coding: utf-8 -*-
"""M7 §8.2 真机清单的**本机环回替代版**（真 U盘↔云 未验证，如实标注）。

为什么有这个文件：设计稿 §8.2 的真机清单（U盘↔云）需要真云主机；本脚本把清单
[1][2][4][5][6][7][9][10][11] 项在**本机**用「真 HTTP + 真独立进程」跑一遍，
拿到真实输出（供 HANDOFF/RELEASE 引用）；[3][8] 引用离线套件结论，[12]（跨网
发现）与真机 U盘↔云 路径如实标「未验证」。它是**手工夹具**（下划线前缀，同
`_lang_dev_server.py`），不入 run_quick/run_tests 回归。

跑法（harness 根目录，约 20 秒）：
    python tests/_lang_manual_checklist.py
角色：
    cloud = 主（18821，桩 runner，lease=2s/cancel_poll=1s/audit=on）
    usb2  = 另一台服务器（18822，只为 [1] 互 ping）
    usbpoll = pull 客户端（独立进程跑 scripts/xlly_lang_poll.py）
    ops = 本脚本（驾驶位，名册里有云与 usb2）
"""
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

TMP = tempfile.mkdtemp(prefix="m7-checklist-")
TOKEN = "m7-checklist-token"
S1 = "m7-per-peer-secret"
CLOUD_PORT, USB2_PORT = 18821, 18822

DRIVER = os.path.join(TMP, "driver")
CLOUD = os.path.join(TMP, "cloud")
USB2 = os.path.join(TMP, "usb2")
USBPOLL = os.path.join(TMP, "usbpoll")

for d in (DRIVER, CLOUD, USB2, USBPOLL):
    os.makedirs(d, exist_ok=True)


def _cfg(d, self_name, peers, extra):
    lines = ["[agents]", "enabled = true", 'self_name = "%s"' % self_name,
             'token = "%s"' % TOKEN, 'peers = "%s"' % peers]
    for k, v in extra.items():
        if isinstance(v, bool):
            lines.append("%s = %s" % (k, "true" if v else "false"))
        elif isinstance(v, int):
            lines.append("%s = %d" % (k, v))
        else:
            lines.append('%s = "%s"' % (k, v))
    io.open(os.path.join(d, "config.toml"), "w", encoding="utf-8").write(
        "\n".join(lines) + "\n")


_cfg(CLOUD, "cloud", "ops@127.0.0.1:9, usbpoll@127.0.0.1:9",
     {"task_max_seconds": 60, "lease_seconds": 2, "cancel_poll_interval": 1,
      "audit": True})
io.open(os.path.join(CLOUD, "agents_lang.json"), "w", encoding="utf-8").write(
    json.dumps({"peers": [{"name": "ops", "host": "", "port": 8765,
                           "secret": S1, "enabled": True, "note": "驾驶位"}],
                "updated": "t"}, ensure_ascii=False))
_cfg(USB2, "usb2", "ops@127.0.0.1:9", {})
_cfg(USBPOLL, "usbpoll", "", {})


def _dev_env(data, name):
    env = dict(os.environ)
    env.update({"XLLY_DATA": data, "XLLY_AGENTS_TOKEN": TOKEN,
                "XLLY_LANG_TEST": "1", "XLLY_LANG_NAME": name,
                "PYTHONPATH": ROOT + os.pathsep + env.get("PYTHONPATH", ""),
                "PYTHONIOENCODING": "utf-8"})
    return env


def _start(data, name, port):
    code = ("import sys; sys.path.insert(0, %r);"
            "from tests._lang_dev_server import serve; serve(%d)" % (ROOT, port))
    p = subprocess.Popen([sys.executable, "-c", code], env=_dev_env(data, name),
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    for _ in range(100):
        try:
            urllib.request.urlopen("http://127.0.0.1:%d/v1/agents/lang/hello" % port,
                                   timeout=1).read()
            return p
        except Exception:
            time.sleep(0.05)
    return p


def _outbox(path):
    fp = os.path.join(path, "agents_lang_outbox.jsonl")
    rows = []
    if os.path.isfile(fp):
        for ln in io.open(fp, encoding="utf-8", errors="replace"):
            ln = ln.strip()
            if ln:
                try:
                    rows.append(json.loads(ln))
                except ValueError:
                    pass
    return rows


def _append_task(path, tid, text, to="usbpoll"):
    rec = {"id": tid, "to": to, "kind": "task", "text": text,
           "ts": time.strftime("%Y-%m-%d %H:%M:%S"), "status": "pending",
           "result": "", "attempts": 0, "max_attempts": 3, "lease_until": 0,
           "cancel_requested": False, "progress": []}
    with io.open(os.path.join(path, "agents_lang_outbox.jsonl"), "a",
                 encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def _run_poll(extra_env=None, timeout=30):
    env = _dev_env(USBPOLL, "usbpoll")
    env.update(extra_env or {})
    r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts",
                                                     "xlly_lang_poll.py"),
                        "127.0.0.1:%d" % CLOUD_PORT, "--once"],
                       env=env, capture_output=True, timeout=timeout)
    return r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace"), r.returncode


os.environ["XLLY_DATA"] = DRIVER
os.environ["XLLY_AGENTS_TOKEN"] = TOKEN
from xlly_harness import config as C                     # noqa: E402
from xlly_harness.agents_lang import registry as R       # noqa: E402
from xlly_harness.agents_lang import transport as T      # noqa: E402

C.AGENTS_LANG_SELF_NAME = "ops"

io.open(os.path.join(DRIVER, "agents_lang.json"), "w", encoding="utf-8").write(
    json.dumps({"peers": [
        {"name": "cloud", "host": "127.0.0.1", "port": CLOUD_PORT,
         "secret": S1, "enabled": True},
        {"name": "usb2", "host": "127.0.0.1", "port": USB2_PORT,
         "enabled": True}], "updated": "t"}, ensure_ascii=False))

proc_c = _start(CLOUD, "cloud", CLOUD_PORT)
proc_u = _start(USB2, "usb2", USB2_PORT)
cloud_peer = {"name": "cloud", "host": "127.0.0.1", "port": CLOUD_PORT,
              "secret": S1}
usb2_peer = {"name": "usb2", "host": "127.0.0.1", "port": USB2_PORT}


def show(label, obj):
    print("[%s] %s" % (label, obj))


try:
    print("== [1] 互 ping 两端在册 ==")
    r1 = T.ask(cloud_peer, kind="ping", text="在吗")
    print("  ops->cloud: ok=%s peer=%s via=%s 回信=%r err=%r"
          % (r1.get("ok"), r1.get("peer"), r1.get("via"),
             str((r1.get("reply") or {}).get("text"))[:40],
             str(r1.get("error"))[:80] if not r1.get("ok") else ""))
    r2 = T.ask(usb2_peer, kind="ping", text="在吗")
    print("  ops->usb2 : ok=%s peer=%s via=%s 回信=%r err=%r"
          % (r2.get("ok"), r2.get("peer"), r2.get("via"),
             str((r2.get("reply") or {}).get("text"))[:40],
             str(r2.get("error"))[:80] if not r2.get("ok") else ""))

    print("== [2] push 委托 + 桩结果 ==")
    r = T.delegate(cloud_peer, "把今天的日志总结一下", timeout=30)
    rep = r.get("reply") or {}
    print("  ok=%s queued=%s err=%r" % (r.get("ok"), r.get("queued"),
                                        str(r.get("error"))[:90]))
    print("  回复 extra=%s"
          % json.dumps(rep.get("extra") or {}, ensure_ascii=False)[:180])
    print("  回信正文=%r" % str(rep.get("text"))[:120])

    print("== [4] pull 取活（真跑 scripts/xlly_lang_poll.py --once）==")
    _append_task(CLOUD, "ck4", "盘点一下 data 目录大小")
    out, err, rc = _run_poll()
    print("  poll 输出：")
    for ln in out.splitlines():
        print("    " + ln)
    if err.strip():
        print("    [stderr] " + err.strip()[:200])
    tile = [x for x in _outbox(CLOUD) if x.get("id") == "ck4"]
    print("  云 outbox：status=%s result=%r"
          % (tile[0].get("status") if tile else None,
             str(tile[0].get("result"))[:80] if tile else None))

    print("== [5] 租约回收：跑到一半 kill -9 -> 过期重投 -> 完成 ==")
    count_file = os.path.join(TMP, "count5.txt")
    _append_task(CLOUD, "ck5", "这条活要跑 4 秒")
    env5 = _dev_env(USBPOLL, "usbpoll")
    env5.update({"XLLY_LANG_TEST_SLEEP": "4", "XLLY_LANG_TEST_COUNT_FILE": count_file})
    p = subprocess.Popen([sys.executable, os.path.join(ROOT, "scripts",
                                                       "xlly_lang_poll.py"),
                          "127.0.0.1:%d" % CLOUD_PORT, "--once"],
                         env=env5, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    time.sleep(2.5)
    p.kill()
    _ = p.communicate()
    mid = [x for x in _outbox(CLOUD) if x.get("id") == "ck5"]
    print("  kill 后：status=%s attempts=%s lease_until=%s"
          % (mid[0].get("status") if mid else None,
             mid[0].get("attempts") if mid else None,
             mid[0].get("lease_until") if mid else None))
    time.sleep(2.5)
    out, err, rc = _run_poll(extra_env={"XLLY_LANG_TEST_COUNT_FILE": count_file})
    for ln in out.splitlines():
        print("    " + ln)
    end = [x for x in _outbox(CLOUD) if x.get("id") == "ck5"]
    nlines = len(io.open(count_file, encoding="utf-8").readlines()) \
        if os.path.isfile(count_file) else 0
    print("  重取后：status=%s attempts=%s result=%r ｜ 桩完成计数=%d 行"
          % (end[0].get("status") if end else None,
             end[0].get("attempts") if end else None,
             str(end[0].get("result"))[:60] if end else None, nlines))

    print("== [6] 取消（未开工路径）：排队时已标取消 -> 不跑、回 cancelled ==")
    _append_task(CLOUD, "ck6", "这条活排队时就该被取消")
    rows = _outbox(CLOUD)
    for x in rows:
        if x.get("id") == "ck6":
            x["cancel_requested"] = True
    with io.open(os.path.join(CLOUD, "agents_lang_outbox.jsonl"), "w",
                 encoding="utf-8") as f:
        for x in rows:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    out, err, rc = _run_poll()
    for ln in out.splitlines():
        print("    " + ln)
    c6 = [x for x in _outbox(CLOUD) if x.get("id") == "ck6"]
    print("  结果：status=%s result=%r"
          % (c6[0].get("status") if c6 else None,
             str(c6[0].get("result"))[:60] if c6 else None))
    print("  注：跑中取消需要 runner 周期性调 check_inbox（真 agent 主循环会；"
          "桩不调），A-08 已测跑中取消。")

    print("== [7] 进度：post_progress -> 云 outbox progress 行 ==")
    _append_task(CLOUD, "ck7", "带进度上报的活", to="ops")
    _ = T.post_progress(cloud_peer, "ck7", "第一步：读文件", phase="run", step=1)
    _ = T.post_progress(cloud_peer, "ck7", "第二步：写摘要", phase="run", step=2)
    c7 = [x for x in _outbox(CLOUD) if x.get("id") == "ck7"]
    print("  progress=%s"
          % json.dumps((c7[0].get("progress") if c7 else None),
                       ensure_ascii=False)[:200])

    print("== [9] long-poll 有活即回（环回实测）==")
    _d9 = T.fetch_tasks(cloud_peer, limit=10, wait=0, timeout=10)
    print("  先清空队列：捞掉 %d 件旧活（含 [7] 的 ck7）" % len(_d9.get("tasks") or []))

    def _enq9():
        time.sleep(0.8)
        _append_task(CLOUD, "ck9", "0.8 秒后入队的活", to="ops")
    threading.Thread(target=_enq9, daemon=True).start()
    t0 = time.time()
    r9 = T.fetch_tasks(cloud_peer, limit=5, wait=3, timeout=10)
    dt = time.time() - t0
    _t9 = r9.get("tasks") or []
    print("  入队 0.8s -> fetch(wait=3) 用时 %.2fs，拿到 %d 件（任务 id=%s）err=%r"
          % (dt, len(_t9), (_t9[0].get("id") if _t9 else None),
             str(r9.get("error"))[:80] if not r9.get("ok") else ""))
    t0 = time.time()
    T.fetch_tasks(cloud_peer, limit=5, wait=0, timeout=10)
    print("  对照组 wait=0（没活时立即回）：用时 %.2fs" % (time.time() - t0))

    print("== [11] per-peer 子口令：对上能通 / 对不上 401 ==")
    r_ok = T.ask(cloud_peer, kind="ping", text="子口令正配")
    print("  正配：ok=%s" % r_ok.get("ok"))
    raw = json.loads(io.open(os.path.join(DRIVER, "agents_lang.json"),
                             encoding="utf-8").read())
    for p in raw["peers"]:
        if p["name"] == "cloud":
            p["secret"] = "WRONG-secret"
    io.open(os.path.join(DRIVER, "agents_lang.json"), "w",
            encoding="utf-8").write(json.dumps(raw, ensure_ascii=False))
    bad_peer = {"name": "cloud", "host": "127.0.0.1", "port": CLOUD_PORT,
                "secret": "WRONG-secret"}
    r_bad = T.ask(bad_peer, kind="ping", text="子口令错配")
    print("  错配：ok=%s error=%r" % (r_bad.get("ok"),
                                      str(r_bad.get("error"))[:100]))

    print("== [10] 审计：agents_lang_audit.jsonl（全量流量后）==")
    ap = os.path.join(CLOUD, "agents_lang_audit.jsonl")
    lines = io.open(ap, encoding="utf-8", errors="replace").readlines() \
        if os.path.isfile(ap) else []
    blob = "".join(lines)
    allow = len([x for x in lines if '"allow"' in x])
    deny = len([x for x in lines if '"deny"' in x])
    print("  行数=%d（allow=%d deny=%d）｜ 含群口令=%s ｜ 含子口令=%s"
          % (len(lines), allow, deny, TOKEN in blob, S1 in blob))
    for x in lines:
        if '"deny"' in x:
            print("  deny 行：" + x.strip()[:160])

    print("== [12] discovery 跨网：本机回环已验（M6 F-02），跨网/云不可验 ==")
finally:
    for p in (proc_c, proc_u):
        try:
            p.terminate()
            p.wait(timeout=5)
        except Exception:
            try:
                p.kill()
            except Exception:
                pass
print("TMP=" + TMP)
