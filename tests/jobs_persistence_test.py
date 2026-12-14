# -*- coding: utf-8 -*-
"""后台任务持久化 + 僵尸回收 + 前台流式输出 回归测试。

被测：xlly_harness/storage/jobs.py、xlly_harness/tools/shell.py、
      xlly_harness/tools/jobs_tools.py

覆盖：
  A. start() 写 index.json（cmd/pid/out 三要素），poll() 结束后销账
  B. 模拟重启：清空内存 JOBS 后 list_all 仍能看到；reap_orphans 把确定
     已死的 pid 判死并从索引删除，且不抛异常；活着的只报告不杀
  C. tail_from() 增量读：两次调用只拿新增部分、偏移前进、坏输入不抛
  D. set_stream_sink() 在前台命令**结束之前**就收到输出（真流式）
  E. kill()：统一委托 `platforms` 适配器的 kill_tree（整棵树）；jobs 内不再
     有 os.name 分支。平台差异（taskkill /F /T vs 进程组 SIGTERM→SIGKILL）
     由 tests/platform_kill_tree_test.py 的行为矩阵覆盖

隔离：config.JOB_DIR 被改到 tmpdir("jobs")；开头还会断言它不是真实目录，
否则直接退出——真实 data/jobs 是活数据，测试绝不能碰。
"""
import json
import os
import shutil
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT, tmpdir  # noqa: E402

from xlly_harness import config as C  # noqa: E402
from xlly_harness.storage import jobs as J  # noqa: E402
from xlly_harness.tools import shell as SH  # noqa: E402

fails = []


def check(name, got, want):
    ok = got == want
    print("  %-46s %-14r %s" % (name, got,
                                "[ok]" if ok else ("!! 期望 %r" % (want,))))
    if not ok:
        fails.append(name)


def check_true(name, cond, extra=""):
    print("  %-46s %s %s" % (name, "[ok]" if cond else "[!!]", extra))
    if not cond:
        fails.append(name)


# ── 隔离：把 JOB_DIR 指到临时目录，且拒绝在真实目录上跑 ──────────
_REAL_JOB_DIR = os.path.abspath(getattr(C, "JOB_DIR", ""))
C.JOB_DIR = tmpdir("jobs")
if os.path.abspath(C.JOB_DIR) == _REAL_JOB_DIR:
    print("!! 隔离失败：JOB_DIR 仍指向真实目录 %s，拒绝继续" % _REAL_JOB_DIR)
    sys.exit(1)
shutil.rmtree(C.JOB_DIR, ignore_errors=True)
os.makedirs(C.JOB_DIR, exist_ok=True)

LONG_CMD = ("ping -n 30 127.0.0.1 >nul" if os.name == "nt" else "sleep 30")


def idx():
    """读 index.json（直接读文件，不借被测代码的私有函数）。"""
    with open(J.index_path(), "r", encoding="utf-8") as f:
        return json.load(f)


print("=== 隔离 ===")
check_true("JOB_DIR 已隔离到临时目录",
           os.path.abspath(C.JOB_DIR) != _REAL_JOB_DIR, C.JOB_DIR)

# ── A) start() 落盘 + poll() 销账 ────────────────────────────
print()
print("=== A) start() 写 index.json；poll() 结束后销账 ===")
jid = J.start("echo bg-ok", name="持久化用例")
check_true("start 返回 jid", isinstance(jid, str) and bool(jid), jid)
check_true("index.json 就在 JOB_DIR 下",
           os.path.dirname(os.path.abspath(J.index_path()))
           == os.path.abspath(C.JOB_DIR), J.index_path())
check_true("index.json 已生成", os.path.exists(J.index_path()))
data = idx()
check("schema 为 1", data.get("schema"), 1)
ent = (data.get("jobs") or {}).get(jid) or {}
check("记录里有 cmd", ent.get("cmd"), "echo bg-ok")
check_true("记录里有 pid",
           isinstance(ent.get("pid"), int) and ent.get("pid") > 0, ent.get("pid"))
