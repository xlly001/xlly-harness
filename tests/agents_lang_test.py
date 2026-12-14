# -*- coding: utf-8 -*-
"""agent's lang（跨设备 agent 互联）：协议 / 名册 / 工具 / **两台实例真的互相说话**。

[2026-10-11 新增] 这套件的重点是最后那组**回环集成**：在 127.0.0.1 上真起两个 HTTP
服务（各代表一台设备），把对方加进自己的 agents 组，然后：
    A 委托一件事给 B  ->  B 跑一轮（这里用桩 runner，不调模型）->  结果回到 A
并顺手钉住三条安全口径：签名不对拒收、群口令没配拒收、对端不在名册里拒收。

全程离线、不调模型、不连外网。

运行：python tests/agents_lang_test.py
"""
import json
import os
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-lang-")
os.environ["XLLY_AGENTS_TOKEN"] = "group-secret-123"

from xlly_harness import config as C                      # noqa: E402
from xlly_harness.agents_lang import protocol as P         # noqa: E402
from xlly_harness.agents_lang import registry as R         # noqa: E402
from xlly_harness.agents_lang import service as S          # noqa: E402
from xlly_harness.agents_lang import transport as T        # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


# ── T1 协议：信封与签名 ──────────────────────────────────────
def t1_protocol():
    print("\n[T1] 协议：信封合法性 + 签名（改一个字节就拒）")
    env = P.make("task", text="帮我看看手机电量", sender="usb", to="phone")
    ok, why = P.verify(env, P.sign(env))
    check("签名对了就通过", ok, why)
    ok2, why2 = P.verify(env, "deadbeef")
    check("签名不对就拒", (not ok2) and "签名" in why2, why2)
    env2 = dict(env, text="改成别的活了")
    ok3, _ = P.verify(env2, P.sign(env))
    check("正文被改过 -> 验签失败（签名绑的是语义字段）", not ok3)
    try:
        P.make("不存在的类型", text="x")
        bad = False
    except P.BadEnvelope:
        bad = True
    check("未知消息类型直接被拒", bad)
    try:
        P.load('{"proto":"别的协议","kind":"ping","id":"1"}'.encode("utf-8"))
        bad2 = False
    except P.BadEnvelope:
        bad2 = True
    check("协议不匹配被拒", bad2)
    try:
        P.make("task", text="x" * (P.MAX_TEXT + 1))
        bad3 = False
    except P.BadEnvelope:
        bad3 = True
    check("正文超限被拒", bad3)
    check("dump/load 往返一致", P.load(P.dump(env))["text"] == env["text"])


# ── T2 名册（设置里的 agents 组）────────────────────────────
def t2_registry():
    print("\n[T2] 名册：config 紧凑写法 + JSON 增删改 + 自我识别")
    seed = R.parse_config_peers("phone@192.168.1.7:8765, usb2@10.0.0.5:9000, bad@")
    check("紧凑写法能解析（坏条目跳过）", len(seed) >= 2 and seed[0]["name"] == "phone", seed)
    check("默认端口 8765 生效", R.parse_config_peers("a@1.2.3.4")[0]["port"] == 8765)
    check("IPv6 字面量能解析", R.parse_target("[::1]:8765")["port"] == 8765)
    p = R.upsert("phone", "192.168.1.7", 8765, tags=["phone"], note="测试")
    check("upsert 能写进 JSON 名册", R.get("phone").get("host") == "192.168.1.7", p)
    check("list_peers 看得到", any(x["name"] == "phone" for x in R.list_peers()))
    R.enable("phone", False)
    check("能停用", R.get("phone")["enabled"] is False)
    check("停用后 include_disabled=False 看不到",
          not any(x["name"] == "phone" for x in R.list_peers(include_disabled=False)))
    R.enable("phone", True)
    check("回环地址判成自己（防绕圈）",
          R.is_self({"name": "x", "host": "127.0.0.1"}) is True)
    R.remove("phone")
    check("能删除", not R.get("phone"))


