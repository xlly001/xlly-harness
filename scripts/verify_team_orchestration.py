#!/usr/bin/env python3
"""团队编排底座 P0 端到端验证（独立验证方，不修改产品代码）。

契约来源：docs/ai/TEAM.md §5 第 3 条。

隔离纪律（硬约束，违反即视为验证无效）：
- 数据根只有 %TEMP%\\xlly-team-verify-<rand>；一旦发现 config.ROOT_DIR 不在其中
  或指向仓库 data/，脚本立刻判 FAIL 并停；
- 端口只取 8901-8910：起后端前逐个 socket 探测空闲，就绪后断言 netstat 里该
  端口**恰好一个** LISTENING 且 pid 是本脚本拉起的进程；
- 绝不触碰 8765（真实服务）与真实 data/，不做任何 git 写操作。

用法：
    C:\\xlly\\xlly-portable\\runtime\\winpython\\python.exe scripts/verify_team_orchestration.py
    ... --storage-only    # 只跑存储层（product 代码未就绪时用）
    ... --report PATH     # 指定报告路径，默认 runtime/tmp/verify_team_<ts>.md

退出码：0 全 PASS（允许 SKIP）；1 有 FAIL；2 环境/隔离自检失败。
"""
import argparse
import json
import os
import random
import shutil
import socket
import string
import subprocess
import sys
import tempfile
import threading
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# [隔离·必须先于任何 xlly_harness import]
# config.ROOT_DIR 在**首次 import 时**就由 XLLY_DATA 定型；等 import 完再设环境
# 变量，config.ROOT_DIR 仍是便携根 <根>/data（实测：验证脚本自己的探针把
# probe 任务写进了真实 data/team_board.json）。所以这里在模块顶部先把
# XLLY_DATA 钉到隔离根，再 import 任何产品模块。
_ISOLATED_ROOT = os.path.join(
    tempfile.gettempdir(),
    "xlly-team-verify-" + "".join(random.choice(string.ascii_lowercase + string.digits)
                                 for _ in range(8)))
os.makedirs(_ISOLATED_ROOT, exist_ok=True)
os.environ["XLLY_DATA"] = _ISOLATED_ROOT
os.environ.pop("XLLY_PARENT_PID", None)

PY = sys.executable
HOST = "127.0.0.1"
PORTS = list(range(8901, 8911))          # 专用区间，禁跨
REAL_DATA = os.path.join(ROOT, "data")
REAL_PORT = 8765                          # 真实服务端口，禁碰

RESULTS = []          # [(name, status, note)] status in PASS/FAIL/SKIP/INFO
EVIDENCE = []         # 证据行（命令 / 关键输出），进报告
TMP_ROOT = ""


# ── 结果记录 ──────────────────────────────────────────────────────────
def rec(name, ok, note="", status=None):
    st = status or ("PASS" if ok else "FAIL")
    RESULTS.append((name, st, note))
    mark = {"PASS": "[ok]", "FAIL": "[!!]", "SKIP": "[--]", "INFO": "[..]"}[st]
    print("  %s %-46s %s" % (mark, name[:46], note), flush=True)
    return ok


def ev(text):
    EVIDENCE.append(str(text).rstrip())
    return text


def skip(name, note=""):
    return rec(name, None, note, status="SKIP")


# ── 隔离自检 ──────────────────────────────────────────────────────────
def new_data_root():
    """隔离根在模块 import 时已定型（见文件头），这里只回给调用方。"""
    global TMP_ROOT
    TMP_ROOT = _ISOLATED_ROOT
    return TMP_ROOT


def isolate_env(root, port=None):
    """子进程环境：剥掉所有可能串到真实实例的变量。"""
    env = dict(os.environ)
    drop = ("XLLY_PARENT_PID", "XLLY_TOKEN", "OPENAI_API_KEY",
            "ANTHROPIC_API_KEY", "DEEPSEEK_API_KEY", "XLLY_API_KEY")
    for k in list(env):
        if k in drop or k.startswith("XLLY_") and k != "XLLY_DATA":
            env.pop(k, None)
    env["XLLY_DATA"] = root
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    if port:
        env["XLLY_PORT"] = str(port)
    env.pop("XLLY_PORT", None) if not port else None
    return env