check_true("记录里有 out 且指向日志文件",
           str(ent.get("out", "")).endswith(".log"), ent.get("out"))

st = {}
deadline = time.time() + 10
while time.time() < deadline:
    st = J.poll(jid) or {}
    if st.get("status") == "done":
        break
    time.sleep(0.1)
check("后台任务跑完", st.get("status"), "done")
data = idx()
check_true("结束后持久化记录已删除", jid not in (data.get("jobs") or {}),
           list((data.get("jobs") or {}).keys()))
items = {it["jid"]: it for it in J.list_all()}
check("list_all 里内存任务状态为 done", items.get(jid, {}).get("status"), "done")

# ── B) 模拟重启 + 僵尸回收 ───────────────────────────────────
print()
print("=== B) 模拟重启：list_all 仍可见 + reap_orphans 分类 ===")
live_jid = J.start(LONG_CMD, name="跨重启的活任务")
time.sleep(0.8)
live_pid = J.JOBS[live_jid]["proc"].pid

# 造一条「确定已死」的记录：真起一个进程、等它退出，用它的 pid
_p = subprocess.Popen([sys.executable, "-c", "pass"])
_p.wait()
dead_pid = _p.pid

J.JOBS.clear()          # ← 模拟重启：内存注册表全丢，只剩 index.json
items = {it["jid"]: it for it in J.list_all()}
check_true("重启后 list_all 仍能看到持久化任务", live_jid in items, list(items))
check("重启后状态按 pid 判为 running", items.get(live_jid, {}).get("status"),
      "running")
check("pid 与启动时一致", items.get(live_jid, {}).get("pid"), live_pid)

data = idx()
data["jobs"]["deadbeef"] = {"cmd": "ghost", "name": "ghost",
                            "out": os.path.join(C.JOB_DIR, "deadbeef.log"),
                            "pid": dead_pid, "started": 1.0, "adopted": False}
