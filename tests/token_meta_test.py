# -*- coding: utf-8 -*-
"""前缀指纹记账：写入对齐、旧账本兼容、归因脚本可读。

[2026-10-18 §87 新增] 钉住三件事：
  1. `token_stats.add(..., meta=)` 的 `recent_meta` 与 `recent` **一一对齐**；
  2. 窗口封顶 200，两个列表一起截断（否则下标会错位）；
  3. 旧账本（只有 `recent`、没有 `recent_meta`）能被 `xlly_prefix_diff.py` 正常读，
     不崩、也不瞎编指纹。
"""
import atexit
import importlib.util
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_tokmeta_")
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("" if cond else "  %s" % detail))
    if not cond:
        FAILS.append(name)


def _stats_path():
    from xlly_harness import config as C
    return os.path.join(C.ROOT_DIR, "token_stats.json")


def t1_aligned_and_capped():
    print("T1 写入对齐 + 窗口封顶")
    from xlly_harness.storage import token_stats as TS
    meta = {"sfp": "aaaa", "tfp": "bbbb", "tnf": "cccc", "n": 78, "model": "m"}
    for i in range(3):
        TS.add(100, 10, 90, 10, model="m", session="s", meta=dict(meta, n=78 + i))
    d = json.load(open(_stats_path(), encoding="utf-8"))
    check("recent_meta 与 recent 等长",
          len(d["recent_meta"]) == len(d["recent"]), (len(d["recent_meta"]), len(d["recent"])))
    check("最后一条带指纹", d["recent_meta"][-1].get("sfp") == "aaaa", d["recent_meta"][-1])
    check("指纹与调用一一对应（n 递增）",
          [m["n"] for m in d["recent_meta"]] == [78, 79, 80],
          [m.get("n") for m in d["recent_meta"]])

    # 超过窗口上限后仍然对齐（这里直接塞 205 次，比真调模型便宜）
    for i in range(205):
        TS.add(1, 1, 1, 0, model="m", session="s", meta={"sfp": "x", "n": i})
    d = json.load(open(_stats_path(), encoding="utf-8"))
    check("窗口封顶 200", len(d["recent"]) == 200 and len(d["recent_meta"]) == 200,
          (len(d["recent"]), len(d["recent_meta"])))


def t2_legacy_book():
    print("T2 旧账本（没有 recent_meta）不崩、不编指纹")
    path = _stats_path()
    json.dump({"total": {}, "by_session": {}, "by_model": {},
               "recent": [[10, 0], [5, 5]]}, open(path, "w", encoding="utf-8"))
    spec = importlib.util.spec_from_file_location(
        "prefix_diff", os.path.join(ROOT, "scripts", "xlly_prefix_diff.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _p, _d, pairs = mod.load()
    check("读到 2 次调用", len(pairs) == 2, len(pairs))
    check("旧记录没有指纹（不编造）", all(not q["meta"] for q in pairs), pairs)
    rep = mod.analyze(pairs, 60)
    check("归因结果不崩且 with_meta=0", rep["with_meta"] == 0, rep["with_meta"])

    # 再补一条新记录：只有最新那条有指纹，且**尾部对齐**（不能挂到老记录上）
    from xlly_harness.storage import token_stats as TS
    TS.add(1, 1, 1, 0, model="m", session="s", meta={"sfp": "new"})
    _p, _d, pairs = mod.load()
    check("新记录带指纹、老记录仍为空",
          pairs[-1]["meta"].get("sfp") == "new" and all(not q["meta"] for q in pairs[:-1]),
          [q["meta"] for q in pairs])
    rep = mod.analyze(pairs, 60)
    check("with_meta=1", rep["with_meta"] == 1, rep["with_meta"])


if __name__ == "__main__":
    t1_aligned_and_capped()
    t2_legacy_book()
    print()
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("全部通过")