# -*- coding: utf-8 -*-
"""agent's lang v2 · M6「发现与延迟」套件（F-01..06）。

覆盖（对应设计稿 docs/design/agents-lang/agents_lang_v2_design.md §5.6 与 §8.1）：
  F-01 信标解析：proto/name/port 严格校验，坏数据一律 None（不抛、不入册）
  F-02 信标回路：Listener 收到信标 -> discovered 条目入册；自己的信标不入册；
       TTL 过期只清 discovered 条目，手填/config 条目一个不碰
  F-03 入册规则：已有条目（手填/config/auto）**绝不覆盖**；discovered 条目
       只刷新地址与 last_seen；同名不重复入册
  F-04 来源 IP 更新（真 HTTP）：空地址 -> 填上来源 IP；auto/discovered -> 跟随；
       手填地址 -> 永不覆盖；带 scheme=https（经代理）-> 跳过
  F-05 长轮询有活即回（真 HTTP）：wait>0 时新活入队 -> 立刻取回（不等满 wait）
  F-06 长轮询超时回空 + 上限钳制：wait=2 -> 约 2s 回空；设备 max_wait=5 时
       wait=8 被钳到 5（回得远早于 8s）

全程离线（本地假设备进程 + 本机 UDP 回环）、不调模型、不连外网。
运行：python tests/agents_lang_discovery_test.py
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-lang-discovery-")
os.environ["XLLY_AGENTS_TOKEN"] = "discovery-secret-m6"

from xlly_harness import config as C                        # noqa: E402
from xlly_harness.agents_lang import discovery as D         # noqa: E402
from xlly_harness.agents_lang import registry as R          # noqa: E402
from xlly_harness.agents_lang import transport as T         # noqa: E402

C.AGENTS_LANG_SELF_NAME = "m6fetch"                        # 本进程在群里的名字（钉死）
FETCHER = "m6fetch"
BEACON_UDP = 18991

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


# ── 设备夹件（与 tests/agents_lang_handoff_test.py 同款）────────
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

    def __init__(self, name, port, root, extra_cfg=None, accept_from="", pre_peers=None):
        self.name, self.port, self.root = name, port, root
        self.data = os.path.join(root, name)
        self.proc = None
        self.token = os.environ.get("XLLY_AGENTS_TOKEN", "")
        self.extra_cfg = dict(extra_cfg or {})
        self.accept_from = accept_from
        self.pre_peers = list(pre_peers or [])

    def __enter__(self):
        peers = ("%s@127.0.0.1:9" % self.accept_from) if self.accept_from else ""
        _write_cfg(self.data, self.name, peers, self.token, self.extra_cfg)
        if self.pre_peers:
            with open(os.path.join(self.data, "agents_lang.json"), "w",
                      encoding="utf-8") as f:
                json.dump({"peers": self.pre_peers, "updated": "test"},
                          f, ensure_ascii=False)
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


def _read_dev_peers(dev):
    with open(os.path.join(dev.data, "agents_lang.json"), "r", encoding="utf-8") as f:
        rows = json.load(f).get("peers") or []
    return {str(p.get("name")): p for p in rows}


# ── F-01 信标解析（纯函数）────────────────────────────────────
def f01_parse_unit():
    print("\n[F-01] 信标解析：严格校验，坏数据一律 None（不抛）")
    b = D.beacon("devf", 18811, "worker")
    check("beacon() 带 proto 与 v=2（协议版本钉死）",
          b.get("proto") == D.BEACON_PROTO and b.get("v") == 2, b)
    info = D.parse(json.dumps(b, ensure_ascii=False), "10.0.0.9")
    check("好信标 -> 归一化 dict（名字/端口/角色/来源 IP）",
          info == {"name": "devf", "port": 18811, "role": "worker", "v": 2,
                   "ip": "10.0.0.9"}, info)
    check("bytes 输入也认", (D.parse(json.dumps(b).encode("utf-8"), "1.2.3.4") or {})
          .get("name") == "devf")
    check("坏 JSON -> None", D.parse("not json") is None)
    check("JSON 但不是对象 -> None", D.parse("[1,2]") is None)
    check("proto 不对 -> None",
          D.parse(json.dumps({"proto": "xlly/other/1", "name": "a", "port": 1})) is None)
    check("没有 proto -> None", D.parse(json.dumps({"name": "a", "port": 1})) is None)
    check("没有名字 -> None",
          D.parse(json.dumps({"proto": D.BEACON_PROTO, "port": 1})) is None)
    check("名字空白 -> None",
          D.parse(json.dumps({"proto": D.BEACON_PROTO, "name": "   ", "port": 1})) is None)
    check("端口 0 -> None",
          D.parse(json.dumps({"proto": D.BEACON_PROTO, "name": "a", "port": 0})) is None)
    check("端口 65536 -> None",
          D.parse(json.dumps({"proto": D.BEACON_PROTO, "name": "a", "port": 65536})) is None)
    check("端口不是数字 -> None",
          D.parse(json.dumps({"proto": D.BEACON_PROTO, "name": "a", "port": "abc"})) is None)
    check("端口 65535 正好过",
          (D.parse(json.dumps({"proto": D.BEACON_PROTO, "name": "a", "port": 65535}))
           or {}).get("port") == 65535)


# ── F-02 信标回路（本机 UDP 回环）──────────────────────────────
def f02_loopback():
    print("\n[F-02] 信标回路：收信标入册 / 自己不入册 / TTL 只清 discovered")
    R.upsert("keepme", "10.0.0.5", 8765, tags=[], note="手填（不许被清）", enabled=True)
    ent = D.Listener(port=BEACON_UDP, interval=0, ttl=60)
    ent.start()
    for _ in range(50):
        if ent._sock is not None or ent._sock_error:
            break
        time.sleep(0.05)
    check("监听绑上 UDP %d" % BEACON_UDP, ent._sock is not None and not ent._sock_error,
          ent._sock_error)
    if ent._sock is None:
        ent.stop()
        return
    try:
        n = D.send_once(addr=("127.0.0.1", BEACON_UDP),
                        payload=D.beacon("devf", 18811, "worker"))
        check("发信标一枪（1 份落地）", n == 1, n)
        got = {}
        for _ in range(40):
            got = R.get("devf") or {}
            if got:
                break
            time.sleep(0.05)
        check("收到并入册 discovered 条目", bool(got.get("discovered")), got)
        check("条目带地址与端口（来源 IP 127.0.0.1 / 信标自带端口 18811）",
              got.get("host") == "127.0.0.1" and got.get("port") == 18811, got)
        check("tags 带 discovered、enabled、有 last_seen",
              ("discovered" in (got.get("tags") or [])) and got.get("enabled") is True
              and float(got.get("last_seen") or 0) > 0, got)
        check("seen 记录留痕（显示/诊断用）",
              any(s.get("name") == "devf" for s in ent.seen), ent.seen)

        D.send_once(addr=("127.0.0.1", BEACON_UDP),
                    payload=D.beacon(R.self_name(), 18811, "master"))
        time.sleep(0.4)
        self_rec = R.get(R.self_name()) or {}
        check("自己的信标不入册（防回环把自己列进名册）",
              not self_rec.get("discovered"), self_rec)

        R.upsert("devf2", "10.0.0.44", 8765, tags=[], note="手填", enabled=True)
        D.send_once(addr=("127.0.0.1", BEACON_UDP),
                    payload=D.beacon("devf2", 19999, "worker"))
        time.sleep(0.4)
        kept = R.get("devf2") or {}
        check("同名手填条目被信标撞上也不覆盖（host/port 原样）",
              kept.get("host") == "10.0.0.44" and kept.get("port") == 8765, kept)
    finally:
        ent.stop()
    gone = R.prune_discovered(ttl=1, now=time.time() + 5)
    check("TTL 过期清掉 discovered 条目", "devf" in gone, gone)
    names = {p["name"] for p in R.list_peers()}
    check("手填条目一个不碰（keepme/devf2 还在）", {"keepme", "devf2"} <= names, names)
    check("被清掉的条目真的没了", "devf" not in names, names)


# ── F-03 入册规则（纯逻辑）───────────────────────────────────
def f03_learn_rules():
    print("\n[F-03] 入册规则：已有绝不覆盖；discovered 只刷新；同名不重复")
    R.upsert("manualf", "203.0.113.5", 8765, tags=["pc"], note="手填", enabled=True)
    C.AGENTS_LANG_PEERS = "seedf@10.1.1.1:8765"
    try:
        out = D.learn_from_beacon({"name": "manualf", "port": 9999, "ip": "10.9.9.9"},
                                  "10.9.9.9")
        check("手填条目：信标不改它", out.get("host") == "203.0.113.5"
              and out.get("port") == 8765, out)
        out2 = D.learn_from_beacon({"name": "seedf", "port": 9999, "ip": "10.9.9.9"},
                                   "10.9.9.9")
        check("config 种子条目：信标不改它（host 原样、端口没跟信标变 9999）",
              out2.get("port") == 8765 and "10.1.1.1" in str(out2.get("host")), out2)
        raw = R._load_raw()
        names = [str(p.get("name")) for p in (raw.get("peers") or [])]
        m = [p for p in (raw.get("peers") or []) if p.get("name") == "manualf"]
        check("被挡住的名字没有偷偷写进 JSON 名册（seedf 不在；manualf 原样）",
              ("seedf" not in names) and m and m[0].get("host") == "203.0.113.5",
              raw.get("peers"))
    finally:
        C.AGENTS_LANG_PEERS = ""
    a = R.learn_discovered("devf3", "10.0.0.7", 8765)
    b = R.learn_discovered("devf3", "10.0.0.8", 8765)
    rows = [p for p in R.list_peers() if p["name"] == "devf3"]
    check("discovered 同名只一条（不重复入册）", len(rows) == 1, len(rows))
    check("discovered 只刷新地址与 last_seen",
          b.get("host") == "10.0.0.8" and a.get("host") == "10.0.0.7", (a, b))


# ── F-04 来源 IP 更新（真 HTTP）───────────────────────────────
def f04_source_ip(dev):
    print("\n[F-04] 来源 IP 更新：空->填 / auto->跟 / 手填->永不 / https->跳过")
    R.save_raw({"peers": [{"name": "prox1", "host": "10.0.0.5", "scheme": "https",
                           "tags": [], "enabled": True, "note": "经代理"}],
                "updated": "test"})
    check("scheme=https 条目：来源更新跳过（来源 IP 是代理的）",
          R.update_from_source("prox1", "127.0.0.1") is False
          and (R.get("prox1") or {}).get("host") == "10.0.0.5")
    for name in ("tester", "tester2", "tester3"):
        C.AGENTS_LANG_SELF_NAME = name
        r = T.ask(_peer(dev), kind="ping", text="来自 %s 的一条" % name, timeout=10)
        check("%s 的消息送达（签名过、白名单放行）" % name, r.get("ok") is True,
              r.get("error"))
    C.AGENTS_LANG_SELF_NAME = FETCHER
    by = _read_dev_peers(dev)
    check("空地址条目被来源 IP 填上", (by.get("tester") or {}).get("host") == "127.0.0.1",
          by.get("tester"))
    check("手填地址永不覆盖（还是 203.0.113.9）",
          (by.get("tester2") or {}).get("host") == "203.0.113.9", by.get("tester2"))
    check("discovered 条目跟到来源 IP",
          (by.get("tester3") or {}).get("host") == "127.0.0.1", by.get("tester3"))


# ── F-05 长轮询有活即回（真 HTTP）─────────────────────────────
def f05_long_poll_wake(dev):
    print("\n[F-05] 长轮询：新活入队 -> 有活即回（不等满 wait）")
    out = os.path.join(dev.data, "agents_lang_outbox.jsonl")

    def _enq():
        time.sleep(0.8)
        rec = {"id": "m6f5", "to": FETCHER, "kind": "task", "text": "抢到就回",
               "ts": "test", "status": "pending", "result": "", "attempts": 0,
               "max_attempts": 3, "lease_until": 0, "cancel_requested": False,
               "progress": []}
        with open(out, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    th = threading.Thread(target=_enq, daemon=True)
    th.start()
    t0 = time.time()
    r = T.fetch_tasks(_peer(dev), limit=5, wait=3, timeout=10)
    dt = time.time() - t0
    tasks = r.get("tasks") or []
    check("取活成功", r.get("ok") is True, r.get("error"))
    check("活着的时候立刻回（0.8s 入队 -> 远早于 wait=3 上限回）",
          0.4 < dt < 2.5, "%.2fs" % dt)
    check("取回的正是那条活（内容一致）",
          len(tasks) == 1 and tasks[0].get("text") == "抢到就回", tasks)


# ── F-06 超时回空 + 上限钳制（真 HTTP）────────────────────────
def f06_timeout_clamp(dev):
    print("\n[F-06] 超时回空 + 设备 max_wait=5 钳制 wait=8")
    t0 = time.time()
    r = T.fetch_tasks(_peer(dev), limit=5, wait=2, timeout=10)
    dt = time.time() - t0
    tasks = r.get("tasks") or []
    check("wait=2 没活 -> 超时回空、不报错", r.get("ok") is True and tasks == [], tasks)
    check("确实等满了（约 2s 才回）", 1.8 <= dt < 3.5, "%.2fs" % dt)
    t0 = time.time()
    r2 = T.fetch_tasks(_peer(dev), limit=5, wait=8, timeout=12)
    dt2 = time.time() - t0
    check("wait=8 被设备 max_wait=5 钳住（回得远早于 8s）",
          r2.get("ok") is True and 4.5 <= dt2 < 7.5, "%.2fs" % dt2)
    check("发现默认关（off）、max_wait 默认 25",
          C.AGENTS_LANG_DISCOVERY == "off" and C.AGENTS_LANG_MAX_WAIT == 25,
          (C.AGENTS_LANG_DISCOVERY, C.AGENTS_LANG_MAX_WAIT))


def main():
    root = tempfile.mkdtemp(prefix="xlly-lang-discovery-dev-")
    f01_parse_unit()
    f02_loopback()
    f03_learn_rules()

    print("\n[F] 拉起假设备（devu=18812 / devw=18813）…")
    with _Device("devu", 18812, root, accept_from=FETCHER, pre_peers=[
            {"name": "tester", "host": "", "port": 8765, "tags": ["auto"],
             "enabled": True, "note": "空地址待填"},
            {"name": "tester2", "host": "203.0.113.9", "port": 8765, "tags": [],
             "enabled": True, "note": "手填"},
            {"name": "tester3", "host": "203.0.113.7", "port": 8765,
             "tags": ["discovered"], "enabled": True, "note": "曾自动发现",
             "discovered": True, "last_seen": 0.0},
            ]) as devu:
        f04_source_ip(devu)
    with _Device("devw", 18813, root, extra_cfg={"max_wait": 5},
                 accept_from=FETCHER) as devw:
        f05_long_poll_wake(devw)
        f06_timeout_clamp(devw)

    print("")
    if FAILS:
        print("!! agents_lang_discovery（F-01..06）有 %d 处失败：" % len(FAILS))
        for f in FAILS:
            print("   - " + f)
        return 1
    print("agents_lang_discovery（F-01..06）全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