with open(J.index_path(), "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False)

summ = J.reap_orphans()
check_true("reap_orphans 返回 dict 且不抛", isinstance(summ, dict), summ.keys())
check("死 pid 被记入 dead", [d["jid"] for d in summ["dead"]], ["deadbeef"])
check_true("活着的失联任务被报告（只报告不杀）",
           live_jid in [a["jid"] for a in summ["alive"]],
           [a["jid"] for a in summ["alive"]])
data = idx()
check_true("死记录已从 index.json 删除",
           "deadbeef" not in (data.get("jobs") or {}), list(data.get("jobs") or {}))
check_true("活记录仍保留（没被误删）",
           live_jid in (data.get("jobs") or {}))
check_true("活进程确实没被杀", J._pid_alive(live_pid), live_pid)

# 重启后仅凭 index.json 里的 pid 也要能收掉这棵树（kill 的无句柄分支）
ok, msg = J.kill(live_jid)
check_true("重启后仍能按 pid 终止", bool(ok), msg)
data = idx()
check_true("kill 之后持久化记录已删除",
           live_jid not in (data.get("jobs") or {}))
_dl = time.time() + 6
while time.time() < _dl and J._pid_alive(live_pid):
    time.sleep(0.2)
check_true("pid 确实没了", not J._pid_alive(live_pid), live_pid)

# ── C) tail_from 增量读 ─────────────────────────────────────
print()
print("=== C) tail_from() 增量读 ===")
tpath = os.path.join(C.JOB_DIR, "tailfrom.log")
# newline="" ：日志文件是**按字节**增量读的，这里要钉死原始字节，
# 不能让 Windows 的 \n -> \r\n 文本转换把口径搞乱
with open(tpath, "w", encoding="utf-8", newline="") as f:
    f.write("hello\n")
text1, off1 = J.tail_from(tpath, 0)
check("第一次读到全部", text1, "hello\n")
check("第一次偏移=字节数", off1, len("hello\n".encode("utf-8")))
with open(tpath, "a", encoding="utf-8", newline="") as f:
    f.write("中文\n")
text2, off2 = J.tail_from(tpath, off1)
check("第二次只读到增量", text2, "中文\n")
check_true("偏移前进到文件末尾", off2 == os.path.getsize(tpath), (off1, off2))
text3, off3 = J.tail_from(tpath, off2)
check("没有新内容时返回空串", text3, "")
check("没有新内容时偏移不变", off3, off2)
# 偏移越界 / 坏参数 / 不存在的任务都不能抛
check("超大偏移不抛", J.tail_from(tpath, 10 ** 9), ("", 10 ** 9))
check_true("坏 offset 不抛（不崩即可，口径是当 0 处理）",
           isinstance(J.tail_from(tpath, "不是数字"), tuple))
check("不存在的 jid 不抛", J.tail_from("no-such-jid", 0), ("", 0))

# ── D) 前台流式：命令结束前就能看到输出 ───────────────────────
print()
print("=== D) set_stream_sink()：前台命令结束前收到输出 ===")
# 跨平台：写一个「先打印 a、睡 1.2s、再打印 b」的小脚本，用解释器跑它。
# 为什么不用 `python -c "..."`：Windows 上含**双引号**的命令串经
# cmd.exe /c + list2cmdline 会被二次转义（引号以 \" 形式原样落到子进程，
# 实测直接 SyntaxError）。那是既有的命令引号解析问题，与本次改动无关，
# 这里用脚本文件绕开它，测的是「流式」而不是「引号解析」。
_sleeper = os.path.join(C.JOB_DIR, "slow_printer.py")
with open(_sleeper, "w", encoding="utf-8") as f:
    f.write("import time\nprint('a', flush=True)\ntime.sleep(1.2)\n"
            "print('b', flush=True)\n")
if " " in sys.executable or " " in _sleeper:
    # 路径含空格：走 argv 直启，避免 cmd 的引号规则吃掉路径
    _run_fg = lambda: SH._exec_auto([sys.executable, _sleeper])
else:
    _run_fg = lambda: SH._run_shell("%s %s" % (sys.executable, _sleeper))

chunks = []
old_sink = J.set_stream_sink(
    lambda jid, text: chunks.append((time.time(), jid, text)))
old_confirm = getattr(C, "CONFIRM_SHELL", False)
box = []
try:
    C.CONFIRM_SHELL = False
    th = threading.Thread(target=lambda: box.append(_run_fg()))
    th.start()
    # 命令总长约 1.2s：0.9s 时它一定还在跑，此时就该已经收到 'a'
    early = False
    _dl = time.time() + 0.9
    while time.time() < _dl:
        if any("a" in c for _, _, c in chunks):
            early = True
            break
        time.sleep(0.05)
    th.join(30)
finally:
    C.CONFIRM_SHELL = old_confirm
    J.set_stream_sink(old_sink)

check_true("命令结束前就收到输出（真流式）", early,
           [c for _, _, c in chunks][:3])
all_text = "".join(c for _, _, c in chunks)
check_true("流里最终有 a 和 b", "a" in all_text and "b" in all_text,
           repr(all_text))
check_true("每段 chunk 都带 jid 标识",
           bool(chunks) and all(j for _, j, _ in chunks),
           [j for _, j, _ in chunks][:2])
check_true("前台返回内容仍然完整",
           "a" in "".join(box) and "b" in "".join(box), repr(box)[:80])
J.set_stream_sink(None)
check("清空 sink 后 stream_enabled 为假", J.stream_enabled(), False)
check("没有 sink 时 emit_stream 静默返回 False",
      J.emit_stream("whatever", "text"), False)
check("set_stream_sink 返回上一个 sink（此处为 None）",
      J.set_stream_sink(None), None)

# ── E) kill 的平台分支 ───────────────────────────────────────
print()
print("=== E) kill()：统一走平台适配器 ===")
# [2026-11-06 WP4] 终止链已迁 `platforms`：jobs 内不再有 os.name 分支，也不再
# 自带 _win_taskkill / _posix_killpg。这里把断言换成「适配器 kill_tree 被调用
# 且带 grace」，平台差异由 platform_kill_tree_test.py 的行为矩阵覆盖。
from xlly_harness.platforms import get_platform_adapter  # noqa: E402
_ad = get_platform_adapter()
calls = []
_orig_kill_tree = _ad.kill_tree
_ad.kill_tree = lambda pid, grace=0.4: (calls.append((pid, grace)), True)[1]
try:
    jid2 = J.start(LONG_CMD)
    time.sleep(0.8)
    pid2 = J.JOBS[jid2]["proc"].pid
    ok2, msg2 = J.kill(jid2)
finally:
    _ad.kill_tree = _orig_kill_tree
check("kill 返回成功", ok2, True)
check("主路径走适配器 kill_tree（带 grace）", calls, [(pid2, 0.4)])
check_true("kill 后持久化记录已删除",
           jid2 not in (idx().get("jobs") or {}))
_orig_kill_tree(pid2, 0.4)          # 收尾：真把刚才没杀的进程收掉
J.poll(jid2)

# 真杀一次：确认整棵树确实死掉，而不是只回一句「已终止」
jid3 = J.start(LONG_CMD)
time.sleep(0.8)
pid3 = J.JOBS[jid3]["proc"].pid
ok3, msg3 = J.kill(jid3)
check_true("真杀返回成功", bool(ok3), msg3)
_dl = time.time() + 6
while time.time() < _dl and J._pid_alive(pid3):
    time.sleep(0.2)
check_true("真杀后 pid 没了（整棵树被收）", not J._pid_alive(pid3), pid3)
J.poll(jid3)

print()
print("[说明] 平台差异（taskkill /F /T vs 进程组 SIGTERM→SIGKILL）由")
print("       tests/platform_kill_tree_test.py 的行为矩阵覆盖；本套件只钉")
print("       「jobs.kill 不再自带平台分支、统一委托适配器」。")

J.JOBS.clear()
shutil.rmtree(C.JOB_DIR, ignore_errors=True)

# ── [2026-10-10 新增] 任务日志体积治理（单文件封顶 / 过期 / 总量）──────
# 背景：日志是子进程 stdout **直接重定向**写的（tools/shell.py 的
# Popen(stdout=fh)），此前既无上限也无保留策略，实测 data/jobs 3.54 GB，
# 两个 inline-*.log 各 1811 MB。本盘 FAT32 单文件上限 4 GB。
# 这里只做「事后」治理；正在跑的任务的日志必须一动不动（子进程持着句柄）。
_lg_fails = []


def _lg_check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % detail))
    if not cond:
        _lg_fails.append(name)