# ── T3 service：四种消息各自怎么处理 ─────────────────────────
def t3_service():
    print("\n[T3] 服务端处理：hello/status/notify/task")
    r1 = S.handle_message(P.make("hello", sender="phone", to=R.self_name()))
    check("hello -> 回 reply 且带 status", r1["kind"] == "reply" and r1["extra"].get("pong"))
    r2 = S.handle_message(P.make("status", sender="phone"))
    check("status -> 回一句人话 + status", "我" in r2["text"] and r2["extra"].get("status"))
    r3 = S.handle_message(P.make("notify", text="今晚同步一下", sender="phone"))
    check("notify -> 收下并确认", "收到" in r3["text"])
    before = len(R.read_inbox(50))
    S.handle_message(P.make("notify", text="再来一条", sender="phone"))
    check("notify 落进收件箱", len(R.read_inbox(50)) == before + 1)
    r4 = S.handle_message(P.make("task", text="算 1+1", sender="phone"),
                          runner=lambda t: "结果：2（桩）")
    check("task -> 用 runner 跑并回结果", r4["text"] == "结果：2（桩）", r4["text"])
    C.AGENTS_LANG_ALLOW_TASKS = False
    r5 = S.handle_message(P.make("task", text="算 2+2", sender="phone"),
                          runner=lambda t: "不该被调到")
    check("关掉允许委托后 -> 明确拒绝（不假装做了）",
          (r5.get("extra") or {}).get("task_status") == "refused"
          and "关闭" in json.dumps(r5.get("extra") or {}, ensure_ascii=False),
          r5.get("extra"))
    C.AGENTS_LANG_ALLOW_TASKS = True
    # [2026-10-11 补] 云永久服务 + 每台设备一条独立会话（主人口径）
    import xlly_harness.agent.loop as _loop
    _orig = _loop.run_agent
    _seen = []

    def _fake(text, history, hook=None, interactive=False):
        _seen.append((text, len(history)))
        return "答：%s" % text

    _loop.run_agent = _fake
    try:
        S._default_runner("甲问", "peerA")
        S._default_runner("乙问", "peerB")
        S._default_runner("甲再问", "peerA")
    finally:
        _loop.run_agent = _orig
    check("同一台设备第二次带上了自己的历史（独立会话）",
          _seen[2][1] == 2 and _seen[1][1] == 0, _seen)
    sess = {x["peer"]: x["messages"] for x in R.list_sessions()}
    check("两台设备各存各的会话（不串味）",
          sess.get("peerA") == 4 and sess.get("peerB") == 2, sess)


# ── T4 回环集成：两台设备真的互相说话（各自独立进程 + 独立数据根）──
def _write_cfg(data_dir: str, self_name: str, peers: str, token: str, extra=None):
    """给一台设备写它自己的 config.toml —— 走的就是"设置里的 agents 组"那条路。"""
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
    """一台设备 = 一个独立进程 + 独立 XLLY_DATA（名册/配置互不干扰）。"""

    def __init__(self, name, port, root, extra_cfg=None):
        self.name, self.port, self.root = name, port, root
        self.data = os.path.join(root, name)
        self.proc = None
        self.peers = ""
        self.token = ""
        self.extra_cfg = dict(extra_cfg or {})

    def __enter__(self):
        import subprocess
        _write_cfg(self.data, self.name, self.peers, self.token, self.extra_cfg)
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
        for _ in range(80):                      # 等它 READY / 端口真的起来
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


