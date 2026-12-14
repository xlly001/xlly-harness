# -*- coding: utf-8 -*-
"""agent's lang v2 · M5「协作状态与续用」套件（D-01..06）。

覆盖（对应设计稿 docs/design/agents-lang/agents_lang_v2_design.md §5.5 与 §8.1）：
  D-01 包校验：summary 必须有、messages≤40、单条≤2000 字、open_tasks≤10、
       总结≤2000 字、整包≤128KB —— 超限一律拒（不截断、不"帮忙修好"）
  D-02 落盘/保留数：收到存成 per-peer 独立分支（原会话不动）；默认留 5 份；
       accept_handoff=false 时明确拒收（不假装成功）
  D-03 resume 预览：不带包ID只列预览、不接；显式给包ID才接进当前会话（追加）；
       包不存在如实提示
  D-04 lessons 合并冲突留档：新 id 追加、同 id 不同 -> 本机版保留 + 对端版改名
       `<id>-remote-<peer>` 追加 + merge-inbox 对账；服务端默认关（403）、开了才给；
       单次 >200 条拒
  D-05 goal 远程步骤：GOAL_REMOTE_STEPS>0 时，标 device 的步骤派给对端、
       缺能力标签的步骤走路由；预算用尽/对端不在名册 -> 回退本机（不炸目标）；
       验证仍由本机做（远端结果带「远端执行、本地核验」标注）
  D-06 默认关=行为不变：四个旋钮默认（true/5/false/0）；GOAL_REMOTE_STEPS=0 时
       引擎原样透传 runner、device 标注不生效

全程离线（本地假设备进程）、不调模型、不连外网。
运行：python tests/agents_lang_handoff_test.py
"""
import atexit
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

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-lang-handoff-")
os.environ["XLLY_AGENTS_TOKEN"] = "handoff-secret-m5"