def _lg_run():
    import shutil as _sh
    import time as _t
    from xlly_harness.storage import jobs as _J
    print("\n=== 任务日志体积治理 ===")
    # 用仓库内目录而不是系统临时目录：本机沙箱禁止写 %TEMP%，
    # 用临时目录会让这组用例在受限环境下整组假红。
    d = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".selftest",
                     "joblog-retention")
    _sh.rmtree(d, ignore_errors=True)
    os.makedirs(d, exist_ok=True)
    saved = getattr(_J.config, "JOB_DIR", None)
    _J.config.JOB_DIR = d
    try:
        big = os.path.join(d, "big.log")
        head_mark, tail_mark = b"HEAD-0123456789\n", b"\nTAIL-abcdefghij"
        with open(big, "wb") as f:
            f.write(head_mark)
            f.write(b"x" * (2 * 1024 * 1024))
            f.write(tail_mark)
        _lg_check("cap_log 截断超限文件",
                  _J.cap_log(big, max_bytes=100 * 1024) is True)
        _lg_check("截断后不超上限",
                  os.path.getsize(big) <= 100 * 1024 + 4096,
                  os.path.getsize(big))
        raw = open(big, "rb").read()
        _lg_check("头部与尾部都保留（不静默丢信息）",
                  raw.startswith(head_mark) and raw.endswith(tail_mark))
        _lg_check("留了省略说明", "中间省略" in raw.decode("utf-8", "replace"))
        small = os.path.join(d, "small.log")
        with open(small, "wb") as f:
            f.write(b"tiny")
        _lg_check("小文件不动",
                  _J.cap_log(small, max_bytes=1024) is False
                  and open(small, "rb").read() == b"tiny")

        def _mk(name, mb, age_days=0):
            p = os.path.join(d, name)
            with open(p, "wb") as f:
                f.write(b"y" * int(mb * 1024 * 1024))
            tt = _t.time() - age_days * 86400
            os.utime(p, (tt, tt))
            return p

        old = _mk("old.log", 1, age_days=10)
        _mk("fresh.log", 1)
        huge = _mk("inline-huge.log", 4)
        live = _mk("live.log", 3)

        class _P:
            def poll(self):
                return None        # 假装还在跑

        _J.JOBS["lg-live"] = {"proc": _P(), "out": live, "name": "t",
                              "cmd": "t"}
        try:
            st = _J.prune_logs(keep_days=7, max_total_mb=64,
                               max_bytes=1024 * 1024)
            _lg_check("过期日志被删",
                      os.path.basename(old) in st["expired"], st["expired"])
            _lg_check("超限日志被封顶",
                      os.path.basename(huge) in st["capped"], st["capped"])
            _lg_check("在跑的日志被跳过且体积不变",
                      st["skipped_live"] >= 1
                      and os.path.getsize(live) == 3 * 1024 * 1024)
            _lg_check("统计里报了释放字节数",
                      st["freed_bytes"] > 0, st["freed_bytes"])
            st2 = _J.prune_logs(keep_days=7, max_total_mb=1,
                                max_bytes=1024 * 1024)
            _lg_check("总量封顶会删最旧的",
                      len(st2["overflow"]) > 0, st2["overflow"])
            _lg_check("被保护的日志在总量封顶里也没被删",
                      os.path.exists(live))
            _lg_check("keep_days=0 不按时间删",
                      _J.prune_logs(keep_days=0,
                                    max_total_mb=0)["expired"] == [])
        finally:
            _J.JOBS.pop("lg-live", None)
        _lg_check("reap_orphans 已挂接日志治理",
                  isinstance(_J.reap_orphans().get("logs"), dict))
    finally:
        if saved is None:
            try:
                del _J.config.JOB_DIR
            except Exception:
                pass
        else:
            _J.config.JOB_DIR = saved
        _sh.rmtree(d, ignore_errors=True)


