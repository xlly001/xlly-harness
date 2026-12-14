# -*- coding: utf-8 -*-
"""锚点**外发凭据**：一条短文本，用来事后核对"链没被改过"。

为什么（2026-10-20 §106.5）：
  锚点文件留在本机时，攻击者可以把"链 + 锚点"一起删了重造。真正闭合靠**外发**：
  把一条约 70 字符、不含任何目标内容的凭据贴到聊天/邮件/另一台机器；
  之后用 `verify_against_anchor()` 拿它对当前链 —— 本地重造就对不上。

本用例钉住语义（这是难点）：
  · **正常增长**（锚点之后又跑了新 run）必须仍然通过 —— 否则天天误报，等于没有；
  · 链比凭据短 -> 失败（截断/重建）；
  · 同一笔内容变了 -> 失败（那一笔被改/整链重造）；
  · 长度不变但整文件 sha 变了 -> 失败（整条链被重造）；
  · 乱码凭据 -> 明确报格式错误，不许崩、不许当成"通过"。
"""
import re
import sys
import os
import json
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_atok_")

FAILS = []
# 匹配凭据本身（可能出现在缩进/多行文本里）；校验"整串是否合法"用 fullmatch
TOKEN_RE = re.compile(r"xly1:\d+:[0-9a-f]{16}:[0-9a-f]{16}:\d+")
TOKEN_FULL = re.compile(r"^xly1:\d+:[0-9a-f]{16}:[0-9a-f]{16}:\d+$")


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def _run_once(idx):
    from xlly_harness.goal_mode import engine as ge

    def turn(_p):
        return ("推进。\n下一步：继续。", {"content_chars": 6, "tools": 0,
                                         "stop": "ok", "tokens": 100,
                                         "usage_source": "provider"})
    return ge.run_selfdrive("外发凭据测试" if idx == 0 else "", turn,
                            resume=(idx > 0), max_rounds=1)


def main():
    from xlly_harness.goal_mode import ledger as L
    from xlly_harness.cli import slash_commands as SC
    from xlly_harness.server import routes_mode as M

    print("=" * 62)
    print("锚点外发凭据：正常增长通过、截断/重造/乱码必败")
    print("=" * 62)

    print()
    print("1. 生成凭据（先跑两次，让链有 2 笔，才有「截断到凭据之前」的空间）")
    _run_once(0)
    _run_once(1)
    row = L.anchor_chain("外发测试")
    tok = L.anchor_token(row)
    check("凭据非空", bool(tok), tok)
    check("凭据格式正确（xly1:笔数:链尾16:sha16:epoch）", bool(TOKEN_FULL.match(tok)), tok)
    check("凭据笔数 >= 2", int(L.parse_anchor_token(tok).get("links") or 0) >= 2,
          L.parse_anchor_token(tok))
    check("凭据不含目标内容", "目标" not in tok)
    check("解析回来一致", L.parse_anchor_token(tok).get("links") == int(row["links"]),
          L.parse_anchor_token(tok))

    print()
    print("2. 用凭据核对当前链：通过")
    r = L.verify_against_anchor(tok)
    check("核对通过", r.get("ok") is True, r)
    check("说明里带笔数", "笔" in str(r.get("reason")), r.get("reason"))

    print()
    print("3. 正常增长（又跑了一个 run）仍必须通过 —— 否则天天误报")
    _run_once(2)
    r2 = L.verify_against_anchor(tok)
    check("链变长后仍通过", r2.get("ok") is True, r2)
    check("说明里承认是正常追加", "新增" in str(r2.get("reason")), r2.get("reason"))

    print()
    print("4. 链被截断到凭据之前 -> 失败")
    cp = L.chain_path()
    real = open(cp, "rb").read()
    lines = [x for x in real.decode("utf-8").splitlines() if x.strip()]
    with open(cp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines[:1]) + "\n")
    r3 = L.verify_against_anchor(tok)
    check("截断 -> 失败", r3.get("ok") is False, r3.get("ok"))
    check("原因是链比凭据短", "比凭据短" in str(r3.get("reason")), r3.get("reason"))
    with open(cp, "wb") as f:
        f.write(real)
    check("恢复后通过", L.verify_against_anchor(tok).get("ok") is True)

    print()
    print("5. 同一笔被改（整条链重造到同样长度，内容不同）-> 失败")
    rebuilt, prev = [], "0" * 64
    for i, ln in enumerate(lines):
        rec = json.loads(ln)
        body = {k: v for k, v in rec.items() if k not in ("hash", "prev", "seq")}
        body["records"] = 777 + i
        row2 = dict(body)
        row2["seq"] = i
        row2["prev"] = prev
        row2["hash"] = L._chain_hash(prev, body)
        rebuilt.append(json.dumps(row2, ensure_ascii=False))
        prev = row2["hash"]
    with open(cp, "w", encoding="utf-8") as f:
        f.write("\n".join(rebuilt) + "\n")
    r4 = L.verify_against_anchor(tok)
    check("重造 -> 失败", r4.get("ok") is False, r4.get("ok"))
    check("原因提到对不上", "对不上" in str(r4.get("reason")), r4.get("reason"))
    with open(cp, "wb") as f:
        f.write(real)
    check("恢复后通过", L.verify_against_anchor(tok).get("ok") is True)

    print()
    print("6. 乱码凭据 -> 明确报格式错误，不许崩、不许当通过")
    for bad in ("", "xyz", "xly1:2:zz", "xly2:1:a:b:1", "xly1:x:y:z:w"):
        rb = L.verify_against_anchor(bad)
        check("乱码被拒：%r" % (bad,), rb.get("ok") is False, rb)
        check("乱码有原因：%r" % (bad,), bool(rb.get("reason")), rb)

    print()
    print("7. 入口：CLI 与接口")
    txt = SC._goal_anchor("cli 外发")
    check("CLI 打印外发凭据", "外发凭据" in txt and TOKEN_RE.search(txt), txt[-260:])
    m = TOKEN_RE.search(txt)
    tok2 = m.group(0) if m else ""
    ok_txt = SC._goal_anchor("check " + tok2)
    check("CLI check 通过", "[ok]" in ok_txt, ok_txt[:160])
    bad_txt = SC._goal_anchor("check xly1:999:aaaaaaaaaaaaaaaa:bbbbbbbbbbbbbbbb:1")
    check("CLI check 失败会明确警示", "[!!]" in bad_txt, bad_txt[:200])
    api = M.verify_runlog(anchor=tok2)
    ac = api.get("anchor_check") or {}
    check("接口 anchor_check 通过", ac.get("ok") is True, ac)
    api2 = M.verify_runlog(anchor="xly1:999:aaaaaaaaaaaaaaaa:bbbbbbbbbbbbbbbb:1")
    check("接口坏凭据 -> ok=False", (api2.get("anchor_check") or {}).get("ok") is False,
          api2.get("anchor_check"))

    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("锚点外发凭据测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