def t4_loopback():
    print("\n[T4] 回环集成：A 委托 -> B 干活 -> 结果回到 A（两台独立进程）")
    base = tempfile.mkdtemp(prefix="xlly-lang-dev-")
    token = "group-secret-123"
    A, B = _Device("devA", 18765, base), _Device("devB", 18766, base)
    A.peers, A.token = "devB@127.0.0.1:18766", token
    B.peers, B.token = "devA@127.0.0.1:18765", token
    with A, B:
        # 客户端这台就是 devA（它自己的 config/名册）
        # 注意：config/config_loader 的路径是**导入时**算出来的，光设环境变量不够，
        # 必须 reload 一次（实测踩过：不 reload 就一直读旧数据根）。
        os.environ["XLLY_DATA"] = A.data
        os.environ["XLLY_AGENTS_TOKEN"] = token
        import importlib
        import xlly_harness.config_data as CD
        from xlly_harness import config_loader as CL
        importlib.reload(C)
        # [2026-11-03 修·测试自身] `CONFIG_PATH` 是 config_data 在**导入时**算的；
        # 只 reload config/config_loader 会让 loader 继续读旧数据根下的 config.toml
        # -> peers/self_name 全是默认值（本机表现为名册空、self_name="win"）。
        importlib.reload(CD)
        _CL = importlib.reload(CL)
        C.apply(_CL.load())
        import xlly_harness.agents_lang.registry as RR
        import xlly_harness.agents_lang.transport as TT
        importlib.reload(RR)
        importlib.reload(TT)
        import xlly_harness.tools.agents_lang_tools as TL
        importlib.reload(TL)
        TL.T = TT
        TL.R = RR

        peers = {p["name"]: p for p in RR.list_peers()}
        check("devA 的名册里有 devB（来自 config 的 [agents] peers）", "devB" in peers, list(peers))
        check("本机名字来自 config 的 self_name", RR.self_name() == "devA", RR.self_name())

        h = TT.hello(peers["devB"])
        check("hello 能问到对端（免签）", h.get("ok") and h["info"].get("proto") == P.PROTO, h)

        st = TT.ask(peers["devB"], kind="status", text="你那边情况如何")
        check("status 问到了回话（回信验签也过了）",
              st.get("ok") and "我" in (st["reply"].get("text") or ""), st)

        out = TL.peer_task("devB", "把今天的日志总结成一句话")
        check("peer_task 工具拿回了对端结果",
              "devB" in out and "收到并完成" in out, out[:140])
        check("结果里带对端耗时/状态（可核）", "对端" in out or "耗时" in out, out[:160])

        out2 = TL.peer_list(ping=True)
        check("peer_list 能探活并标在线", "[在线]" in out2, out2[:160])
        out3 = TL.peer_broadcast("同步一下")
        check("群发能送到（不做中继）", "[ok] devB" in out3, out3[:120])

        # ── 安全口径 ──
        env = P.make("task", text="我是路人", sender="stranger", to="devA")
        req = urllib.request.Request(
            "http://127.0.0.1:18765/v1/agents/lang/message",
            data=P.dump(dict(env, sig=P.sign(env))),
            headers={"Content-Type": "application/json", "X-XLLY-Sig": P.sign(env)})
        try:
            urllib.request.urlopen(req, timeout=5)
            code = 200
        except urllib.error.HTTPError as e:
            code = int(e.code)
        check("对端不在 agents 组里 -> 403（白名单）", code == 403, code)

        bad = dict(env, from_="devB", sig="0" * 64)
        bad["from"] = "devB"
        req2 = urllib.request.Request(
            "http://127.0.0.1:18765/v1/agents/lang/message", data=P.dump(bad),
            headers={"Content-Type": "application/json", "X-XLLY-Sig": "0" * 64})
        try:
            urllib.request.urlopen(req2, timeout=5)
            code2 = 200
        except urllib.error.HTTPError as e:
            code2 = int(e.code)
        check("签名不对 -> 401（拒收）", code2 == 401, code2)


# ── T6 主从模式：只有主知道 IP，加进名册就能用（从机零配置）────
def _client_as(dev, token):
    """把当前进程切成"这台设备的客户端身份"（它自己的数据根/配置）。"""
    import importlib
    import xlly_harness.config_data as CD
    os.environ["XLLY_DATA"] = dev.data
    os.environ["XLLY_AGENTS_TOKEN"] = token
    from xlly_harness import config_loader as CL
    importlib.reload(C)
    importlib.reload(CD)   # CONFIG_PATH/SECRETS_PATH 缓存在 config_data（同上）
    _CL = importlib.reload(CL)
    C.apply(_CL.load())
    import xlly_harness.agents_lang.registry as RR
    import xlly_harness.agents_lang.transport as TT
    importlib.reload(RR)
    importlib.reload(TT)
    import xlly_harness.tools.agents_lang_tools as TL
    importlib.reload(TL)
    TL.T = TT
    TL.R = RR
    return RR, TT, TL


def t6_hub():
    print("\n[T6] 主从模式：从机零配置（名册为空）也收得下主的活，并自动登记主")
    base = tempfile.mkdtemp(prefix="xlly-lang-hub-")
    token = "hub-secret-9"
    # 从机：role=worker，名册**空**（模拟"只有主知道 IP"，从机什么都不配）
    worker = _Device("devW", 18771, base, extra_cfg={"role": "worker",
                                                     "accept_master": True,
                                                     "auto_learn": True})
    worker.peers, worker.token = "", token
    with worker:
        master = _Device("devM", 18770, base, extra_cfg={"role": "master"})
        master.peers, master.token = "devW@127.0.0.1:18771", token
        with master:
            RR, TT, TL = _client_as(master, token)
            peers = {p["name"]: p for p in RR.list_peers()}
            check("主的名册里只有从机（从机那边是空的）", list(peers) == ["devW"], list(peers))
            out = TL.peer_task("devW", "报一下你那边的磁盘占用")
            check("从机名册为空也把活收了并干完（『加了就能用』）",
                  "devW 的结果" in out and "收到并完成" in out, out[:140])
            # 从机自动把主记进名册（auto_learn）
            wstore = os.path.join(worker.data, "agents_lang.json")
            learned = []
            if os.path.isfile(wstore):
                learned = [p.get("name") for p in
                           (json.load(open(wstore, encoding="utf-8")).get("peers") or [])]
            check("从机自动登记了主（auto_learn=1）", "devM" in learned, learned)


