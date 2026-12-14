# -*- coding: utf-8 -*-
"""agent's lang v2 · M3「编队观测」套件（E-01..05）。

覆盖（对应设计稿 docs/design/agents-lang/agents_lang_v2_design.md §5.3 与 §8.1）：
  E-01 /fleet 一屏：纯函数渲染（在线/离线/漂移/队列计数）+ 真 HTTP（在线行/死地址如实离线）
  E-02 扩展字段：peers 加 version/git/outbox_summary(+last_done_ts)/caps_age；hello 加 v=2
  E-03 轨迹合并：本机 delegate span + 远端 trace_fetch 按时间线合并；真 HTTP trace_fetch
  E-04 远端取不到：连不上/对端说"没有"都如实标注，不拿别的顶替
  E-05 fleet_health 动作：跑 --json 脚本 -> 结论进收件箱；跑不动如实报错（opt-in 注册）

全程离线、不调模型、不连外网。
运行：python tests/fleet_view_test.py
"""
import datetime
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-fleet-")
os.environ["XLLY_AGENTS_TOKEN"] = "fleet-secret-m3"

from xlly_harness.agents_lang import caps as CAPS          # noqa: E402
from xlly_harness.agents_lang import fleet as F            # noqa: E402
from xlly_harness.agents_lang import registry as R         # noqa: E402
from xlly_harness.agents_lang import transport as T        # noqa: E402
from xlly_harness.trace import recorder as REC             # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