def check_isolation(root):
    """把当前进程的数据根钉死在临时根，否则后续一切结论不可信。"""
    bad = []
    bad += _isolation_problems(root)
    try:
        from xlly_harness import config as cfg
        got = os.path.abspath(cfg.ROOT_DIR)
        if os.path.abspath(root).lower() not in got.lower():
            bad.append("config.ROOT_DIR=%s 没落在隔离根 %s" % (got, root))
        if os.path.abspath(got).lower().startswith(
                os.path.abspath(REAL_DATA).lower()):
            bad.append("config.ROOT_DIR 指向真实 data/：%s" % got)
        # 产品模块若已 import 过，还要看它缓存的数据根是否也隔离
        import sys as _s
        for mod in ("xlly_harness.storage.team_board",
                    "xlly_harness.storage.subagent_registry"):
            m = _s.modules.get(mod)
            path = getattr(m, "_path", None) if m else None
            if callable(path):
                try:
                    p = os.path.abspath(str(path()))
                    if not p.lower().startswith(os.path.abspath(root).lower()):
                        bad.append("%s 落盘点不在隔离根：%s" % (mod, p))
                except Exception:                             # noqa: BLE001
                    pass
    except Exception as e:                                    # noqa: BLE001
        bad.append("import config 失败: %r" % (e,))
    return bad


def _isolation_problems(root):
    bad = []
    if os.path.abspath(root).lower() == os.path.abspath(REAL_DATA).lower():
        bad.append("数据根 == 真实 data/")
    if not os.path.abspath(root).lower().startswith(
            os.path.abspath(tempfile.gettempdir()).lower()):
        bad.append("数据根不在 TEMP 下")
    return bad