from xlly_harness import config as C                        # noqa: E402
from xlly_harness.agents_lang import handoff as H           # noqa: E402
from xlly_harness.agents_lang import registry as R          # noqa: E402
from xlly_harness.agents_lang import transport as T         # noqa: E402
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def _mk_msgs(n, chars=20):
    return [{"role": "user" if i % 2 == 0 else "assistant",
             "content": "第%d条消息：%s" % (i, "内容" * max(1, chars // 2))}
            for i in range(n)]


# ── 设备夹件（与 tests/agents_lang_caps_test.py 同款）──────────
def _write_cfg(data_dir, self_name, peers, token, extra=None):
    os.makedirs(data_dir, exist_ok=True)
    kw = dict(extra or {})
    lines = ["[agents]", "enabled = true", 'self_name = "%s"' % self_name,
             'token = "%s"' % token, 'peers = "%s"' % peers, "task_max_seconds = 20"]
    for k, v in kw.items():
        if isinstance(v, bool):
            lines.append("%s = %s" % (k, "true" if v else "false"))
        elif isinstance(v, int):
            lines.append("%s = %d" % (k, v))
        else:
            lines.append('%s = "%s"' % (k, v))
    with open(os.path.join(data_dir, "config.toml"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


class _Device:
    """一台设备 = 一个独立进程 + 独立 XLLY_DATA。"""

    def __init__(self, name, port, root, extra_cfg=None, accept_from=""):
        self.name, self.port, self.root = name, port, root
        self.data = os.path.join(root, name)
        self.proc = None
        self.token = os.environ.get("XLLY_AGENTS_TOKEN", "")
        self.extra_cfg = dict(extra_cfg or {})
        self.accept_from = accept_from

    def __enter__(self):
        peers = ("%s@127.0.0.1:9" % self.accept_from) if self.accept_from else ""
        _write_cfg(self.data, self.name, peers, self.token, self.extra_cfg)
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


def _peer(dev):
    return {"name": dev.name, "host": "127.0.0.1", "port": dev.port}


# ── D-01 包校验 ───────────────────────────────────────────────
def d01_validate_unit():
    print("\n[D-01] 包校验：超限一律拒（不截断、不帮忙修）")
    ok, why = H.validate(H.build("摘要", _mk_msgs(40)))
    check("40 条消息正好过（边界不误伤）", ok, why)
    ok, why = H.validate(H.build("摘要", _mk_msgs(41)))
    check("41 条 -> 拒（messages≤40）", (not ok) and ("40" in why), why)
    big = _mk_msgs(1)[0]
    big["content"] = "字" * 2001
    ok, why = H.validate(H.build("摘要", [big]))
    check("单条 2001 字 -> 拒（msg≤2000）", (not ok) and ("2000" in why), why)
    full = _mk_msgs(1)[0]
    full["content"] = "字" * 2000
    ok, why = H.validate(H.build("摘要", [full]))
    check("单条 2000 字正好过", ok, why)
    tasks = [{"text": "待办%d" % i} for i in range(11)]
    ok, why = H.validate(H.build("摘要", _mk_msgs(1), open_tasks=tasks))
    check("open_tasks 11 条 -> 拒（≤10）", (not ok) and ("10" in why), why)
    ok, why = H.validate(H.build("摘要", _mk_msgs(1),
                                 open_tasks=[{"text": "t%d" % i} for i in range(10)]))
    check("open_tasks 10 条正好过", ok, why)
    ok, why = H.validate(H.build("字" * 2001, _mk_msgs(1)))
    check("summary 2001 字 -> 拒（≤2000）", (not ok) and ("2000" in why), why)
    ok, why = H.validate(H.build("", _mk_msgs(1)))
    check("没有 summary -> 拒（接力包必须能自包含）", (not ok) and ("summary" in why), why)
    heavy = [{"role": "user", "content": "重" * 2000} for _ in range(40)]
    ok, why = H.validate(H.build("摘要", heavy))
    check("40×2000 汉字 -> 拒（整包 >128KB 字节上限）",
          (not ok) and ("128KB" in why or "过大" in why), why)
    ok, why = H.validate(None)
    check("不是对象 -> 拒", not ok, why)


def d01_validate_http(dev):
    print("\n[D-01] 包校验（真 HTTP）：对端拒收并说明原因")
    pkg = H.build("摘要", _mk_msgs(41))
    r = T.send_handoff(_peer(dev), pkg, timeout=10)
    extra = ((r.get("reply") or {}).get("extra") or {}) if r.get("ok") else {}
    check("信封送达（校验在对端做）", r.get("ok") is True, r.get("error"))
    check("对端回 handoff_status=rejected", extra.get("handoff_status") == "rejected", extra)
    check("拒因如实带到（超 40 条）", "40" in str(extra.get("error") or ""), extra.get("error"))


# ── D-02 落盘 / 保留数 / 拒收 ──────────────────────────────────
def d02_store(dev):
    print("\n[D-02] 落盘：独立分支 + 默认留 5 份 + 拒收开关")
    ids = []
    for i in range(6):
        pkg = H.build("第%d份" % i, _mk_msgs(2))
        ids.append(pkg["id"])
        r = T.send_handoff(_peer(dev), pkg, timeout=10)
        extra = ((r.get("reply") or {}).get("extra") or {}) if r.get("ok") else {}
        if i == 0:
            check("首包 stored（kept=1）",
                  extra.get("handoff_status") == "stored" and extra.get("kept") == 1, extra)
    path = os.path.join(dev.data, "agents_lang_sessions.json")
    with open(path, "r", encoding="utf-8") as f:
        d = json.load(f)
    # 收件方盘上按**发送方名字**存（本机 = R.self_name()）
    rows = (d.get(R.self_name()) or {}).get("handoffs") or []
    check("对端盘上是 per-peer 子表 handoffs（原 messages 键之外）",
          isinstance(rows, list) and len(rows) == 5, len(rows))
    check("只留最新 5 份（最老的被挤掉）",
          [x.get("id") for x in rows] == ids[-5:], [x.get("id") for x in rows])
    check("收到的包正文在（messages 条数对）",
          len(rows[-1].get("messages") or []) == 2, rows[-1])
    check("落盘带 accepted_ts（谁什么时候收的）", bool(rows[-1].get("accepted_ts")),
          rows[-1].get("accepted_ts"))


def d02_refuse(dev):
    print("\n[D-02] accept_handoff=false：明确拒收（不假装成功）")
    pkg = H.build("你好", _mk_msgs(1))
    r = T.send_handoff(_peer(dev), pkg, timeout=10)
    extra = ((r.get("reply") or {}).get("extra") or {}) if r.get("ok") else {}
    check("回 handoff_status=refused", extra.get("handoff_status") == "refused", extra)
    check("拒因提到 AGENTS_LANG_ACCEPT_HANDOFF",
          "ACCEPT_HANDOFF" in str(extra.get("error") or ""), extra.get("error"))
    path = os.path.join(dev.data, "agents_lang_sessions.json")
    rows = []
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            rows = ((json.load(f).get(R.self_name()) or {}).get("handoffs") or [])
    check("拒收 = 真的没落盘", rows == [], rows)


# ── D-03 resume 预览（CLI）────────────────────────────────────
def d03_resume_cli():
    print("\n[D-03] resume：不带包ID只预览；给了包ID才接入当前会话（追加）")
    from xlly_harness.cli import slash_commands as SC
    from xlly_harness.storage import sessions as _ss
    from xlly_harness.state import STATE
    _ws = STATE.get("workspace") or "default"
    _sn = STATE.get("session") or "default"
    pkg = H.build("接管摘要：正在做接口联调", _mk_msgs(2), origin="phone",
                  note="接着干", open_tasks=[{"text": "把接口联调收尾"}])
    check("本地存接力包成功", R.save_handoff("devh", pkg, keep=5) >= 1)
    _ss.save([{"role": "user", "content": "老会话第一条"}],
             workspace=_ws, session=_sn)
    pv = SC._agents_command("resume devh")
    check("不带包ID -> 只列预览（含包ID与摘要）",
          (pkg["id"] in pv) and ("接力包" in pv), pv)
    check("预览不写会话（仍 1 条）",
          len(_ss.load(workspace=_ws, session=_sn)) == 1)
    out = SC._agents_command("resume devh %s" % pkg["id"])
    hist = _ss.load(workspace=_ws, session=_sn)
    check("给包ID -> 接入成功回执", ("[ok]" in out) and (pkg["id"] in out), out)
    check("追加而不是覆盖（老消息还在）", hist[0]["content"] == "老会话第一条")
    check("接进来的是 1 条标注 + 2 条对话", len(hist) == 4, len(hist))
    check("标注带来历（接力自 phone…）",
          ("接力自" in hist[1]["content"]) and (pkg["id"] in hist[1]["content"]),
          hist[1]["content"][:80])
    check("包内两条对话原样接入",
          hist[2]["content"] == pkg["messages"][0]["content"]
          and hist[3]["content"] == pkg["messages"][1]["content"])
    bad = SC._agents_command("resume devh h-nope")
    check("包不存在 -> 如实提示，不静默接空包", "没有这个接力包" in bad, bad)
    check("这次没写会话", len(_ss.load(workspace=_ws, session=_sn)) == 4)


# ── D-04 lessons 合并冲突留档 ─────────────────────────────────
def _seed_lessons(data_dir, rows):
    with open(os.path.join(data_dir, "lessons.json"), "w", encoding="utf-8") as f:
        json.dump({"lessons": rows}, f, ensure_ascii=False, indent=2)


def d04_merge_unit():
    print("\n[D-04] 合并规则：新 id 追加；同 id 不同 -> 本机留 + 对端改名追加")
    local = [{"id": "L1", "kind": "k", "summary": "本机版", "weight": 1.0}]
    remote = [{"id": "L1", "kind": "k", "summary": "对端版", "weight": 2.0},
              {"id": "L2", "kind": "k", "summary": "新东西"},
              {"id": "L1", "kind": "k", "summary": "本机版", "weight": 1.0}]
    merged, rep = H.merge_lessons(local, remote, "phone")
    ids = [x["id"] for x in merged]
    check("本机版保留（L1 还是本机的）", merged[0]["summary"] == "本机版", merged[0])
    check("对端冲突版改名追加（L1-remote-phone）",
          "L1-remote-phone" in ids, ids)
    alt = next(x for x in merged if x["id"] == "L1-remote-phone")
    check("改名版带 remote_of/from_peer 溯源",
          alt.get("remote_of") == "L1" and alt.get("from_peer") == "phone", alt)
    check("新 id 直接追加（L2）", "L2" in ids, ids)
    check("report 口径：added=1 / renamed=1 / same=1",
          len(rep["added"]) == 1 and len(rep["renamed"]) == 1
          and len(rep["same"]) == 1, rep)
    check("改名条目报告里带 as 字段",
          rep["renamed"][0].get("as") == "L1-remote-phone", rep["renamed"])


def d04_gating_off(dev_off):
    print("\n[D-04] 服务端门控：默认关 -> 403 如实说原因")
    dg = T.lessons_digest(_peer(dev_off), timeout=10)
    check("sync_lessons 默认关 -> ok=False 如实说原因",
          (dg.get("ok") is False) and ("AGENTS_LANG_SYNC_LESSONS" in str(dg.get("error"))),
          dg)


def d04_gating_on(dev_on):
    print("\n[D-04] 服务端门控：开了才给（digest/fetch 两段式）")
    dg = T.lessons_digest(_peer(dev_on), timeout=10)
    check("开了 -> digest {count:2, ids 排序}",
          dg.get("ok") is True and dg.get("count") == 2
          and dg.get("ids") == ["L1", "L2"], dg)
    got = T.lessons_fetch(_peer(dev_on), ["L1"], timeout=10)
    check("按 id 取回 1 条（带 kind/summary）",
          got.get("ok") is True and got.get("count") == 1
          and (got.get("lessons") or [{}])[0].get("summary") == "对端版B", got)
    over = T.lessons_fetch(_peer(dev_on), ["x%d" % i for i in range(201)], timeout=10)
    check("单次 >200 条 -> 如实拒（400 带原因）",
          (over.get("ok") is False) and ("200" in str(over.get("error"))), over)


def d04_cli_apply(dev_on):
    print("\n[D-04] CLI：默认只预览；--apply 才合并 + 冲突对账留档")
    from xlly_harness.cli import slash_commands as SC
    from xlly_harness.growth import reflector as RF
    R.upsert(dev_on.name, "127.0.0.1", dev_on.port)
    doc = {"lessons": [{"id": "L1", "kind": "k", "summary": "本机版A", "weight": 1.0}]}
    ok, why = RF._save(doc)
    check("本机经验库种下 L1（本机版A）",
          bool(ok[0]) if isinstance(ok, tuple) else bool(ok), why)
    pv = SC._agents_command("lessons sync %s" % dev_on.name)
    check("默认只预览（提示要 --apply）", "要真合并" in pv, pv)
    check("预览文案列出 新增/同 id 不同 口径",
          ("新增" in pv) and ("同 id 不同" in pv), pv)
    still = (RF._load() or {}).get("lessons") or []
    check("预览没动本机盘（还是 1 条）", len(still) == 1, still)
    out = SC._agents_command("lessons sync %s --apply" % dev_on.name)
    check("--apply 合并完成", "合并完成" in out, out)
    rows = (RF._load() or {}).get("lessons") or []
    by_id = {x["id"]: x for x in rows}
    check("L1 本机版保留", by_id.get("L1", {}).get("summary") == "本机版A", by_id.get("L1"))
    check("L1-remote-devl（对端冲突版）追加",
          by_id.get("L1-remote-%s" % dev_on.name, {}).get("summary") == "对端版B",
          by_id.get("L1-remote-%s" % dev_on.name))
    check("L2 新增追加", by_id.get("L2", {}).get("summary") == "对端第二条", by_id.get("L2"))
    inbox = os.path.join(C.ROOT_DIR, "data", "_merge-inbox", "agents_lang")
    files = sorted(
        x for x in (os.listdir(inbox) if os.path.isdir(inbox) else []) if x.endswith(".json"))
    check("merge-inbox 留了一份对账", len(files) >= 1, files)
    rec = {}
    if files:
        with open(os.path.join(inbox, files[-1]), "r", encoding="utf-8") as f:
            rec = json.load(f)
    check("对账记录了 peer 与改名报告",
          rec.get("peer") == dev_on.name
          and len(((rec.get("report") or {}).get("renamed")) or []) == 1, rec)


# ── D-05 goal 远程步骤（假 runner + 真投递）────────────────────
def _goal_run(steps, runner):
    from xlly_harness.goal_mode import engine as GE
    from xlly_harness.agents import autopilot as ap
    res = GE.run_goal("M5 远程步骤测试", runner=runner, steps=steps, verify=False)
    st = GE.load_state() or {}
    gid = str(st.get("goal_id") or "")
    return res, (ap.load(gid) if gid else {})


def d05_remote_steps(dev):
    print("\n[D-05] goal 远程步骤：device 派活 / 预算回退 / 验证在本机")
    from xlly_harness.goal_mode import engine as GE
    R.upsert(dev.name, "127.0.0.1", dev.port)
    calls = []

    def runner(spec):
        calls.append(str(spec.get("id")))
        return "t-%s" % spec.get("id"), "本机完成：%s" % str(spec.get("task"))[:40]

    C.GOAL_REMOTE_STEPS = 2
    try:
        res, goal = _goal_run([
            {"title": "远端看一眼", "task": "列出窗口标题", "device": dev.name},
            {"title": "本机收尾", "task": "汇总结果"},
        ], runner)
        steps = goal.get("steps") or []
        check("远程步骤没有走本机 runner（只调了 s1）", calls == ["s1"], calls)
        r0 = str((steps[0] if steps else {}).get("result") or "")
        check("远程结果带「远端执行、本地核验」标注", "远端" in r0 and "本地核验" in r0,
              r0[:120])
        check("远端桩的正文在（真投递走通）", "桩·%s" % dev.name in r0, r0[:200])
        check("本地步骤照旧由本机 runner 跑",
              "本机完成" in str((steps[1] if len(steps) > 1 else {}).get("result") or ""))

        calls.clear()
        C.GOAL_REMOTE_STEPS = 1
        res2, goal2 = _goal_run([
            {"title": "远端A", "task": "任务A", "device": dev.name},
            {"title": "远端B", "task": "任务B", "device": dev.name},
        ], runner)
        steps2 = goal2.get("steps") or []
        check("预算只够 1 步：第 2 步回退本机（不炸目标）", calls == ["s1"], calls)
        r1 = str((steps2[1] if len(steps2) > 1 else {}).get("result") or "")
        check("回退的那步没有远端标注", "［远端" not in r1, r1[:120])

        calls.clear()
        C.GOAL_REMOTE_STEPS = 2
        res3, goal3 = _goal_run([
            {"title": "远端未知设备", "task": "任务X", "device": "nosuch"},
            {"title": "本机", "task": "任务Y"},
        ], runner)
        check("device 不在名册 -> 回退本机", calls == ["s0", "s1"], calls)
    finally:
        C.GOAL_REMOTE_STEPS = 0


def d05_tags_route(dev):
    print("\n[D-05] goal 标签路由：本机没有的能力 -> 找带标签的对端")
    calls = []

    def runner(spec):
        calls.append(str(spec.get("id")))
        return "t-%s" % spec.get("id"), "本机完成"

    C.GOAL_REMOTE_STEPS = 1
    C.AGENTS_LANG_CAPS_TAGS = ""
    try:
        res, goal = _goal_run([
            {"title": "拍照", "task": "拍一张屏", "tags": ["camera"]},
            {"title": "整理", "task": "整理结果"},
        ], runner)
        steps = goal.get("steps") or []
        r0 = str((steps[0] if steps else {}).get("result") or "")
        check("路由找到带 camera 的对端并派活（本机只调 s1）", calls == ["s1"], calls)
        check("派活结果带远端标注", "［远端" in r0 and dev.name in r0, r0[:120])

        calls.clear()
        C.AGENTS_LANG_CAPS_TAGS = "camera"
        res2, goal2 = _goal_run([
            {"title": "拍照", "task": "拍一张屏", "tags": ["camera"]},
            {"title": "整理", "task": "整理结果"},
        ], runner)
        check("本机 caps_tags 覆盖了要的能力 -> 不委派（按老路本机跑）",
              calls == ["s0", "s1"], calls)
    finally:
        C.GOAL_REMOTE_STEPS = 0
        C.AGENTS_LANG_CAPS_TAGS = ""


# ── D-06 默认关 = 行为不变 ────────────────────────────────────
def d06_defaults_off(dev):
    print("\n[D-06] 默认关：四个旋钮默认值 + GOAL_REMOTE_STEPS=0 时行为不变")
    from xlly_harness.goal_mode import engine as GE
    check("AGENTS_LANG_ACCEPT_HANDOFF 默认 true",
          C.AGENTS_LANG_ACCEPT_HANDOFF is True, C.AGENTS_LANG_ACCEPT_HANDOFF)
    check("AGENTS_LANG_HANDOFF_KEEP 默认 5", C.AGENTS_LANG_HANDOFF_KEEP == 5,
          C.AGENTS_LANG_HANDOFF_KEEP)
    check("AGENTS_LANG_SYNC_LESSONS 默认 false",
          C.AGENTS_LANG_SYNC_LESSONS is False, C.AGENTS_LANG_SYNC_LESSONS)
    check("GOAL_REMOTE_STEPS 默认 0", C.GOAL_REMOTE_STEPS == 0, C.GOAL_REMOTE_STEPS)
    check("GOAL_REMOTE_STEPS=0 时 _maybe_remote_runner 原样透传（None 进 None 出）",
          GE._maybe_remote_runner(None, "g") is None)
    sentinel = lambda spec: ("t", "本机")                        # noqa: E731
    check("GOAL_REMOTE_STEPS=0 时注入的 runner 原对象返回（不做任何包装）",
          GE._maybe_remote_runner(sentinel, "g") is sentinel)
    calls = []

    def runner(spec):
        calls.append(str(spec.get("id")))
        return "t-%s" % spec.get("id"), "本机完成"

    res, goal = _goal_run([
        {"title": "带 device 但开关关", "task": "随便", "device": dev.name},
        {"title": "本机", "task": "收尾"},
    ], runner)
    steps = goal.get("steps") or []
    check("开关默认关：带 device 的步骤也走本机（两步入都本机）",
          calls == ["s0", "s1"], calls)
    check("结果里没有远端标注", "［远端" not in str((steps[0] if steps else {}).get("result") or ""))


def main():
    root = tempfile.mkdtemp(prefix="xlly-lang-handoff-dev-")
    atexit.register(rmtree_report, root)
    d01_validate_unit()

    print("\n[D] 拉起假设备（devh=18801 / devh2=18802 / devl=18803 / devg=18804）…")
    with _Device("devh", 18801, root, accept_from=R.self_name()) as devh:
        d01_validate_http(devh)
        d02_store(devh)
    with _Device("devh2", 18802, root, extra_cfg={"accept_handoff": False},
                 accept_from=R.self_name()) as devh2:
        d02_refuse(devh2)
        d04_gating_off(devh2)
    d03_resume_cli()
    d04_merge_unit()
    with _Device("devl", 18803, root, extra_cfg={"sync_lessons": True},
                 accept_from=R.self_name()) as devl:
        _seed_lessons(devl.data,
                      [{"id": "L1", "kind": "k", "summary": "对端版B", "weight": 2.0},
                       {"id": "L2", "kind": "k", "summary": "对端第二条", "weight": 1.0}])
        d04_gating_on(devl)
        d04_cli_apply(devl)
    with _Device("devg", 18804, root, extra_cfg={"caps_tags": "camera"},
                 accept_from=R.self_name()) as devg:
        d05_remote_steps(devg)
        d05_tags_route(devg)
        d06_defaults_off(devg)

    print("")
    if FAILS:
        print("!! agents_lang_handoff（D-01..06）有 %d 处失败：" % len(FAILS))
        for f in FAILS:
            print("   - " + f)
        return 1
    print("agents_lang_handoff（D-01..06）全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
