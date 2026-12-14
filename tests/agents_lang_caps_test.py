# -*- coding: utf-8 -*-
"""agent's lang v2 · M2「能力清单与路由」套件（B-01..05）。

覆盖（对应设计稿 docs/design/agents-lang/agents_lang_v2_design.md §5.2 与 §8.1）：
  B-01 组装红线：build() 不触发 tools.ensure_loaded()（tools.loaded=false 如实）
  B-02 缓存：本机 60s 内存缓存 + 名册缓存文件 TTL（300s）+ 坏记录不炸
  B-03 rank_peers：标签/新鲜/空闲/版本/缺失/排除/稳定排序（表驱动）
  B-04 真 HTTP：status 回信带 extra.caps；旧端无 caps -> stale_peer；probe 落缓存；route 用缓存
  B-05 版本漂移：一致/异版本/同版本异 git/未知

全程离线、不调模型、不连外网。
运行：python tests/agents_lang_caps_test.py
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

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-lang-caps-")
os.environ["XLLY_AGENTS_TOKEN"] = "caps-secret-m2"

import xlly_harness as _pkg                                # noqa: E402
from xlly_harness.agents_lang import caps as CAPS          # noqa: E402
from xlly_harness.agents_lang import registry as R         # noqa: E402
from xlly_harness.agents_lang import router as RT          # noqa: E402
from xlly_harness.agents_lang import transport as T        # noqa: E402
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


# ── B-01 组装红线：不触发 ensure_loaded（性能红线）──────────────
def b01_build_redline():
    print("\n[B-01] 组装红线：build() 不触发 ensure_loaded（tools.loaded 如实）")
    import xlly_harness.tools as _tools
    from xlly_harness.platforms import current_platform_name
    calls = []
    orig = _tools.ensure_loaded
    _tools.ensure_loaded = lambda *a, **k: calls.append(1)
    try:
        CAPS._MEM["ts"] = 0.0
        CAPS._MEM["caps"] = None
        c = CAPS.build()
    finally:
        _tools.ensure_loaded = orig
    check("build() 全程没调 ensure_loaded（启动链红线）", not calls, calls)
    check("v=2 且 version=本包版本", c.get("v") == 2
          and c.get("version") == _pkg.__version__, c.get("version"))
    check("python 版本如实带出", c.get("python") == sys.version.split()[0], c.get("python"))
    pn = current_platform_name()
    check("平台标签在 tags 里（本机 %s）" % pn,
          pn in ((c.get("tools") or {}).get("tags") or []), (c.get("tools") or {}).get("tags"))
    check("tools.loaded 如实=False（没加载就是没加载，不撒谎）",
          (c.get("tools") or {}).get("loaded") is False, c.get("tools"))
    check("技能数拿得到（>=0 的整数）", isinstance((c.get("skills") or {}).get("count"), int),
          c.get("skills"))
    check("caps 自带 ts（新鲜度判定要用）", isinstance(c.get("ts"), (int, float)) and c.get("ts"), c.get("ts"))
    loaded = []
    _tools.ensure_loaded = lambda *a, **k: loaded.append(1)
    try:
        CAPS.build(load_tools=True)
    finally:
        _tools.ensure_loaded = orig
    check("build(load_tools=True) 会显式加载（peer_caps 专用路径）", bool(loaded))


# ── B-02 缓存：60s 内存 + 名册缓存文件 TTL ──────────────────────
def b02_cache():
    print("\n[B-02] 缓存：本机 60s 内存缓存 + 名册缓存文件 TTL")
    CAPS._MEM["ts"] = 0.0
    CAPS._MEM["caps"] = None
    a = CAPS.build()
    n = {"n": 0}
    orig = CAPS._assemble

    def counted():
        n["n"] += 1
        return a

    CAPS._assemble = counted
    try:
        CAPS.build()
        CAPS.build()
    finally:
        CAPS._assemble = orig
    check("60 秒内重复 build 走内存缓存（0 次重组装）", n["n"] == 0, n["n"])
    CAPS._MEM["ts"] = time.time() - 61
    CAPS._assemble = counted
    try:
        CAPS.build()
    finally:
        CAPS._assemble = orig
    check("过期（>60s）后重组装", n["n"] == 1, n["n"])

    c = {"v": 2, "version": "0.29.0", "ts": time.time()}
    check("store 写进缓存文件", CAPS.store("dev-x", c) is True)
    check("cached 立即能读", CAPS.cached("dev-x").get("v") == 2)
    ag = CAPS.age("dev-x")
    check("age 拿得到且接近 0", ag is not None and ag < 2, ag)
    check("没缓存过的那台 age=None（不编数字）", CAPS.age("never-seen") is None)
    path = CAPS.store_path()
    with open(path, "r", encoding="utf-8") as f:
        d = json.load(f)
    d["peers"]["dev-x"]["fetched"] = time.time() - 301
    with open(path, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)
    check("超过 300s 的缓存如实回空（旧能力不当新数据）", CAPS.cached("dev-x") == {})
    check("cached(ttl=400) 放宽后又能读到（ttl 可注入）",
          CAPS.cached("dev-x", ttl=400).get("v") == 2)
    d["peers"]["dev-x"] = {"caps": "坏数据", "fetched": time.time()}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)
    check("坏记录（caps 不是 dict）回空不炸", CAPS.cached("dev-x") == {})
    check("store 空 caps 拒绝（不写垃圾）", CAPS.store("dev-x", {}) is False)


# ── B-03 rank_peers 表驱动 ─────────────────────────────────────
def b03_router():
    print("\n[B-03] rank_peers：标签/新鲜/空闲/版本/缺失/排除/稳定排序")
    lv = _pkg.__version__
    now = 1000.0

    def mk_caps(ts=None, busy="", tags=("camera",), ver=None):
        return {"v": 2, "ts": now - 10 if ts is None else ts, "busy": busy,
                "version": lv if ver is None else ver,
                "tools": {"tags": list(tags)}}

    peers = [{"name": "p1"}, {"name": "p2"}, {"name": "p3"},
             {"name": "p4"}, {"name": "p5"}, {"name": "p6"}]
    caps_by = {
        "p1": mk_caps(tags=("camera",)),                     # 3+2+2+1 = 8
        "p2": mk_caps(tags=()),                              # 2+2+1   = 5
        "p3": mk_caps(tags=("camera",), busy="正跑一件活"),   # 3+2+1   = 6
        "p4": mk_caps(tags=("camera",), ts=now - 301),       # 3+0+2+1 = 6（不新鲜）
        "p5": mk_caps(tags=("camera",), ver="0.28.0"),       # 3+2+2+0 = 7（版本漂移）
    }                                                        # p6 没 caps -> -1
    r = RT.rank_peers(peers, caps_by, need_tags=["camera"], now=now)
    order = [x["name"] for x in r]
    check("排序：全中 > 漂移 > 忙/旧 > 无标签 > 缺 caps",
          order == ["p1", "p5", "p3", "p4", "p2", "p6"], order)
    top = r[0]
    check("全中评分=8（3+2+2+1）", top["score"] == 8, top["score"])
    check("reasons 人话可解释（命中标签+空闲都在）",
          any("camera" in x for x in top["reasons"])
          and any("空闲" in x for x in top["reasons"])
          and any("新鲜" in x for x in top["reasons"]), top["reasons"])
    by = {x["name"]: x for x in r}
    check("没命中标签不加分也不说谎（=5）", by["p2"]["score"] == 5, by["p2"])
    check("301 秒前的 caps 不加新鲜分", "新鲜" not in "；".join(by["p4"]["reasons"]),
          by["p4"]["reasons"])
    check("忙的设备没有空闲分", "空闲" not in "；".join(by["p3"]["reasons"]), by["p3"]["reasons"])
    check("版本漂移进 reasons", any("漂移" in x for x in by["p5"]["reasons"]), by["p5"]["reasons"])
    check("缺 caps 如实 -1（不编数据）", by["p6"]["score"] == -1, by["p6"])

    r2 = RT.rank_peers([{"name": "p1"}, {"name": "p3"}],
                       {"p1": mk_caps(tags=("camera",)),
                        "p3": mk_caps(tags=("camera",), busy="忙")},
                       need_tags=["camera"], prefer_idle=False, now=now)
    sc = {x["name"]: x["score"] for x in r2}
    check("prefer_idle=False：忙/闲同分（旋转开关有效）",
          sc["p1"] == sc["p3"] == 6, sc)

    excl = RT.rank_peers([{"name": "of", "online": False},
                          {"name": "ca", "cancelled": True},
                          {"name": "di", "enabled": False}], {}, need_tags=[], now=now)
    check("离线/已取消/停用 全部排除（score=None，如实给理由）",
          all(x["score"] is None and x.get("reasons") for x in excl)
          and [x["excluded"] for x in excl] == ["离线", "已取消", "已停用"],
          [(x["name"], x["excluded"]) for x in excl])

    r3 = RT.rank_peers([{"name": "b"}, {"name": "a"}],
                       {"b": mk_caps(tags=()), "a": mk_caps(tags=())},
                       need_tags=[], now=now)
    check("同分按名册出现顺序（稳定排序）", [x["name"] for x in r3] == ["b", "a"],
          [x["name"] for x in r3])
    r4 = RT.rank_peers([{"name": "z"}], {}, need_tags=[], now=None)
    check("now=None 用真实时间不炸", r4 and r4[0]["score"] == -1, r4)
    check("空名册 -> 空结果（不擅造）", RT.rank_peers([], {}, need_tags=[]) == [])


# ── 设备夹件（与 tests/agents_lang_test.py / reliable 同款）────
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


# ── B-04 真 HTTP：status 回信带 caps ───────────────────────────
def b04_real_http(root):
    print("\n[B-04] 真 HTTP：status 回信带 caps / 旧端 stale_peer / probe 落缓存")
    dev = _Device("devcaps", 18791, root, extra_cfg={"caps_tags": "camera,大屏"},
                  accept_from=R.self_name())
    with dev:
        peer = {"name": "devcaps", "host": "127.0.0.1", "port": 18791}
        r = T.fetch_caps(peer, timeout=10)
        check("fetch_caps 拿到 caps（status 回信 extra.caps）",
              r.get("ok") is True and isinstance(r.get("caps"), dict), r.get("error"))
        c = r.get("caps") or {}
        check("caps 结构完整（v/version/python/tools/skills/resources/ts）",
              c.get("v") == 2 and c.get("version") and c.get("python")
              and isinstance(c.get("tools"), dict) and isinstance(c.get("skills"), dict)
              and isinstance(c.get("resources"), dict) and c.get("ts"), c)
        tg = (c.get("tools") or {}).get("tags") or []
        check("两端配置的 caps_tags 带出来（camera,大屏）",
              "camera" in tg and "大屏" in tg, tg)
        check("设备侧 tools.loaded 如实=False（夹具没加载工具面）",
              (c.get("tools") or {}).get("loaded") is False, c.get("tools"))
        check("对端没电量也如实 null（不编数字）",
              (c.get("resources") or {}).get("battery_pct") is None, c.get("resources"))
        pr = CAPS.probe(peer, timeout=10)
        check("probe 成功且落缓存（stored=True）",
              pr.get("ok") is True and pr.get("stored") is True, pr)
        check("缓存里读得到同一份（cached）",
              CAPS.cached("devcaps", ttl=300).get("version") == c.get("version"))
        orig = T.fetch_caps
        T.fetch_caps = lambda p, timeout=None: {"ok": True, "caps": None,
                                                "stale_peer": True, "peer": "devcaps"}
        try:
            pr2 = CAPS.probe(peer, timeout=5)
        finally:
            T.fetch_caps = orig
        check("旧端（回信无 caps）-> stale_peer=True，不当失败",
              pr2.get("ok") is True and pr2.get("stale_peer") is True, pr2)
        pr3 = CAPS.probe({"name": "gone", "host": "127.0.0.1", "port": 19999}, timeout=1)
        check("连不上如实失败（不编数据）",
              pr3.get("ok") is False and pr3.get("error"), pr3.get("error"))
        R.upsert("devcaps", "127.0.0.1", 18791)
        rr = CAPS.route(need_tags=["camera"], timeout=5)
        names = [x["name"] for x in rr.get("ranked") or []]
        check("route() 收到名册 -> devcaps 进建议（标签命中）", "devcaps" in names, names)
        hit = next((x for x in rr["ranked"] if x["name"] == "devcaps"), {})
        check("route 的 reasons 里能看到标签命中", any("camera" in x for x in hit.get("reasons") or []),
              hit.get("reasons"))


# ── B-05 版本漂移 ──────────────────────────────────────────────
def b05_drift():
    print("\n[B-05] 版本漂移：一致/异版本/同版本异 git/未知")
    lv, lg = CAPS.local_version()
    check("local_version 拿得到本包版本", lv == _pkg.__version__, (lv, lg))
    check("版本一致 -> 空串（无提示）", CAPS.drift({"version": lv, "git": lg}) == "")
    w1 = CAPS.drift({"version": "0.0.1", "git": "abc"})
    check("异版本 -> 人话提示含两端版本",
          ("0.0.1" in w1) and (lv in w1) and ("漂移" in w1), w1)
    if lg:
        w2 = CAPS.drift({"version": lv, "git": "deadbeef"})
        check("同版本异 git -> 提示代码不同（%s vs deadbeef）" % lg,
              ("不同" in w2) and (lg in w2), w2)
    else:
        check("（本环境 git 拿不到，同版本异 git 分支跳过）", True)
    check("对端没报版本 -> 空串（未知不当漂移）", CAPS.drift({"git": "x"}) == "")
    check("空 caps -> 空串", CAPS.drift({}) == "")
    got = CAPS.drift({"version": 123})
    check("对端版本是数字（坏类型）也不炸（返回字符串）", isinstance(got, str), got)


if __name__ == "__main__":
    root = tempfile.mkdtemp(prefix="xlly-lang-caps-dev-")
    atexit.register(rmtree_report, root)
    b01_build_redline()
    b02_cache()
    b03_router()
    b04_real_http(root)
    b05_drift()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("agents_lang_caps（B-01..05）全部通过")
    sys.exit(0)
