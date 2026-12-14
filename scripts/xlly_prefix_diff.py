# -*- coding: utf-8 -*-
"""前缀归因：看"每次调用前缀到底哪一块在变"。

为什么需要它：
  `/doctor` 的「缓存复用」只会说"命中率 89.8%，低于基线" —— 但前缀失效有四个
  来源，看起来都一样：① system 提示里混进时间戳/电量/任务数；② 工具集增删
  （hotload 插件、lock_after_turn）；③ 工具 schema 内容被改写；④ 换模型。
  `llm/client.py` 每次调用都会把 system 文本、工具 schema、工具名集合各算一个
  短哈希记进 `token_stats.json` 的 `recent_meta`（与 `recent` 一一对应），
  本脚本把相邻两次的这几个哈希比一比，直接告诉你"谁在改前缀"。

用法：
  python scripts/xlly_prefix_diff.py            # 看最近 60 次
  python scripts/xlly_prefix_diff.py --last 200 # 看全部窗口
  python scripts/xlly_prefix_diff.py --json     # 机器可读
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
if REPO not in sys.path:
    sys.path.insert(0, REPO)

FIELDS = (("sfp", "system 文本"), ("tfp", "工具 schema"),
          ("tnf", "工具名集合"), ("model", "模型"))


def load():
    from xlly_harness import config as C
    path = os.path.join(C.ROOT_DIR, "token_stats.json")
    if not os.path.isfile(path):
        return path, {}, []
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError) as e:
        raise SystemExit("[!!] 读不了 %s：%s" % (path, e))
    recent = d.get("recent") or []
    meta = d.get("recent_meta") or []
    # 旧账本没有 recent_meta：按"全空"对齐，避免下标错位
    pairs = []
    # 两个窗口都从**尾部**追加、都可能被截断到 200 —— 必须按尾部对齐。
    # 实测踩过：recent 200 条、meta 2 条时，从头按 i 取会把指纹挂到最老的两条上，
    # 于是最新的两次调用反而显示"没有指纹"。
    offset = len(recent) - len(meta)
    for i, r in enumerate(recent):
        m = meta[i - offset] if i >= offset else {}
        hit, miss = (int(r[0]), int(r[1])) if isinstance(r, (list, tuple)) and len(r) >= 2 else (0, 0)
        total = hit + miss
        rate = (hit / total * 100.0) if total else None
        pairs.append({"i": i, "hit": hit, "miss": miss, "rate": rate, "meta": m or {}})
    return path, d, pairs


def analyze(pairs, last=60):
    if last and last > 0:
        pairs = pairs[-last:]
    have_meta = [p for p in pairs if p["meta"]]
    changes = {label: 0 for _key, label in FIELDS}
    transitions = []
    for prev, cur in zip(pairs, pairs[1:]):
        pm, cm = prev["meta"] or {}, cur["meta"] or {}
        if not pm or not cm:
            continue                      # 旧记录没有指纹，跳过（不编数）
        diff = [label for key, label in FIELDS if pm.get(key) != cm.get(key)]
        for key, label in FIELDS:
            if pm.get(key) != cm.get(key):
                changes[label] += 1
        # 工具数变化单独看（"增删工具"与"schema 改写"是两件事）
        if pm.get("n") != cm.get("n"):
            changes["工具数量"] = changes.get("工具数量", 0) + 1
        if diff:
            transitions.append({"from": prev["i"], "to": cur["i"],
                                "changed": diff, "rate": cur["rate"],
                                "n": (pm.get("n"), cm.get("n"))})
    lows = [p for p in pairs if p["rate"] is not None and p["rate"] < 80]
    return {"window": len(pairs), "with_meta": len(have_meta),
            "changes": changes, "transitions": transitions, "low": lows}


def main(argv=None):
    ap = argparse.ArgumentParser(description="前缀变化归因（只读本地账本）")
    ap.add_argument("--last", type=int, default=60, help="只看最近 N 次（0=全部）")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    path, _d, pairs = load()
    if not pairs:
        print("账本里还没有调用记录：%s" % path)
        return 0
    rep = analyze(pairs, a.last)
    if a.json:
        print(json.dumps({"path": path, **rep}, ensure_ascii=False, indent=2))
        return 0

    print("账本：%s" % path)
    print("窗口：最近 %d 次调用（带前缀指纹 %d 次）"
          % (rep["window"], rep["with_meta"]))
    if not rep["with_meta"]:
        print("  尚无可归因的记录 —— 下一次真实模型调用后才会出现"
              "（旧账本只有 [hit, miss]，没有指纹）。")
        return 0

    print("\n相邻两次之间，各块变化的次数：")
    total = sum(v for k, v in rep["changes"].items() if k != "工具数量")
    for _k, label in FIELDS:
        print("  %-14s %4d 次" % (label, rep["changes"].get(label, 0)))
    if rep["changes"].get("工具数量"):
        print("  %-14s %4d 次（增删工具是前缀失效的头号来源）"
              % ("工具数量", rep["changes"]["工具数量"]))
    if total == 0:
        print("  （前缀没变过 —— 若命中率仍低，问题在 messages 中段或厂商侧）")

    if rep["low"]:
        print("\n命中率 <80% 的调用里，最近 5 次的前缀变化：")
        low_ids = {p["i"] for p in rep["low"]}
        shown = 0
        for tr in reversed(rep["transitions"]):
            if tr["to"] in low_ids and shown < 5:
                print("  #%d -> #%d  变了：%s ｜ 命中 %s ｜ 工具数 %s -> %s"
                      % (tr["from"], tr["to"], "、".join(tr["changed"]),
                         ("%.1f%%" % tr["rate"]) if tr["rate"] is not None else "?",
                         tr["n"][0], tr["n"][1]))
                shown += 1
        if not shown:
            first_meta = next((q["i"] for q in pairs if q["meta"]), None)
            if first_meta is not None and all(q["i"] == first_meta for q in rep["low"]):
                print("  （低命中的那次是**冷启动**：没有可复用的前序，属正常）")
            else:
                print("  （低命中那几次的前缀**没变** —— 往 messages 中段/厂商侧查）")

    print("\n下一步：哪一块计数最高就先查哪一块")
    print("  system 文本  -> agent/prompt.py 里是否混入时间/电量/任务数")
    print("  工具 schema  -> hotload 是否每轮重载插件；_LEAN_FROZEN 是否被跳过")
    print("  模型         -> 换模型 = 换缓存命名空间，首轮必然全价")
    return 0


if __name__ == "__main__":
    sys.exit(main())