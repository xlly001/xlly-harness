# -*- coding: utf-8 -*-
"""账本链**锚点**：对付"整条链被重造"的攻击（§105.6 的边界）。

为什么（2026-10-20）：
  运行级哈希链能发现"链被改/被截断"，但攻击者若把 chain.jsonl **整个删掉**，
  再用内部自洽的方式重造一份，链自己验得过 —— 因为链没有外部锚。
  锚点把 `(笔数, 链尾哈希, 整文件 sha256)` 另存到 chain.anchors.jsonl；
  要掩盖历史必须连锚点一起改，而锚点一旦被拷走/外发，本地重造就对不上了。

本用例钉住：
  1. 打锚点后 `verify_chain()` 通过，且能看到锚点笔数/链尾；
  2. **链被重造**（内部自洽、长度不变、内容不同）-> 锚点比对失败（这就是价值）；
  3. **链被截断到锚点之前** -> 也失败；
  4. 恢复真实链 -> 重新通过；
  5. CLI `/goal anchor` 与 `/goal verify` 都能看到锚点信息；
  6. 取证包会带上锚点文件与账本链结论。
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_anchor_")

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
        res = ge.run_selfdrive("锚点测试目标" if i == 0 else "", turn,
                               resume=(i > 0), max_rounds=1)
        rid = str((res or {}).get("run_id") or "")
        if rid:
            rids.append(rid)
    return rids


def main():
    from xlly_harness.goal_mode import ledger as L
    from xlly_harness.goal_mode import bundle as B
    from xlly_harness.cli import slash_commands as SC

    print("=" * 62)
    print("账本链锚点：防整条链被重造")
    print("=" * 62)

    print()
    print("1. 打锚点")
    _seed()
    # 共享数据根：别的测试可能已经打过锚点，所以按**增量**断言
    base_anchors = len(L.load_anchors())
    vc0 = L.verify_chain()
    check("先确认当前链是好的", vc0.get("ok") is True, vc0.get("broken"))
    row = L.anchor_chain("测试锚点")
    check("锚点写入成功", bool(row), row)
    check("锚点带笔数与链尾",
          int(row.get("links") or 0) >= 2 and len(str(row.get("tail_hash") or "")) == 64,
          row)
    vc = L.verify_chain()
    anc = vc.get("anchors") or {}
    check("verify_chain 通过且看到锚点", vc.get("ok") is True, vc.get("broken"))
    check("锚点数量 +1", int(anc.get("count") or 0) == base_anchors + 1,
          (anc.get("count"), base_anchors))
    check("锚点 ok", anc.get("ok") is True, anc.get("broken"))

    print()
    print("2. 链被**重造**（内部自洽、长度不变）-> 锚点必须发现")
    cp = L.chain_path()
    with open(cp, "rb") as f:
        real_chain = f.read()
    lines = [x for x in real_chain.decode("utf-8").splitlines() if x.strip()]
    rebuilt = []
    prev = "0" * 64
    for i, ln in enumerate(lines):
        rec = json.loads(ln)
        body = {k: v for k, v in rec.items() if k not in ("hash", "prev", "seq")}
        body["records"] = 4242 + i          # 内容改了，但链内部仍自洽
        row2 = dict(body)
        row2["seq"] = i
        row2["prev"] = prev
        row2["hash"] = L._chain_hash(prev, body)
        rebuilt.append(json.dumps(row2, ensure_ascii=False))
        prev = row2["hash"]
    with open(cp, "w", encoding="utf-8") as f:
        f.write("\n".join(rebuilt) + "\n")
    v2 = L.verify_chain()
    check("重造后 ok=False", v2.get("ok") is False, v2.get("ok"))
    check("原因是锚点与链不一致",
          any("锚点" in str(b) for b in v2.get("broken") or []), v2.get("broken"))
    with open(cp, "wb") as f:
        f.write(real_chain)
    check("恢复真链 -> ok=True", L.verify_chain().get("ok") is True,
          L.verify_chain().get("broken"))

    print()
    print("3. 链被截断到锚点之前 -> 也必须发现")
    with open(cp, "w", encoding="utf-8") as f:
        f.write(lines[0] + "\n")           # 只留第一笔，锚点记的是 >=2 笔
    v3 = L.verify_chain()
    check("截断后 ok=False", v3.get("ok") is False, v3.get("ok"))
    check("提示链比锚点短",
          any("比锚点短" in str(b) for b in v3.get("broken") or []),
          v3.get("broken"))
    with open(cp, "wb") as f:
        f.write(real_chain)
    check("恢复真链 -> ok=True", L.verify_chain().get("ok") is True)

    print()
    print("4. 再打一个锚点（append-only）")
    row3 = L.anchor_chain("第二个锚点")
    check("第二个锚点写入", bool(row3), row3)
    check("锚点数量 +2", len(L.load_anchors()) == base_anchors + 2,
          (len(L.load_anchors()), base_anchors))
    check("锚点之间也串哈希", str(row3.get("prev") or "") == str(row.get("hash") or ""),
          (row3.get("prev"), row.get("hash")))

    print()
    print("5. CLI 入口")
    txt = SC._goal_anchor("cli 锚点")
    check("CLI anchor 打印路径与链尾", "锚点已写入" in txt and "链尾" in txt, txt[:200])
    txt2 = SC._goal_verify("")
    check("CLI verify 显示锚点信息", "锚点" in txt2, txt2[-260:])
    check("CLI verify 说链通过", "账本哈希链：通过" in txt2, txt2[-260:])

    print()
    print("6. 取证包带锚点文件与账本链结论")
    rids = _seed()
    info = B.build(rids[-1])
    names = [f.get("name") or "" for f in info.get("files") or []]
    check("包里有锚点文件", any(n.endswith(".ledger.anchors.jsonl") for n in names),
          names)
    lc = info.get("ledger_chain") or {}
    check("包里有账本链结论", lc.get("ok") is True, lc)
    check("包里有锚点计数", int(lc.get("anchors") or 0) >= 2, lc)
    exp = B.export(rids[-1])
    out = str(exp.get("out_dir") or "")
    check("导出后锚点文件也在", os.path.isfile(
        os.path.join(out, next(n for n in names if n.endswith(".ledger.anchors.jsonl")))),
        out)
    try:
        import shutil
        shutil.rmtree(out, ignore_errors=True)
    except Exception:                                            # noqa: BLE001
        pass

    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("账本链锚点测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