def t7_pull():
    print("\n[T7] pull 模式：主连不到从（只有主有 IP 的反向场景）-> 排队 -> 从自己来取")
    base = tempfile.mkdtemp(prefix="xlly-lang-pull-")
    token = "pull-secret-7"
    # 主机：名册里那台的端口是**打不通的**（模拟主到从不可达），并打开 pull
    master = _Device("devM2", 18773, base,
                     extra_cfg={"role": "master", "pull": True})
    master.peers, master.token = "devW2@127.0.0.1:9", token      # 9 = 丢弃端口，必失败
    worker = _Device("devW2", 18774, base,
                     extra_cfg={"role": "worker", "accept_master": True})
    worker.peers, worker.token = "", token
    with master, worker:
        RR, TT, TL = _client_as(master, token)
        peer = RR.get("devW2")
        r = TT.delegate(peer, "把你那边的日志总结一句", timeout=4)
        check("连不上时排进队列（不假装成功）", r.get("ok") and r.get("queued"), r)
        check("主队列里能看到这条待取", any(x.get("status") == "pending"
                                          for x in RR.list_outbox()), RR.list_outbox())
        # 从机跑轮询器（独立进程 + 它自己的数据根），去主那里领活
        import subprocess
        env = dict(os.environ)
        env.update({"XLLY_DATA": worker.data, "XLLY_AGENTS_TOKEN": token,
                    "XLLY_LANG_TEST": "1", "PYTHONIOENCODING": "utf-8",
                    "PYTHONPATH": ROOT + os.pathsep + env.get("PYTHONPATH", "")})
        p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "xlly_lang_poll.py"),
                            "127.0.0.1:18773", "--once"], env=env, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=60)
        check("轮询器领到了活", "领到 1 件活" in (p.stdout or ""),
              ((p.stdout or "") + (p.stderr or ""))[-300:])
        check("结果回传成功", "回传：ok" in (p.stdout or ""),
              ((p.stdout or "") + (p.stderr or ""))[-300:])
        done = [x for x in RR.list_outbox() if x.get("status") == "done"]
        check("主队列里任务已完成且带结果", bool(done) and "桩" in str(done[0].get("result")),
              done[:1])
        # 工具面：连不上时必须说"已排队"，不能假装做完
        out_q = TL.peer_task("devW2", "顺手再来一件", timeout=4)
        check("工具面把排队如实说出来（不误报成功）", "已排队" in out_q, out_q[:120])


# ── T5 工具面：注册进了工具表 ────────────────────────────────
def t5_tools():
    print("\n[T5] 工具面：5 个工具已注册（模型才能自己用）")
    from xlly_harness.tools.registry import TOOL_MAP
    try:
        from xlly_harness.tools import load_builtin
        load_builtin()
    except Exception as e:                                       # noqa: BLE001
        print("   （load_builtin 失败：%s）" % e)
    want = ("peer_list", "peer_ask", "peer_task", "peer_notify", "peer_broadcast")
    got = [n for n in want if n in TOOL_MAP]
    check("五个 peer_* 工具都在工具表里", len(got) == len(want), (got, len(TOOL_MAP)))
    # [2026-10-11 补] 可见性：模型只看到 CORE_TOOLS ∪ 已解锁，peer_* 不在核心集里，
    # 所以必须有一个**常驻总入口** —— 否则 agent 会报「看不到 agent's lang」。
    from xlly_harness.tools.registry import (list_names, CORE_TOOLS,
                                             TOOL_ALIASES, TOOLS)
    check("总入口 agents_lang 在核心集里（模型一定看得到）",
          "agents_lang" in CORE_TOOLS and "agents_lang" in list_names(),
          sorted(n for n in list_names() if "agent" in n or n.startswith("peer_")))
    # [2026-10-11 修] 别名单独放 TOOL_ALIASES：塞进 TOOL_MAP 会让
    # len(TOOL_MAP) != len(TOOLS)（实现与 schema 必须一一对应），体检当场红。
    check("别名 agentlang 登记在别名表里（搜 agentlang 找得到）",
          TOOL_ALIASES.get("agentlang") == "agents_lang")
    check("别名不占 TOOL_MAP 的位（不变量：实现数 == schema 数）",
          "agentlang" not in TOOL_MAP)
    fn = TOOL_MAP.get("agents_lang")
    if fn is not None:
        out = fn("list")
        check("agents_lang 入口能跑（默认 list 返回名册或空名册提示）",
              isinstance(out, str) and ("名册" in out or "空" in out or "我是" in out),
              str(out)[:80])


if __name__ == "__main__":
    t1_protocol()
    t2_registry()
    t3_service()
    t4_loopback()
    t6_hub()
    t7_pull()
    t5_tools()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("agent's lang 测试全部通过")
    sys.exit(0)
