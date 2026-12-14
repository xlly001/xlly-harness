# -*- coding: utf-8 -*-
"""账本（ledger）**运行级哈希链**：历史 append-only，且能验出篡改。

为什么（2026-10-18 §104.5 技术债 / 本轮 §105）：
  `goal_ledger` 是"预算闸到底可不可信"的唯一凭据，但原来**没有任何防篡改手段** ——
  改一行 `.steps.jsonl` 或改 `<run_id>.json`，谁也不知道。
  runlog 有逐行哈希链，ledger 没有。这里给 ledger 补一条**运行级**哈希链：
  每次 `end_run` 把该 run 的文件指纹追加进 `goal_runs/chain.jsonl`（一行一 run，链上一行）。

能验出四类问题（本用例逐条钉住）：
  1. 明细文件被改 / 被删   -> changed
  2. run 文档被改          -> changed
  3. 链中间被改 / 断链     -> broken
  4. **链尾被截断**（删掉最新一笔）-> unsealed_closed（收口了却没入链 = 矛盾）
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_lchain_")

FAILS = []
PER_ROUND = 100


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def _seed():
    from xlly_harness.goal_mode import engine as ge
    rids = []

    def turn(_p):
        return ("推进完成。\n下一步：继续。",
                {"content_chars": 8, "tools": 0, "stop": "ok",
                 "tokens": PER_ROUND, "usage_source": "provider"})

    for i in range(2):
        res = ge.run_selfdrive("账本链测试目标" if i == 0 else "", turn,
                               resume=(i > 0), max_rounds=1)
        rid = str((res or {}).get("run_id") or "")
        if rid:
            rids.append(rid)
    return rids


def _read_chain():
    from xlly_harness.goal_mode import ledger as L
    p = L.chain_path()
    if not os.path.isfile(p):
        return []
    with open(p, encoding="utf-8") as f:
        return [json.loads(x) for x in f if x.strip()]


def main():
    from xlly_harness.goal_mode import ledger as L
    from xlly_harness.cli import slash_commands as SC
    from xlly_harness.server import routes_mode as M

    print("=" * 62)
    print("账本运行级哈希链：封链 + 四类篡改都能验出")
    print("=" * 62)

    print()
    print("1. 收口即封链")
    base = len(_read_chain())
    rids = _seed()
    check("产出了 2 个 run", len(rids) == 2, rids)
    links = _read_chain()
    check("链新增 2 条", len(links) - base == 2, (base, len(links)))
    mine = [x for x in links if str(x.get("run_id") or "") in rids]
    check("两条都属于本次 run", len(mine) == 2, [x.get("run_id") for x in mine])
    check("每条都带文件指纹",
          all(len(str(x.get("run_sha256") or "")) == 64 for x in mine), mine[:1])
    check("每条都带记录数", all(int(x.get("records") or 0) >= 1 for x in mine),
          [x.get("records") for x in mine])
    vc = L.verify_chain()
    check("verify_chain ok", vc.get("ok") is True, vc)
    check("链条数 >= 2", int(vc.get("links") or 0) >= 2, vc.get("links"))

    print()
    print("2. 明细文件被改 -> 必须报出是哪一份")
    rid = rids[0]
    sp = L.steps_path(rid)
    bak_steps = sp + ".bak"
    with open(sp, "rb") as f:
        original_steps = f.read()
    with open(bak_steps, "wb") as f:
        f.write(original_steps)
    with open(sp, "a", encoding="utf-8") as f:
        f.write('{"kind":"attempt","total_tokens":999999}\n')
    v2 = L.verify_chain()
    check("明细被改 -> ok=False", v2.get("ok") is False, v2.get("ok"))
    check("报出的是这个 run", any(rid in str(x) for x in v2.get("changed") or []),
          v2.get("changed"))
    with open(sp, "wb") as f:
        f.write(original_steps)
    os.unlink(bak_steps)
    check("恢复后 ok=True", L.verify_chain().get("ok") is True, L.verify_chain())

    print()
    print("3. run 文档被改 -> 也必须报出")
    rp = L.run_path(rid)
    # 原样字节备份：重新 json.dump 会改变字节，恢复后 sha 也对不上（上一版就栽在这）
    raw_run = open(rp, "rb").read()
    with open(rp, encoding="utf-8") as f:
        doc = json.load(f)
    doc["_tampered"] = True
    with open(rp, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False)
    v3 = L.verify_chain()
    check("run 文档被改 -> ok=False", v3.get("ok") is False, v3.get("ok"))
    check("报出的是这个 run", any(rid in str(x) for x in v3.get("changed") or []),
          v3.get("changed"))
    with open(rp, "wb") as f:
        f.write(raw_run)
    check("恢复后 ok=True", L.verify_chain().get("ok") is True, L.verify_chain())

    print()
    print("4. 链中间被改 -> 断链")
    cp = L.chain_path()
    with open(cp, "rb") as f:
        original_chain = f.read()
    lines = [x for x in original_chain.decode("utf-8").splitlines() if x.strip()]
    idx = max(0, len(lines) - 2)          # 改倒数第二条（不是最新一笔）
    rec = json.loads(lines[idx])
    rec["records"] = 9999
    lines[idx] = json.dumps(rec, ensure_ascii=False)
    with open(cp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    v4 = L.verify_chain()
    check("链被改 -> ok=False", v4.get("ok") is False, v4.get("ok"))
    check("报断链", bool(v4.get("broken")), v4.get("broken"))
    with open(cp, "wb") as f:
        f.write(original_chain)
    check("恢复后 ok=True", L.verify_chain().get("ok") is True, L.verify_chain())

    print()
    print("5. 链尾被截断（删掉最新一笔）-> 靠『收口了却没入链』发现")
    after = [x for x in original_chain.decode("utf-8").splitlines() if x.strip()]
    with open(cp, "w", encoding="utf-8") as f:
        f.write("\n".join(after[:-1]) + "\n")
    v5 = L.verify_chain()
    check("截断 -> ok=False", v5.get("ok") is False, v5.get("ok"))
    check("报出『收口但未入链』的 run",
          bool(v5.get("unsealed_closed")), v5.get("unsealed_closed"))
    with open(cp, "wb") as f:
        f.write(original_chain)
    check("恢复后 ok=True", L.verify_chain().get("ok") is True, L.verify_chain())

    print()
    print("6. 封链**之前**结束的旧 run：算 legacy，不许报成篡改（否则有历史数据的机器全红）")
    import time as _t
    from xlly_harness.goal_mode.state import atomic_write_json
    _old = L.new_run_id()
    _old_doc = {"run_id": _old, "goal_id": "T-LEGACY", "goal": "旧数据",
                "manifest": {"run_id": _old, "started": "2026-10-17 10:00:00"},
                "start": {"at": 1.0, "at_str": "2026-10-17 10:00:00"},
                "end": {"at": _t.mktime(_t.strptime("2026-10-17 10:00:01",
                                                   "%Y-%m-%d %H:%M:%S")),
                        "at_str": "2026-10-17 10:00:01", "state": "GOAL_COMPLETED"}}
    atomic_write_json(L.run_path(_old), _old_doc, indent=1)
    v6 = L.verify_chain()
    check("旧 run 被归为 legacy", _old in (v6.get("legacy") or []), v6.get("legacy"))
    check("旧 run 不算『收口未入链』",
          _old not in (v6.get("unsealed_closed") or []), v6.get("unsealed_closed"))
    check("有 legacy 时 ok 仍为 True", v6.get("ok") is True, v6.get("broken"))

    # 反向：**今天结束**却没入链的 run 仍必须判可疑（截断检测不能被 legacy 削弱）
    _now_id = L.new_run_id()
    _now_doc = {"run_id": _now_id, "goal_id": "T-TRUNC", "goal": "新数据",
                "manifest": {"run_id": _now_id},
                "start": {"at": _t.time()},
                "end": {"at": _t.time(), "at_str": _t.strftime("%Y-%m-%d %H:%M:%S"),
                        "state": "GOAL_COMPLETED"}}
    atomic_write_json(L.run_path(_now_id), _now_doc, indent=1)
    v6b = L.verify_chain()
    check("新近结束却未入链 -> 仍判可疑",
          _now_id in (v6b.get("unsealed_closed") or []), v6b.get("unsealed_closed"))
    check("此时 ok=False", v6b.get("ok") is False, v6b.get("ok"))
    try:
        os.unlink(L.run_path(_now_id))
    except OSError:
        pass
    try:
        os.unlink(L.run_path(_old))
    except OSError:
        pass

    print()
    print("7. 入口：CLI 与接口都能看到账本链结论")
    txt = SC._goal_verify("")
    check("CLI 显示账本哈希链", "账本哈希链" in txt, txt[-300:])
    check("CLI 显示『通过』", "账本哈希链：通过" in txt, txt[-300:])
    api = M.verify_runlog()
    lc = api.get("ledger_chain") or {}
    check("接口带 ledger_chain", bool(lc), api.keys())
    check("接口 ledger_chain.ok=True", lc.get("ok") is True, lc)

    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("账本哈希链测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