# ── 设备夹件（与 caps/reliable 同款：独立进程 + 独立 XLLY_DATA）──
def _write_cfg(data_dir, self_name, peers, token):
    os.makedirs(data_dir, exist_ok=True)
    lines = ["[agents]", "enabled = true", 'self_name = "%s"' % self_name,
             'token = "%s"' % token, 'peers = "%s"' % peers, "task_max_seconds = 20"]
    with open(os.path.join(data_dir, "config.toml"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


class _Device:
    def __init__(self, name, port, root, accept_from=""):
        self.name, self.port, self.root = name, port, root
        self.data = os.path.join(root, name)
        self.proc = None
        self.token = os.environ.get("XLLY_AGENTS_TOKEN", "")
        self.accept_from = accept_from

    def __enter__(self):
        peers = ("%s@127.0.0.1:9" % self.accept_from) if self.accept_from else ""
        _write_cfg(self.data, self.name, peers, self.token)
        env = dict(os.environ)
        env.update({"XLLY_DATA": self.data, "PORT": str(self.port),
                    "XLLY_AGENTS_TOKEN": self.token, "XLLY_LANG_TEST": "1",
                    "XLLY_LANG_NAME": self.name,
                    "PYTHONPATH": ROOT + os.pathsep + env.get("PYTHONPATH", ""),
                    "PYTHONIOENCODING": "utf-8"})
        code = ("import sys; sys.path.insert(0, %r);"
                "from tests._lang_dev_server import serve; serve(%d)"
                % (ROOT, self.port))
        self.proc = subprocess.Popen([sys.executable, "-c", code], env=env,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        for _ in range(80):
            try:
                urllib.request.urlopen(
                    "http://127.0.0.1:%d/v1/agents/lang/hello" % self.port,
                    timeout=1).read()
                break
            except Exception:
                time.sleep(0.05)
        return self

    def __exit__(self, *a):
        try:
            self.proc.terminate()
            self.proc.wait(timeout=5)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass
        return False


# ── E-01 渲染：纯函数（不连网，钉住每一行）────────────────────
def e01_render_pure():
    print("\n[E-01] /fleet 一屏：纯函数渲染（在线/离线/漂移/队列计数）")
    rep = {"ok": True,
           "self": {"name": "me", "platform": "win", "role": "master",
                    "version": "0.29.0", "git": "abc1234",
                    "outbox": {"pending": 1, "delivered": 0, "done": 2, "error": 0,
                               "failed": 0, "cancelled": 0,
                               "last_done_ts": "2026-10-17 09:12:01"},
                    "caps_age": 5.0},
           "peers": [
               {"name": "cloud", "online": True, "error": "",
                "info": {"name": "cloud", "platform": "linux", "version": "0.29.0",
                         "git": "abc1234", "role": "worker", "v": 2},
                "remote": {"ok": True, "role": "worker",
                           "outbox_summary": {"pending": 0, "delivered": 0, "done": 12,
                                              "error": 0, "failed": 0, "cancelled": 0,
                                              "last_done_ts": "2026-10-17 09:12:33"}},
                "remote_error": "", "caps": None, "caps_age": None, "drift": ""},
               {"name": "box", "online": False,
                "error": "连不上 http://box:8765（超时）", "info": {}, "remote": None,
                "remote_error": "", "caps": None, "caps_age": 7200.0, "drift": ""},
               {"name": "old", "online": True, "error": "",
                "info": {"name": "old", "platform": "linux", "version": "0.28.0",
                         "role": "worker"},
                "remote": None, "remote_error": "读不到对端名册（连不上或签名被拒）",
                "caps": None, "caps_age": None,
                "drift": "版本漂移：本机 0.29.0 (abc1234) vs 对端 0.28.0"},
           ]}
    lines = F.render_lines(rep)
    txt = "\n".join(lines)
    check("E-01 头部：我是/版本(git)/角色/名册 n 台/本地队列计数",
          "我是 me（win）" in txt and "0.29.0 (abc1234)" in txt and "master" in txt
          and "名册 3 台" in txt and "本地队列 p1" in txt, lines[0])
    check("E-01 在线行：● 名 平台 在线 版本 角色 busy + 队列计数 + 最近完成",
          "● cloud linux 在线 0.29.0 (abc1234) worker busy=— ｜ "
          "队列 p0 d0 done12 fail0 最近 09:12 完成" in txt, txt)
    check("E-01 离线行：○ 名 离线（原因）+ 上次联系（能力缓存）",
          "○ box 离线（连不上 http://box:8765（超时））" in txt
          and "上次联系 2 小时前（能力缓存）" in txt, txt)
    check("E-01 读不到队列如实写「看不到」（不编 0）",
          "old" in txt and "队列 看不到（读不到对端名册（连不上或签名被拒））" in txt, txt)
    check("E-01 漂移提示单独一行带 (!)",
          any(l.strip().startswith("(!)") and "版本漂移" in l for l in lines), lines)
    check("E-01 空名册：只给指引不硬凑",
          "没有别的设备" in "\n".join(F.render_lines(
              {"self": {"name": "me", "platform": "win"}, "peers": []})), "")


# ── E-02 outbox_counts：纯函数 ────────────────────────────────
def e02_outbox_counts():
    print("\n[E-02] outbox_counts：六状态计数 + 最近完成时间")
    c0 = R.outbox_counts()
    check("E-02 空队列 -> 全 0 且 last_done_ts=None",
          all(c0.get(k) == 0 for k in ("pending", "delivered", "done", "error",
                                       "failed", "cancelled"))
          and c0.get("last_done_ts") is None, c0)
    rec1 = R.queue_task("ghostbox", "计数用一")
    rec2 = R.queue_task("ghostbox", "计数用二")
    check("E-02 连发两条 id 不撞（粗时钟机器上曾撞：同一秒同尾号）",
          rec1.get("id") != rec2.get("id"), (rec1.get("id"), rec2.get("id")))
    R.put_result(rec1["id"], "结果一", "done")
    c1 = R.outbox_counts()
    check("E-02 pending=1 / done=1", c1.get("pending") == 1 and c1.get("done") == 1, c1)
    check("E-02 last_done_ts 如实带出（有完成才有）",
          bool(c1.get("last_done_ts")) and len(str(c1["last_done_ts"])) >= 16, c1)


# ── E-01b/E-02b 真 HTTP：hello v=2 + peers 扩展 + 一屏渲染 ────
def e12_real_http(root):
    print("\n[E-01b/E-02b] 真 HTTP：在线行/死地址离线/hello v=2/peers 扩展齐全")
    with _Device("devfleet", 18792, root, accept_from=R.self_name()):
        R.upsert("devfleet", "127.0.0.1", 18792)
        R.upsert("gonebox", "127.0.0.1", 19998)
        rep = F.collect(timeout=5)
        by = {p["name"]: p for p in rep["peers"]}
        dev = by.get("devfleet") or {}
        check("E-01 真 HTTP：devfleet 在线（hello 打通）",
              dev.get("online") is True, dev.get("error"))
        info = dev.get("info") or {}
        check("E-02 hello 带 v=2/version/git/role",
              str(info.get("v")) == "2" and bool(info.get("version"))
              and "git" in info and "role" in info, info)
        rp = dev.get("remote") or {}
        check("E-02 peers 扩展字段齐全（version/git/outbox_summary/caps_age）",
              rp.get("ok") is True and "version" in rp and "git" in rp
              and "outbox_summary" in rp and "caps_age" in rp,
              sorted(rp.keys())[:12])
        osum = rp.get("outbox_summary") or {}
        check("E-02 outbox_summary 六状态 + last_done_ts",
              all(k in osum for k in ("pending", "delivered", "done", "error",
                                      "failed", "cancelled", "last_done_ts")), osum)
        gb = by.get("gonebox") or {}
        check("E-01 真 HTTP：死地址如实离线（带原因，不当在线）",
              gb.get("online") is False and bool(gb.get("error")), gb)
        txt = "\n".join(F.render_lines(rep))
        check("E-01 真 HTTP 渲染：在线行 + 离线行同屏",
              ("● devfleet" in txt and "在线" in txt and "○ gonebox 离线" in txt), txt)


# ── E-03 轨迹合并（桩）：本机 delegate span + 远端记录按 ts 合并 ──
def e03_trace_merge():
    print("\n[E-03] 轨迹合并：本机 delegate span + 远端 trace_fetch 按时间线")
    day = REC._today_dir()
    tid_local = "m3localtrace"
    rows = [
        {"type": "trace_start", "trace_id": tid_local, "name": "委托轮",
         "ts": "2026-10-17T10:00:00.000"},
        {"type": "span_start", "trace_id": tid_local, "span_id": "s1", "parent": None,
         "name": "agents_lang.delegate", "kind": "generic",
         "meta": {"peer": "devfleet", "task_id": "qtrace9"},
         "ts": "2026-10-17T10:00:01.000"},
        {"type": "span_end", "trace_id": tid_local, "span_id": "s1",
         "name": "agents_lang.delegate", "duration_ms": 120, "error": None,
         "ts": "2026-10-17T10:00:02.000"},
        {"type": "trace_end", "trace_id": tid_local, "status": "ok",
         "duration_ms": 2100, "ts": "2026-10-17T10:00:03.000"},
    ]
    with open(os.path.join(day, tid_local + ".jsonl"), "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    R.upsert("devfleet", "127.0.0.1", 18792)
    orig = T.fetch_trace

    def _stub(peer, task_id, timeout=None):
        return {"ok": True, "trace": {
            "trace_id": "m3remotetrace", "task_id": task_id,
            "records": [
                {"type": "trace_start", "trace_id": "m3remotetrace", "name": "整理截图",
                 "ts": "2026-10-17T10:00:04.500"},
                {"type": "event", "trace_id": "m3remotetrace", "name": "tool_call",
                 "data": {"name": "list_dir"}, "span_id": None,
                 "ts": "2026-10-17T10:00:05.000"},
                {"type": "trace_end", "trace_id": "m3remotetrace", "status": "ok",
                 "duration_ms": 800, "ts": "2026-10-17T10:00:05.300"}]}}

    T.fetch_trace = _stub
    try:
        lines = F.trace_lines("qtrace9")
    finally:
        T.fetch_trace = orig
    txt = "\n".join(lines)
    check("E-03 头部带两侧 trace id",
          tid_local in txt and "m3remotetrace" in txt, lines[:1])
    check("E-03 合并含两侧记录（[本地]/[远端] 标签）",
          "[本地]" in txt and "[远端]" in txt, txt)
    i_local = next((i for i, l in enumerate(lines) if "agents_lang.delegate" in l), -1)
    i_remote = next((i for i, l in enumerate(lines) if "整理截图" in l), -1)
    check("E-03 按 ts 合并成时间线（本地 10:00:01 在远端 10:00:04 之前）",
          0 <= i_local < i_remote, (i_local, i_remote))
    check("E-03 事件行带工具名（tool_call list_dir）",
          "tool_call" in txt and "list_dir" in txt, txt)


# ── E-03b 真 HTTP：trace_fetch（worker done 存档 -> 轨迹）──────
def e03b_trace_fetch_real(root):
    print("\n[E-03b] 真 HTTP：trace_fetch 取 worker 存档轨迹 / 没有如实回 None")
    with _Device("devtrace", 18793, root, accept_from=R.self_name()):
        day = str(datetime.date.today())
        dev_data = os.path.join(root, "devtrace")
        tp = os.path.join(dev_data, "traces", day)
        os.makedirs(tp, exist_ok=True)
        with open(os.path.join(tp, "wtrace77.jsonl"), "w", encoding="utf-8") as f:
            f.write(json.dumps({"type": "trace_start", "trace_id": "wtrace77",
                                "name": "远程活", "ts": "2026-10-17T10:00:04.500"},
                               ensure_ascii=False) + "\n")
            f.write(json.dumps({"type": "trace_end", "trace_id": "wtrace77",
                                "status": "ok", "duration_ms": 800,
                                "ts": "2026-10-17T10:00:05.300"},
                               ensure_ascii=False) + "\n")
        with open(os.path.join(dev_data, "agents_lang_done.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"tasks": {"qtrace9": {"status": "done", "trace_id": "wtrace77",
                                             "seconds": 1.2}}}, f)
        peer = {"name": "devtrace", "host": "127.0.0.1", "port": 18793}
        r = T.fetch_trace(peer, "qtrace9", timeout=5)
        tr = r.get("trace") or {}
        check("E-03b trace_fetch 拿到真轨迹（trace_id + 记录）",
              r.get("ok") is True and tr.get("trace_id") == "wtrace77"
              and len(tr.get("records") or []) >= 2, r)
        r2 = T.fetch_trace(peer, "nosuchtask", timeout=5)
        check("E-03b 没有的任务如实 trace=None + 原因（不编）",
              r2.get("ok") is True and r2.get("trace") is None
              and bool(r2.get("reason")), r2)


# ── E-04 远端取不到：如实标注，不拿别的顶替 ────────────────────
def e04_remote_gone():
    print("\n[E-04] 远端取不到：连不上/对端说没有 —— 都如实标注")
    R.upsert("devfleet", "127.0.0.1", 18792)
    orig = T.fetch_trace
    T.fetch_trace = lambda p, task_id, timeout=None: {"ok": False,
                                                      "error": "连不上（桩）"}
    try:
        txt = "\n".join(F.trace_lines("qtrace9"))
    finally:
        T.fetch_trace = orig
    check("E-04 连不上：头部标「远端 未取到」+ 行内给原因",
          "远端 未取到" in txt and "连不上（桩）" in txt and "不拿别的顶替" in txt, txt)
    check("E-04 连不上时不伪造 [远端] 记录", "[远端]" not in txt, txt)

    def _none(peer, task_id, timeout=None):
        return {"ok": True, "trace": None, "reason": "没有这条任务的轨迹（桩）"}

    T.fetch_trace = _none
    try:
        txt2 = "\n".join(F.trace_lines("qtrace9"))
    finally:
        T.fetch_trace = orig
    check("E-04 对端如实说「没有」-> 照抄原因，不当成连不上",
          "远端 未取到" in txt2 and "没有这条任务的轨迹（桩）" in txt2, txt2)


# ── E-05 fleet_health 动作（opt-in）：结论进收件箱 / 坏脚本如实报错 ──
def e05_fleet_health(root):
    print("\n[E-05] fleet_health 动作：--json 结论进收件箱；跑不动如实报错")
    from xlly_harness.events import actions as ACT
    check("E-05 动作已注册（opt-in：没规则就不会跑）",
          "fleet_health" in ACT.ACTIONS, list(ACT.ACTIONS))
    good = os.path.join(root, "stub_health_good.py")
    with open(good, "w", encoding="utf-8") as f:
        f.write("import json, sys\n"
                "sys.stdout.reconfigure(encoding='utf-8')\n"
                "print(json.dumps({'local': {'passed': 7, 'failed': 1},\n"
                "                  'remote': {'ok': False, 'reason': '没 adb'}},\n"
                "                 ensure_ascii=False))\n")
    ACT.ACTIONS["fleet_health"]({"script": good}, None)
    hit = next((x for x in R.read_inbox(6) if x.get("kind") == "fleet-health"), {})
    check("E-05 结论进收件箱：本机 7/8 + 对端未取到（照抄原因）",
          "本机 7/8 通过" in hit.get("text", "")
          and "对端未取到（没 adb）" in hit.get("text", "")
          and hit.get("status") == "ok", hit)
    bad = os.path.join(root, "stub_health_bad.py")
    with open(bad, "w", encoding="utf-8") as f:
        f.write("print('not json at all')\n")
    ACT.ACTIONS["fleet_health"]({"script": bad}, None)
    hits = [x for x in R.read_inbox(6) if x.get("kind") == "fleet-health"]
    last = hits[-1] if hits else {}
    check("E-05 坏脚本如实报 error（不编通过的数）",
          last.get("status") == "error" and "失败" in last.get("text", ""), last)


if __name__ == "__main__":
    root = tempfile.mkdtemp(prefix="xlly-fleet-dev-")
    e01_render_pure()
    e02_outbox_counts()
    e12_real_http(root)
    e03_trace_merge()
    e03b_trace_fetch_real(root)
    e04_remote_gone()
    e05_fleet_health(root)
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("fleet_view（E-01..05）全部通过")
    sys.exit(0)