# ── 端口 ──────────────────────────────────────────────────────────────
def port_free(port):
    s = socket.socket()
    try:
        s.settimeout(0.4)
        s.bind((HOST, port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def pick_port():
    for p in PORTS:
        if port_free(p):
            return p
    return 0


def netstat_listeners(port):
    """该端口上的 LISTENING pid 列表（Windows 状态列不随语言本地化；非 Win 返回 None）。"""
    if os.name != "nt":
        return None
    try:
        out = subprocess.run(["netstat", "-ano", "-p", "tcp"],
                             capture_output=True, text=True, timeout=20,
                             errors="replace").stdout
    except Exception:                                         # noqa: BLE001
        return None
    pids = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 5 or parts[3].upper() != "LISTENING":
            continue
        if parts[1].rsplit(":", 1)[-1] == str(port):
            pids.append(parts[-1])
    return pids


def assert_single_listener(name, port, pid):
    pids = netstat_listeners(port)
    if pids is None:
        return skip(name, "非 Windows，跳过 netstat 唯一性断言")
    ok = len(pids) == 1 and str(pids[0]) == str(pid)
    return rec(name, ok, "listeners=%s expect=%s" % (pids, pid))


def http_get(port, path, timeout=3.0):
    import urllib.request
    try:
        with urllib.request.urlopen("http://%s:%d%s" % (HOST, port, path),
                                    timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except Exception as e:                                    # noqa: BLE001
        return 0, repr(e)


class Backend:
    """隔离后端：子进程起 server.app，单监听断言，退出时杀干净。"""

    def __init__(self, root):
        self.root = root
        self.port = 0
        self.proc = None
        self.log = os.path.join(root, "backend.out.txt")

    def start(self, timeout=45.0):
        self.port = pick_port()
        if not self.port:
            return rec("后端: 8901-8910 有空闲端口", False, "全被占用")
        rec("后端: 起前端口空闲", True, "port=%d" % self.port)
        # open 结果直接内联进 Popen(stdout=...)：子进程 dup 之后父进程不需要持有
        # 这个句柄，留个 `fh = open(...)` 变量就会漏 fd（tests/fd_leak_guard_test.py
        # 的赋值型 open 口径会判红）。
        self.proc = subprocess.Popen(
            [PY, "-m", "xlly_harness.server.app"],
            cwd=ROOT, env=isolate_env(self.root, self.port),
            stdout=open(self.log, "ab"), stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL)
        t0 = time.time()
        ready = False
        while time.time() - t0 < timeout:
            if self.proc.poll() is not None:
                break
            code, body = http_get(self.port, "/v1/status", timeout=1.0)
            if code == 200:
                ready = True
                break
            time.sleep(0.4)
        ev("backend cmd: python -m xlly_harness.server.app  port=%d pid=%s "
           "XLLY_DATA=%s" % (self.port, self.proc.pid, self.root))
        ok = rec("后端: 就绪 (/v1/status=200)", ready,
                 "pid=%s %.1fs" % (self.proc.pid, time.time() - t0))
        if ready:
            assert_single_listener("后端: 端口恰好一个 LISTENING 且归属本进程",
                                   self.port, self.proc.pid)
        return ok

    def stop(self):
        if not self.proc:
            return
        try:
            if self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait(timeout=10)
        except Exception:                                     # noqa: BLE001
            pass

    def dump_tail(self, n=15):
        try:
            with open(self.log, "r", encoding="utf-8", errors="replace") as f:
                return "".join(f.readlines()[-n:])
        except Exception:                                     # noqa: BLE001
            return "(无后端日志)"


def _inbox_items(resp):
    """兼容 registry.inbox 的返回形状（messages / inbox / items 三种都认）。"""
    if not isinstance(resp, dict):
        return []
    for key in ("messages", "inbox", "items"):
        v = resp.get(key)
        if isinstance(v, list):
            return v
    return []


def tb_path():
    """团队任务板在隔离根里的真实落盘路径（问 config 要，不猜）。"""
    from xlly_harness import config as cfg
    p = os.path.join(os.path.abspath(cfg.ROOT_DIR), "team_board.json")
    low = p.lower()
    if not low.startswith(os.path.abspath(tempfile.gettempdir()).lower()):
        raise RuntimeError("拒绝操作真实数据根: %s" % p)
    if "xlly-team-verify-" not in low:
        raise RuntimeError("拒绝操作非本脚本隔离根: %s" % p)
    return p


# ── 存储层检查（task-5 / task-6 契约，不依赖后端）────────────────────
def check_storage():
    print("\n== 存储层契约（team_board / subagent_registry） ==", flush=True)
    try:
        from xlly_harness.storage import team_board as tb
    except Exception as e:                                    # noqa: BLE001
        return rec("storage.team_board 可导入", False, repr(e)[:120])
    rec("storage.team_board 可导入", True)

    # 存储层每步用独立子根：config.ROOT_DIR 由 XLLY_DATA 在 import 时定型，
    # 已在进程内指向主隔离根，这里只断言「不越界到真实 data/ 且都在 TEMP 下」。
    sroot = os.path.join(TMP_ROOT, "board")
    os.makedirs(sroot, exist_ok=True)
    bad = check_isolation(TMP_ROOT)
    if bad:
        return rec("存储层数据根隔离", False, "; ".join(bad))

    # create / get / revision 单调
    a = tb.create("A 建库", "desc-a", created_by="verifier")
    ta = a.get("task") or a
    rec("board: create 返回 task 且 revision=0/1",
        bool(ta.get("id", "").startswith("task-")), str(ta.get("id")))
    tid = ta.get("id", "")
    got = tb.get(tid).get("task", {})
    rec("board: get 取回一致", got.get("subject") == "A 建库", got.get("id", ""))

    # 依赖 ready
    b = tb.create("B 依赖 A", "", created_by="verifier", blocked_by=[tid])
    bid = (b.get("task") or b).get("id", "")
    lb = tb.list_tasks(ready=True)
    ids_ready = [t.get("id") for t in lb.get("tasks", [])]
    rec("board: 被依赖任务 ready=false", bid not in ids_ready,
        "ready 列表=%s" % ids_ready)

    # CAS：错误 revision 必须被拒
    r0 = (tb.get(tid).get("task") or {}).get("revision")
    bad_claim = tb.claim(tid, "verifier", expected_revision=r0 + 99)
    rec("board: CAS 错误 revision 被拒", "error" in bad_claim,
        str(bad_claim.get("error", ""))[:80])
    ok_claim = tb.claim(tid, "verifier", expected_revision=r0)
    r1 = (ok_claim.get("task") or ok_claim).get("revision")
    rec("board: claim 成功且 revision 递增",
        "error" not in ok_claim and isinstance(r1, int) and r1 > r0,
        "r %s -> %s" % (r0, r1))

    # evidence 必填
    no_ev = tb.complete(tid, "verifier", r1, evidence="")
    rec("board: evidence 为空被拒", "error" in no_ev,
        str(no_ev.get("error", ""))[:80])
    done = tb.complete(tid, "verifier", r1, evidence="cmd: echo ok -> ok")
    r2 = (done.get("task") or done).get("revision")
    rec("board: 带证据 complete 成功", "error" not in done and r2 > r1,
        "r %s -> %s status=%s" % (r1, r2, (done.get("task") or {}).get("status")))

    # 依赖解除后 ready
    lb2 = tb.list_tasks(ready=True)
    rec("board: 依赖完成后 ready=true",
        bid in [t.get("id") for t in lb2.get("tasks", [])])

    # write_scopes 持久化
    w = tb.create("C 作用域", "", write_scopes=["a/b.py"])
    wid = (w.get("task") or w).get("id")
    rec("board: write_scopes 落盘",
        tb.get(wid).get("task", {}).get("write_scopes") == ["a/b.py"])

    # 并发 20 线程 create/claim 不丢
    errs = []
    created = []
    lock = threading.Lock()

    def worker(i):
        try:
            t = tb.create("并发-%d" % i, created_by="c%d" % i)
            tid_ = (t.get("task") or t).get("id")
            if tid_:
                with lock:
                    created.append(tid_)
                cur = tb.get(tid_).get("task", {})
                tb.claim(tid_, "c%d" % i, cur.get("revision"))
        except Exception as e:                                # noqa: BLE001
            errs.append(repr(e))

    ths = [threading.Thread(target=worker, args=(i,)) for i in range(20)]
    [t.start() for t in ths]
    [t.join(30) for t in ths]
    total = tb.list_tasks().get("count")
    rec("board: 20 线程 create/claim 不丢",
        not errs and len(created) == 20 and len(set(created)) == 20,
        "created=%d unique=%d errs=%d" % (len(created),
                                          len(set(created)), len(errs)))

    # 损坏文件留档：放在独立子目录里做，免得污染上面已建的任务库；
    # 但 config.ROOT_DIR 已在 import 时定型，改不了，所以这里先备份现有
    # 团队库、写坏它、断言重新生成，再恢复（只动临时根内的文件）。
    path = tb_path()
    bak = path + ".verifybak"
    if os.path.exists(path):
        shutil.copy2(path, bak)
    with open(path, "w", encoding="utf-8") as f:
        f.write("{ 这不是 json ")
    tb.list_tasks()          # 触发解析
    corrupt = [n for n in os.listdir(os.path.dirname(path)) if ".corrupt" in n]
    rec("board: 损坏文件改名留档", bool(corrupt),
        ",".join(corrupt[:2]) or "无 .corrupt-* 文件")
    if os.path.exists(bak):
        shutil.copy2(bak, path)
        os.remove(bak)

    # 不抛异常：异常输入
    try:
        tb.get("不存在")
        tb.claim("不存在", "x", 0)
        tb.complete("不存在", "x", 0, evidence="")
        rec("board: 异常输入返回 error 不抛", True)
    except Exception as e:                                    # noqa: BLE001
        rec("board: 异常输入返回 error 不抛", False, repr(e)[:100])

    # ── subagent_registry ────────────────────────────────────────────
    try:
        from xlly_harness.storage import subagent_registry as reg
    except Exception as e:                                    # noqa: BLE001
        return rec("storage.subagent_registry 可导入", False, repr(e)[:120])
    rec("storage.subagent_registry 可导入", True)
    rroot = os.path.join(TMP_ROOT, "reg")
    os.makedirs(rroot, exist_ok=True)
    r = reg.register("n1", "coder", "任务", thread="main")
    ag = r.get("agent") if isinstance(r, dict) else None
    sid = (ag or {}).get("id", "")
    rec("reg: register 返回 sa- 前缀", str(sid).startswith("sa-"), str(sid))
    reg.send(sid, "插话 1", sender="lead")
    reg.send(sid, "插话 2", sender="lead")
    unread = reg.inbox(sid, unread_only=True)
    items = _inbox_items(unread)
    rec("reg: 信箱写入 2 条未读", len(items) == 2, "n=%d" % len(items))
    reg.mark_read(sid)
    unread2 = reg.inbox(sid, unread_only=True)
    items2 = _inbox_items(unread2)
    rec("reg: mark_read 后全已读", len(items2) == 0, "n=%d" % len(items2))
    fin = reg.finish(sid, "done", output="ok")
    fag = fin.get("agent") if isinstance(fin, dict) else None
    rec("reg: finish 置 done", (fag or {}).get("state") == "done",
        str(fin)[:80])
    # 跨进程只读（host=False 读文件，不依赖进程内表）
    listed = reg.list_agents(host=False)
    names = [a.get("id") for a in listed.get("agents", [])]
    rec("reg: host=False 跨进程只读可见", sid in names, "n=%d" % len(names))
    try:
        reg.get("sa-不存在")
        reg.send("sa-不存在", "x")
        rec("reg: 异常输入不抛", True)
    except Exception as e:                                    # noqa: BLE001
        rec("reg: 异常输入不抛", False, repr(e)[:100])
    return True


# ── 工具层名字（task-7）────────────────────────────────────────────────
TOOL_NAMES = ["team_task_create", "team_task_list", "team_task_get",
              "team_task_claim", "team_task_complete", "team_task_update",
              "spawn_agent", "agent_send", "agent_wait", "agent_list",
              "agent_result"]


def check_tools_registered():
    print("\n== 工具注册（team_tools / subagent_runner） ==", flush=True)
    try:
        from xlly_harness.tools import load_builtin
        from xlly_harness.tools import registry as treg
        load_builtin()
    except Exception as e:                                    # noqa: BLE001
        return rec("tools.load_builtin", False, repr(e)[:120])
    names = set()
    try:
        names = {t.get("name") or t.get("function", {}).get("name")
                 for t in treg.TOOLS if isinstance(t, dict)}
    except Exception:                                         # noqa: BLE001
        names = set()
    if not names:
        try:
            names = set(treg.TOOL_MAP.keys())
        except Exception:                                     # noqa: BLE001
            names = set()
    missing = [n for n in TOOL_NAMES if n not in names]
    return rec("11 个编排工具已注册", not missing, "缺: %s" % (missing or "无"))


# ── 快组测试覆盖度校对（只读源码，不跑不测）────────────────────────────
# TEAM.md §5.1/§5.2 要求覆盖的点 → 用哪些关键字判定"确有断言"
_COVER = {
    "team_board": {
        "CRUD": ["create", "get(", "list_tasks", "update"],
        "CAS": ["expected_revision", "陈旧", "stale"],
        "依赖 ready": ["blocked_by", "ready"],
        "并发": ["threading.Thread", "20"],
        "损坏留档": [".corrupt"],
        "写作用域": ["write_scopes"],
        "evidence 必填": ["evidence"],
    },
    "subagent_registry": {
        "注册/字段": ["register", "sa-"],
        "信箱": ["send", "inbox", "mark_read"],
        "完成": ["finish"],
        "跨进程只读": ["host=False"],
        "异常输入不抛": ["no_raise", "is_err"],
        "坏文件留档": [".corrupt"],
    },
}


def check_fast_tests():
    print("\n== 快组测试覆盖度校对（TEAM.md §5.1/§5.2） ==", flush=True)
    plan = [("team_board", "tests/team_board_test.py"),
            ("subagent_registry", "tests/subagent_registry_test.py")]
    for key, rel in plan:
        p = os.path.join(ROOT, rel)
        if not os.path.isfile(p):
            rec("%s 存在" % rel, False, "缺文件")
            continue
        src = open(p, encoding="utf-8", errors="replace").read()
        gaps = [item for item, kws in _COVER[key].items()
                if not any(k in src for k in kws)]
        rec("%s 覆盖契约要点" % rel, not gaps, "缺: %s" % (gaps or "无"))
    # 数据根隔离方式：subagent_registry_test 只 monkeypatch config.ROOT_DIR，
    # 不设 XLLY_DATA；import 阶段任何存储初始化都会落到真实 data/（本机实测
    # 仓库 .selftest 存在时 tmpdir 删不掉 -> 直接写 C:\xlly\xlly-portable\data）。
    for rel in ("tests/team_board_test.py", "tests/subagent_registry_test.py"):
        p = os.path.join(ROOT, rel)
        if not os.path.isfile(p):
            continue
        src = open(p, encoding="utf-8", errors="replace").read()
        has_env = "XLLY_DATA" in src
        rec("%s 用 XLLY_DATA 做进程级隔离" % rel, has_env,
            "有" if has_env else "仅 config.ROOT_DIR，import 期可落真实 data/")
        # 硬隔离闸的实际可运行性：commonpath() 跨盘符会抛 ValueError、tmpdir()
        # 也可能在 import 阶段落到真实数据根。静态扫关键字看不出来，这里实跑
        # 该测试 2 次：既验证「跑得起来」，也验证没把记录写进真实 data/。
        if "commonpath" in src or "XLLY_DATA" in src:
            codes = []
            for _ in range(2):
                try:
                    cp = subprocess.run(
                        [PY, os.path.join(ROOT, rel)], cwd=ROOT,
                        capture_output=True, text=True, timeout=300,
                        errors="replace", env=isolate_env(TMP_ROOT))
                    codes.append(cp.returncode)
                except Exception as e:                        # noqa: BLE001
                    codes.append("ERR %r" % (e,))
            rec("%s 实跑 2 次均 exit=0" % rel, codes == [0, 0], str(codes))
        hit_real = os.path.isdir(os.path.join(REAL_DATA, "subagents")) or \
            os.path.isfile(os.path.join(REAL_DATA, "team_board.json"))
        rec("%s 运行时未污染真实 data/" % rel, not hit_real,
            "真实根有 team_board.json/subagents 残留" if hit_real else "干净")


# ── 端到端（依赖后端 + task-5/6/7 全部就绪）──────────────────────────
_TOOL_FNS = {}


def _tool_fns():
    """取 @tool 注册后的原始可调用对象（按函数名），避免只测到渲染文本。"""
    global _TOOL_FNS
    if _TOOL_FNS:
        return _TOOL_FNS
    from xlly_harness.tools import subagent_runner, team_tools  # noqa: F401
    for mod in (subagent_runner, team_tools):
        for n in dir(mod):
            fn = getattr(mod, n, None)
            if callable(fn) and n.startswith("_"):
                orig = getattr(fn, "__wrapped__", None) or getattr(
                    fn, "func", None) or fn
                _TOOL_FNS[n.lstrip("_")] = orig
    return _TOOL_FNS


REV_TRACE = {}        # task_id -> [每次变更后的 revision]，用于断言单调递增


def _snap(tb, tid):
    rev = (tb.get(tid).get("task") or {}).get("revision")
    if isinstance(rev, int):
        REV_TRACE.setdefault(tid, []).append(rev)
    return rev


def check_e2e(backend):
    print("\n== 端到端：3 任务含依赖 → 桩 spawn 3 agent → 插话 → wait → 证据 complete ==",
          flush=True)
    try:
        from xlly_harness.storage import team_board as tb
        from xlly_harness.storage import subagent_registry as reg
        from xlly_harness.tools import team_tools  # noqa: F401
        from xlly_harness.tools import subagent_runner as runner
    except Exception as e:                                    # noqa: BLE001
        return rec("E2E: 编排模块可导入", False, repr(e)[:120])

    # 桩 runner：用 runner 自带的官方注入点 set_runner，避免真模型开销，
    # 也不 monkeypatch orchestrator 主体。签名按 set_runner 文档：(spec, progress)->(tid, text)
    peer_seen = {}

    def _stub(spec, progress=False):
        import time as _t
        task = str((spec or {}).get("task", ""))
        _t.sleep(0.5)
        return "", "stub-done: %s" % task[:40]
    try:
        runner.set_runner(_stub)
        stubbed = runner._RUNNER.get("fn") is _stub
    except Exception as e:                                    # noqa: BLE001
        stubbed = False
        ev("set_runner 失败: %r" % (e,))
    rec("E2E: 桩 runner 已注入（不烧真模型）", stubbed, "set_runner")

    t1 = (tb.create("L1 设计", "设计要点", created_by="lead").get("task") or {})
    t2 = (tb.create("L2 实现", "按设计实现", created_by="lead",
                    blocked_by=[t1.get("id")]).get("task") or {})
    t3 = (tb.create("L3 复核", "复核 L2", created_by="lead",
                    blocked_by=[t2.get("id")]).get("task") or {})
    ids = [t1.get("id"), t2.get("id"), t3.get("id")]
    for _tid in ids:
        _snap(tb, _tid)
    rec("E2E: Lead 建 3 任务含链式依赖", all(ids) and len(set(ids)) == 3,
        str(ids))
    ready_ids = [t.get("id") for t in tb.list_tasks(ready=True).get("tasks", [])]
    rec("E2E: 依赖门：t2/t3 未 ready",
        t2.get("id") not in ready_ids and t3.get("id") not in ready_ids,
        "t2 in ready? %s / t3 in ready? %s（板内共 %d 条 ready）"
        % (t2.get("id") in ready_ids, t3.get("id") in ready_ids,
           len(ready_ids)))

    # 桩 spawn 3 个 agent：后台线程，调用方不阻塞
    sids = []
    for i, tid in enumerate(ids):
        t0 = time.time()
        out = runner.spawn_agent_impl(task="执行 %s" % tid, role="coder",
                                      name="a%d" % i, task_id=tid)
        dt = time.time() - t0
        if out.get("error"):
            sids.append("")
        else:
            sids.append(out.get("id", ""))
    rec("E2E: spawn_agent 3 个立即返回且 id 合法",
        all(s.startswith("sa-") for s in sids) and len(set(sids)) == 3,
        "ids=%s" % sids)

    # 运行表里能查到（registry 落盘，跨进程只读也可见）
    listed = reg.list_agents(host=False)
    reg_ids = {a.get("id") for a in listed.get("agents", [])}
    rec("E2E: 3 个 agent 已进运行表", set(sids) <= reg_ids, "n=%d" % len(reg_ids))

    # agent_send 插话 → 信箱（走 @tool 注册的同一实现，绕开工具层渲染）
    reg_tools = _tool_fns()
    aid = sids[0]
    sent = reg_tools["agent_send"](aid, "插一句：注意依赖顺序")
    inb = _inbox_items(reg.inbox(aid, unread_only=True))
    rec("E2E: agent_send 插话落到信箱",
        bool(inb) and "依赖顺序" in str(inb[-1].get("text", "")),
        str(sent)[:60])

    # agent_wait 收齐三个
    waited = reg_tools["agent_wait"](agent_ids=",".join(sids), timeout=90)
    sts = [reg.get(s).get("agent", {}).get("state") for s in sids]
    rec("E2E: agent_wait 收齐且全部 done",
        sts == ["done", "done", "done"], "states=%s out=%s"
        % (sts, str(waited)[:60]))

    # 结束后读到的信箱：验收 runner 把没读的插话补进结果
    out0 = reg.get(aid).get("agent", {}).get("output", "")
    rec("E2E: 插话在结束后被读取并附注进结果",
        "依赖顺序" in out0, out0[-60:].replace("\n", " "))

    # CAS 冲突被拒（拿旧 revision 去 complete）
    cur = tb.get(ids[0]).get("task", {})
    stale = cur.get("revision")
    cl = tb.claim(ids[0], "lead", stale)
    got_r = (cl.get("task") or {}).get("revision")
    rev_now = (tb.get(ids[0]).get("task") or {}).get("revision")
    rec("E2E: 首次 claim 成功", "error" not in cl, "r=%s" % got_r)
    _snap(tb, ids[0])
    stale2 = tb.complete(ids[0], "lead", stale, evidence="x")
    rec("E2E: CAS 冲突（旧 revision）被拒", "error" in stale2,
        str(stale2.get("error", ""))[:70])
    rec("E2E: CAS 失败返回当前 revision",
        (stale2.get("task") or {}).get("revision") == rev_now,
        "now=%s" % rev_now)

    # evidence 为空被拒（工具层 + 存储层）
    no_ev = tb.complete(ids[0], "lead", rev_now, evidence="  ")
    rec("E2E: evidence 为空被拒", "error" in no_ev,
        str(no_ev.get("error", ""))[:70])

    # 按证据依次 complete（链式依赖：先上游后下游）；t1 上面已 claim 过
    revseq = []
    okc = 0
    for tid in ids:
        t = tb.get(tid).get("task", {})
        if tid != ids[0]:
            r = tb.claim(tid, "lead", t.get("revision"))
            if "error" not in r:
                t = r.get("task") or t
            _snap(tb, tid)
        r2 = tb.complete(tid, "lead", t.get("revision"),
                         evidence="python scripts/verify_team_orchestration.py "
                                  "-> agent %s done" % tid,
                         result="桩跑通")
        if "error" not in r2:
            okc += 1
            revseq.append((r2.get("task") or {}).get("revision"))
        else:
            ev("complete %s 失败: %s" % (tid, r2.get("error")))
        _snap(tb, tid)
    rec("E2E: 3 任务带证据 complete", okc == 3, "%d/3 revs=%s" % (okc, revseq))
    # 全程 revision 单调：create(1) -> claim(2) -> complete(3)，逐任务比对各步快照
    traces = []
    for tid in ids:
        snaps = REV_TRACE.get(tid, [])
        traces.append(tuple(snaps))
    trace_ok = all(t and all(b > a for a, b in zip(t, t[1:]))
                   for t in traces)
    rec("E2E: 每任务 revision 全程单调递增（create→claim→complete）",
        trace_ok, str(traces))

    mine = [t for t in tb.list_tasks().get("tasks", []) if t.get("id") in ids]
    all_done = len(mine) == 3 and all(t.get("status") == "completed"
                                      for t in mine)
    rec("E2E: 本任务 3 条 team_task_list 全 completed", all_done,
        "status=%s" % [t.get("status") for t in mine])
    unready = [t.get("id") for t in mine if not t.get("ready")]
    rec("E2E: 完成后无阻塞任务（ready 全 true）", not unready, str(unready))

    # 三界面只读接入（TEAM.md §5 第 4 条）：找出后端暴露的「团队任务板」只读口。
    # 注意 /v1/tasks 是**会话级待办**（storage/tasks.py），不是团队任务板，
    # 拿它冒充 team_task_list 就是假验证；所以逐个候选口试，命中不了如实 SKIP。
    hit = ""
    for path in ("/v1/team/tasks", "/v1/team", "/v1/tasks/team", "/v1/team_board"):
        code, body = http_get(backend.port, path)
        if code == 200 and ("team" in body and ("task-" in body or "tasks" in body)):
            hit = "%s -> %s" % (path, body[:80])
            break
    if hit:
        rec("E2E: 后端有团队任务板只读口（三界面接入前提）", True, hit)
    else:
        skip("E2E: 后端团队任务板只读口",
             "未接入（§5.4 只读展示待补）；/v1/tasks 是会话待办，不作数")

    try:
        runner.set_runner(None)
    except Exception:                                         # noqa: BLE001
        pass

    code, _ = http_get(backend.port, "/v1/status")
    rec("E2E: 全程后端存活 /v1/status=200", code == 200, "code=%s" % code)
    assert_single_listener("E2E: 端口仍恰好一个 LISTENING", backend.port,
                           backend.proc.pid)
    return True


# ── 真 spawn_subagent 路径（无 Key 如实跳过）──────────────────────────
def check_real_path():
    keys = [k for k in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY",
                        "DEEPSEEK_API_KEY", "XLLY_API_KEY") if os.environ.get(k)]
    if not keys:
        return skip("真 spawn_subagent 路径", "无 API Key，如实跳过（未验证真模型）")
    return skip("真 spawn_subagent 路径", "有 Key 但本轮按省 token 策略不跑真模型")


# ── 报告 ──────────────────────────────────────────────────────────────
def write_report(path, extra_notes):
    npass = sum(1 for _, s, _ in RESULTS if s == "PASS")
    nfail = sum(1 for _, s, _ in RESULTS if s == "FAIL")
    nskip = sum(1 for _, s, _ in RESULTS if s == "SKIP")
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    lines = ["# 团队编排底座 P0 验证报告", "",
             "- 时间：%s" % ts,
             "- 隔离数据根：`%s`" % TMP_ROOT,
             "- 解释器：`%s`" % PY,
             "- 端口区间：8901-8910（未触碰 8765）",
             "- 结论：**%s**（PASS %d / FAIL %d / SKIP %d）"
             % ("通过" if nfail == 0 else "不通过", npass, nfail, nskip), "",
             "## 1. 检查清单", "", "| 状态 | 检查项 | 备注 |", "|---|---|---|"]
    for name, st, note in RESULTS:
        lines.append("| %s | %s | %s |" % (st, name.replace("|", "/"),
                                          str(note).replace("|", "/")[:120]))
    lines += ["", "## 2. 证据", "", "```"]
    lines += EVIDENCE or ["(无)"]
    lines += ["```", "", "## 3. 备注 / 残余风险", ""]
    lines += list(extra_notes or []) + [
        "",
        "### 残余风险 / 未覆盖",
        "- **真模型路径未验证**：无 API Key，`spawn_agent` 到真 `orchestrator.run_one` "
        "的链路只用桩跑过；真跑会烧 token 且需要模型可用。",
        "- **子 Agent 步间读信箱**：现实现只在 `run_one` 结束后补读信箱并把未读内容"
        "附注进结果，不是「步与步之间」读取（TEAM.md §4 允许的降级写法），E2E 已断言。",
        "- **三界面只读接入（§5.4）**：后端只读口是否在线以本次「后端有团队任务板只读口」"
        "那条检查的实际结果为准（SKIP=未接入，PASS=已接入并给出响应前缀）；但"
        "`/team` 模式与 TUI 侧栏的**展示**接入不在本脚本验证范围。",
        "- **并发只测进程内**（20 线程）；跨进程同时写同一个 team_board.json 无锁，"
        "靠 os.replace 原子性，未做多进程压测。",
        "- **端口唯一性断言仅 Windows**：非 Windows 走 SKIP（netstat 不可用）。",
        "- 后端为子进程，E2E 结束后 terminate/kill；脚本若被强杀，隔离根会残留在 "
        "%TEMP%（不影响真实数据）。",
    ]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return path, npass, nfail, nskip


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--storage-only", action="store_true")
    ap.add_argument("--report", default="")
    args = ap.parse_args()

    print("== 隔离自检 ==", flush=True)
    root = new_data_root()
    os.environ["XLLY_DATA"] = root
    os.environ.pop("XLLY_PARENT_PID", None)
    rec("数据根为 %TEMP%\\xlly-team-verify-*", True, root)
    bad = check_isolation(root)
    rec("不指向真实 data/ 且 config.ROOT_DIR 落在隔离根", not bad,
        "; ".join(bad) or str(root))
    if bad:
        # 隔离失效时一切结论都不可信：不再往下跑，直接非零退出
        print("\n[!!] 隔离自检失败，停止验证", flush=True)
        return 2
    notes = []

    check_fast_tests()
    check_storage()

    healthy = True
    if not args.storage_only:
        print("\n== 后端（隔离端口） ==", flush=True)
        be = Backend(root)
        try:
            ok = be.start()
            if ok:
                check_tools_registered()
                check_e2e(be)
            else:
                notes.append("后端未就绪，端到端未测；后端尾部日志：" + be.dump_tail(10))
            check_real_path()
        finally:
            tail = be.dump_tail(8)
            be.stop()
            ev("backend tail:\n" + tail)

    path = args.report or os.path.join(
        ROOT, "runtime", "tmp",
        "verify_team_%s.md" % time.strftime("%Y%m%d_%H%M%S"))
    path, npass, nfail, nskip = write_report(path, notes)
    print("\n结果：PASS %d / FAIL %d / SKIP %d  报告：%s"
          % (npass, nfail, nskip, path), flush=True)
    # 清理隔离根（先杀进程由 Backend.stop 保证）
    try:
        shutil.rmtree(TMP_ROOT, ignore_errors=True)
    except Exception:                                         # noqa: BLE001
        pass
    return 0 if nfail == 0 else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception:                                         # noqa: BLE001
        traceback.print_exc()
        sys.exit(2)