_lg_run()
fails.extend(_lg_fails)

# ── F) 索引损坏必须留档（[2026-10-15] 本轮补）─────────────────────
# 原来 `_read_index` 遇到坏索引只"当空处理"、**不留档**，而紧接着的 `_persist`
# 会用只含新任务的字典整份 replace —— 其他在跑任务的 pid 记录被一起抹掉，
# 重启后再也列不出、也回收不了。现在先改名留档，再回空库。
print()
print("=== F) 索引损坏 -> .corrupt 留档 ===")
_ip = J.index_path()
_garbage = "{坏掉的 json"
# 前面 E) 收尾时把 JOB_DIR 整个删了（rmtree），这里自己建回来再测
os.makedirs(os.path.dirname(_ip), exist_ok=True)
with open(_ip, "w", encoding="utf-8") as f:
    f.write(_garbage)
_d = J._read_index()
check_true("坏索引回空库（不抛）", not (_d.get("jobs") or {}), _d)
_bad = [x for x in os.listdir(os.path.dirname(_ip)) if ".corrupt-" in x]
check_true("坏索引被改名留档（不是静默丢弃）", len(_bad) >= 1, _bad)
_kept = ""
if _bad:
    with open(os.path.join(os.path.dirname(_ip), _bad[0]),
              encoding="utf-8") as f:
        _kept = f.read()
check("留档内容与损坏时逐字节一致", _kept, _garbage)

print()
if fails:
    print("失败 %d 项：%s" % (len(fails), "; ".join(fails)))
    sys.exit(1)
print("jobs 持久化 / 僵尸回收 / 前台流式 测试全部通过")
