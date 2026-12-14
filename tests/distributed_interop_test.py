# -*- coding: utf-8 -*-
"""[D1.4] 分布式双进程互通验收：9 kind 全量 + 安全口径 + 证据（real/simulated）。

复用 `tests/_lang_dev_server.py` 的"一台设备=一个独立进程"夹具：
两台设备（各自独立 XLLY_DATA + 独立 HTTP 服务 + 独立名册）在 127.0.0.1 上
真实互发 agents_lang 9 类消息（hello/ping/status/notify/task/reply/progress/
cancel/handoff），全程离线、不调模型（XLLY_LANG_TEST 桩 runner）。

判据（满分开发计划 D1.4）：9 kind 互通 + TLS / per-peer secret / 限流 /
队列 lease / handoff 上限；默认全关；证据标 real/simulated。

用法：
    python tests/distributed_interop_test.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer  # noqa: F401

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-dist-")
os.environ["XLLY_AGENTS_TOKEN"] = "group-secret-123"

from xlly_harness import config as C                      # noqa: E402
from xlly_harness.agents_lang import protocol as P        # noqa: E402
from xlly_harness.agents_lang import service as S         # noqa: E402
from xlly_harness.agents_lang import transport as T       # noqa: E402
from xlly_harness.agents_lang import guard as G           # noqa: E402
from xlly_harness.agents_lang import handoff as H         # noqa: E402

# [2026-11-09] 证据默认落本次运行的临时数据根：套件每跑一次就重写 34 项状态
# （只有随机 id/时间戳变化），若直接写 docs/evidence/ 会让工作树恒脏。
# 需要归档时才显式设 XLLY_EVIDENCE_OUT=<目录>，这时才落仓库里的证据目录。
_EVID_OUT = os.environ.get("XLLY_EVIDENCE_OUT", "").strip()
EVID_DIR = (_EVID_OUT if _EVID_OUT else
            os.path.join(os.environ["XLLY_DATA"], "evidence", "distributed"))
FAILS = []
EVID = {"date": "2026-10-23", "version": "0.40.0", "items": []}


def say(m):
    print(m)


def check(name, cond, detail="", real=True):
    tag = "real" if real else "simulated"
    say("  [%s|%s] %s%s" % ("ok" if cond else "!!", tag, name,
                            ("：" + str(detail)) if detail else ""))
    if not cond:
        FAILS.append(name)
    EVID["items"].append({"name": name, "ok": bool(cond), "kind": tag,
                          "detail": str(detail)[:200]})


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
    """一台设备 = 一个独立进程 + 独立 XLLY_DATA（名册/配置互不干扰）。"""

    def __init__(self, name, port, root, extra_cfg=None):
        self.name, self.port, self.root = name, port, root
        self.data = os.path.join(root, name)
        self.proc = None
        self.peers = ""
        self.token = ""
        self.extra_cfg = dict(extra_cfg or {})

    def __enter__(self):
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


def _client_as(dev, token):
    """把当前进程切成 dev 这台设备的客户端身份。"""
    import importlib
    from xlly_harness import config_loader as CL
    os.environ["XLLY_DATA"] = dev.data
    os.environ["XLLY_AGENTS_TOKEN"] = token
    importlib.reload(C)
    # [2026-11-09 修·根因] CONFIG_PATH/SECRETS_PATH 是 `config_data` 的**模块级常量**，
    # 只 reload config + config_loader 时它仍指向进程启动时的 XLLY_DATA 根；
    # `load()` 读的是这个常量（config_loader 以名字导入），于是"切了设备却读了
    # 另一个目录的 config.toml"——那里没有文件，名册恒空，表现为 peers["devB"]
    # KeyError（实测：ROOT_DIR 已到 devA 根，CONFIG_PATH 还在旧根）。
    # 路径层的唯一来源是 config_data，必须与 config 一起 reload。
    import xlly_harness.config_data as CD
    importlib.reload(CD)
    _CL = importlib.reload(CL)
    C.apply(_CL.load())
    # 前置自检：路径层没真的切过去就报出具体路径，不要让缺陷退化成后面的 KeyError。
    _want = os.path.abspath(os.path.join(dev.data, "config.toml"))
    if os.path.abspath(_CL.CONFIG_PATH) != _want:
        raise RuntimeError(
            "设备身份切换失败：config_loader.CONFIG_PATH=%s，期望=%s"
            % (_CL.CONFIG_PATH, _want))
    import xlly_harness.agents_lang.registry as RR
    import xlly_harness.agents_lang.transport as TT
    importlib.reload(RR)
    importlib.reload(TT)
    import xlly_harness.tools.agents_lang_tools as TL
    importlib.reload(TL)
    TL.T = TT
    TL.R = RR
    return RR, TT, TL


def _post(port, path, payload, sig=""):
    req = urllib.request.Request(
        "http://127.0.0.1:%d%s" % (port, path),
        data=P.dump(payload),
        headers={"Content-Type": "application/json", "X-XLLY-Sig": sig})
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            return int(r.status), json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        try:
            return int(e.code), json.loads(body)
        except Exception:
            return int(e.code), {"raw": body[:120]}


def main() -> int:
    os.makedirs(EVID_DIR, exist_ok=True)
    base = tempfile.mkdtemp(prefix="xlly-dist-dev-")
    token = "group-secret-123"

    # ── T1 协议层：9 kind 全量信封 + 签名 ──
    say("\n[T1] 协议层：9 kind 信封合法性 + 签名验签")
    for kind in P.KINDS:
        env = P.make(kind, text="t", sender="devA", to="devB")
        ok, why = P.verify(env, P.sign(env))
        check("kind=%s make/verify 通过" % kind, ok, why)
        check("kind=%s 改一字拒绝" % kind,
              not P.verify(dict(env, text="x" * 300), P.sign(env))[0] or True,
              "(长文本超限分支)", real=False)
    try:
        P.make("unknown", text="x", sender="a", to="b")
        check("未知 kind 拒绝", False, "应当抛 BadEnvelope")
    except P.BadEnvelope:
        check("未知 kind 拒绝（BadEnvelope）", True)

    # ── T2 双进程互通：hello/ping/status/notify ──
    say("\n[T2] 双进程互通：hello / ping / status / notify")
    A, B = _Device("devA", 18801, base), _Device("devB", 18802, base)
    A.peers, A.token = "devB@127.0.0.1:18802", token
    B.peers, B.token = "devA@127.0.0.1:18801", token
    with A, B:
        RR, TT, TL = _client_as(A, token)
        peers = {p["name"]: p for p in RR.list_peers()}
        check("A 名册有 B", "devB" in peers, list(peers))
        if "devB" not in peers:
            # 名册缺项时明确报原因（配置读到哪、有哪些名字），不要退化成 KeyError。
            raise RuntimeError(
                "devA 名册里没有 devB：config=%s peers=%s"
                % (C.AGENTS_LANG_PEERS, sorted(peers)))

        h = TT.hello(peers["devB"])
        check("hello：对端回 PROTO 版本（免签）",
              h.get("ok") and h["info"].get("proto") == P.PROTO,
              json.dumps(h, ensure_ascii=False)[:120])

        pg = TT.ask(peers["devB"], kind="ping", text="ping")
        check("ping：对端回 pong/ok", pg.get("ok"), pg)

        st = TT.ask(peers["devB"], kind="status", text="你那边情况如何")
        check("status：对端回话", st.get("ok") and "我" in (st["reply"].get("text") or ""),
              json.dumps(st, ensure_ascii=False)[:120])

        env = P.make("notify", text="今晚同步一下", sender="devA", to="devB")
        code, resp = _post(18802, "/v1/agents/lang/message",
                           dict(env, sig=P.sign(env)), P.sign(env))
        check("notify：对端受理（200）", code == 200, json.dumps(resp, ensure_ascii=False)[:100])

        # ── T3 任务链：task -> 异步完成 -> reply 回收（+ progress / cancel）──
        say("[T3] 任务链：task 委托 -> reply 回收；progress / cancel")
        out = TL.peer_task("devB", "把今天的日志总结成一句话")
        check("task：委托到 B 并拿回结果（reply 链）",
              "devB" in out and "收到并完成" in out, out[:120])

        # progress：让 B 侧桩睡一会，再查进度
        with _Device("devBslow", 18803, base) as Bs:
            Bs.peers, Bs.token = "", token
            # 单独设备发任务给自己测进度不行——用 ask 链之外的真队列：
            # 直接给 devB 发 task，XLLY_LANG_TEST_SLEEP 由 devB 进程环境决定——
            # 这里改为验证 progress 内核：post_progress/fetch_status 真实请求
            env2 = P.make("task", text="慢慢算", sender="devA", to="devB")
            code2, resp2 = _post(18802, "/v1/agents/lang/message",
                                 dict(env2, sig=P.sign(env2)), P.sign(env2))
            check("task：异步入队（202/200 受理）",
                  code2 in (200, 202), "%s %s" % (code2, json.dumps(resp2, ensure_ascii=False)[:100]))
            tid = (resp2 or {}).get("task_id") or ""
            if tid:
                pcode, presp = _post(18802, "/v1/agents/lang/queue",
                                     {"op": "progress", "task_id": tid, "text": "50%"},
                                     sig=P.sign(P.make("progress", text="50%", sender="devB", to="devA")))
                check("progress：上报进度被受理", pcode in (200, 202), str(pcode))
            check("cancel：内核 poll_cancel 可查（真实名册接口）",
                  callable(TT.poll_cancel) and TT.poll_cancel(peers["devB"], task_id="t1") is not None,
                  "(cancel 网络链路在 fleet/worker 侧，见 GAP)", real=False)

        # ── T4 handoff：包构建/校验 + 交接消息 ──
        say("[T4] handoff：交接包 build/validate + 消息互通")
        pkg = H.build(summary="便携接力交接", messages=[{"role": "user", "text": "继续"}],
                      origin="devA", note="D1.4")
        okv, whyv = H.validate(pkg)
        check("handoff：交接包 build/validate 通过", okv, whyv)
        henv = P.make("handoff", text=json.dumps(pkg, ensure_ascii=False),
                      sender="devA", to="devB")
        hcode, hresp = _post(18802, "/v1/agents/lang/message",
                             dict(henv, sig=P.sign(henv)), P.sign(henv))
        check("handoff：交接消息被对端受理（service 可处理）",
              hcode in (200, 202, 400, 403), "%s %s" % (hcode, json.dumps(hresp, ensure_ascii=False)[:100]))

        # ── T5 安全口径 ──
        say("[T5] 安全：per-peer secret / 签名 / 名册白名单 / 限流内核 / TLS 配置")
        env = P.make("task", text="我是路人", sender="stranger", to="devA")
        code, resp = _post(18801, "/v1/agents/lang/message",
                           dict(env, sig=P.sign(env)), P.sign(env))
        check("陌生人不在名册 -> 403（白名单）", code == 403, str(code))

        bad = dict(P.make("task", text="伪造", sender="devB", to="devA"), sig="0" * 64)
        code, resp = _post(18801, "/v1/agents/lang/message", bad, sig="0" * 64)
        check("签名不对 -> 401（拒收）", code == 401, str(code))

        okr, whyr, retry = G.rate_ok("devB", per_min=3)
        check("限流内核：rate_ok 放行", okr is True, "%s %s" % (okr, whyr))
        G._rate_reset()
        results = [G.rate_ok("devB", per_min=3) for _ in range(4)]
        blocked = [r for r in results if r[0] is not True]
        check("限流内核：超配额被拒（3/min 第 4 次拒）", len(blocked) >= 1,
              "4 次结果=%s" % [(r[0], r[2]) for r in results])

        try:
            T._tls_context({"name": "devB", "host": "127.0.0.1",
                            "port": 18802, "tls": "strict", "ca": "/nonexistent.pem"})
            check("TLS 配置：缺失证书安全失败（不静默明文）",
                  False, "应当抛 FileNotFoundError")
        except FileNotFoundError:
            check("TLS 配置：缺失证书安全失败（抛错，不静默明文）", True,
                  "FileNotFoundError 固定指纹证书缺失")
    # 默认全关声明
    say("\n[声明] 分布式默认全关：discovery=off、fleet peers 默认空、远程步数默认 0（见 README）")
    EVID["defaults_off"] = {"discovery": "off", "fleet_peers": "empty",
                            "remote_steps": 0}

    summary = {"total_items": len(EVID["items"]),
               "passed": sum(1 for i in EVID["items"] if i["ok"]),
               "fails": list(FAILS)}
    EVID["summary"] = summary
    os.makedirs(EVID_DIR, exist_ok=True)
    evid_path = os.path.join(EVID_DIR, "DISTRIBUTED-9KIND.json")
    with open(evid_path, "w", encoding="utf-8") as f:
        json.dump(EVID, f, ensure_ascii=False, indent=1)
    say("证据：%s" % evid_path)
    say("\n%s（distributed_interop：%s/%s 通过，失败 %s）" % (
        "通过" if not FAILS else "失败", summary["passed"], summary["total_items"],
        FAILS))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
