# -*- coding: utf-8 -*-
"""配置项「有没有人真的读」审计（比裸词匹配锋利）。

两段链：
  ① DEFAULTS[sec][key]  --apply()-->  config.CONST
  ② config.CONST        --被代码读-->  真的生效

本脚本查的是**第二段**：把 `config.py` 里所有 "CONST = …get(\"key\"…)" 的映射抽出来，
再看产品代码里有没有引用这个常量。**映射了却没人引用 = 这个旋钮改了也没用** ——
和"引用了一个不存在的常量"（`tests/config_knobs_test.py` 管的那半）正好互补。

为什么不用裸词匹配：`tests/preset_audit_test.py` 的 C 组已经是那个口径（任一 py 文件里
出现 `\\bkey\\b` 就算有消费者），于是**注释/文档里提一句**就能让一个死键过关。

用法：python scripts/config_consumer_audit.py [--json]
"""
import ast
import bisect
import io
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP = {"config.py", "config_loader.py", "setup.py", "menu.py"}

# [2026-11-08 优化·M25] 第一段原来对 127 个常量各跑一遍 `\bCONST\b` 全库扫描
# （127×~700 文件 ≈ 8.8 万次），并且每命中一次都用 `t[:pos].count("\n")` 切一份
# 前缀来数行号 —— 实测 31.1s 里有 26.2s 花在 `scan` 自己的循环体里。现在改成：
#   · 每个文件只扫一遍「大写标识符」，用集合查表判断是不是配置常量；
#   · 行号用「换行偏移表 + bisect」算，不再复制前缀字符串。
# 语义保持等价：`(?<!\w)…(?!\w)` 与 `\bCONST\b` 同边界（`\w` 含 Unicode）。
_CONST_TOKEN = re.compile(r"(?<!\w)([A-Z][A-Z0-9_]{2,})(?!\w)")
_NEWLINE = re.compile(r"\n")


def _newline_offsets(text):
    return [m.start() for m in _NEWLINE.finditer(text)]


def _line_of(offsets, pos):
    return bisect.bisect_right(offsets, pos) + 1


def _product_texts(root):
    out = {}
    pkg = os.path.join(root, "xlly_harness")
    for dp, dn, fn in os.walk(pkg):
        dn[:] = [d for d in dn if d not in ("__pycache__", "_attic")]
        for f in fn:
            if f.endswith(".py"):
                rel = os.path.relpath(os.path.join(dp, f), pkg).replace(os.sep, "/")
                out[rel] = io.open(os.path.join(dp, f), encoding="utf-8",
                                   errors="replace").read()
    return out


def scan(root=ROOT):
    cfg_path = os.path.join(root, "xlly_harness", "config.py")
    src = io.open(cfg_path, encoding="utf-8-sig", errors="replace").read()
    # ① 抽出 "大写常量 = … get(\"小写键\" …)" 的映射（同一行内）
    pairs = []
    for ln, line in enumerate(src.splitlines(), 1):
        m = re.match(r"\s*([A-Z][A-Z0-9_]{2,})\s*=", line)
        if not m:
            continue
        km = re.findall(r"get\(\s*[\"']([a-z0-9_]+)[\"']", line)
        if km:
            pairs.append((m.group(1), km[0], ln))
    texts = _product_texts(root)
    # 常量 → 命中列表。多个常量同名（pairs 里重复定义）时共享同一批命中，
    # 与原实现「每个 pair 各自扫一遍、结果相同」一致。
    hits_by_const = {}
    for const, _key, _ln in pairs:
        hits_by_const.setdefault(const, [])
    for rel, t in texts.items():
        offsets = _newline_offsets(t)
        for hm in _CONST_TOKEN.finditer(t):
            bucket = hits_by_const.get(hm.group(1))
            if bucket is not None:
                bucket.append((rel, _line_of(offsets, hm.start())))
    used, unused = [], []
    for const, key, ln in pairs:
        hits = hits_by_const.get(const, [])
        item = {"const": const, "key": key, "config_line": ln,
                "refs": len(hits), "where": sorted({h[0] for h in hits})[:3]}
        (used if hits else unused).append(item)

    # ── 第二段：DEFAULTS 的每个键，有没有被**读**（而不是被提到）──
    # 读形态：`["key"]` / `.get("key"` / `get("key"` / 作为关键字实参 `, "key"` /
    # 位置实参 `("key"`。注释与文档里的提及**不算** —— 这正是 preset_audit C 组
    # （裸词匹配）的盲区。
    sys.path.insert(0, root)
    from xlly_harness import config_loader as CL
    read_rx = {
        "sub": lambda k: re.compile(r"\[\s*[\"']%s[\"']\s*\]" % re.escape(k)),
        "get": lambda k: re.compile(r"\.get\(\s*[\"']%s[\"']" % re.escape(k)),
        "kwarg": lambda k: re.compile(r",\s*[\"']%s[\"']\s*[,)]" % re.escape(k)),
        "posarg": lambda k: re.compile(r"\(\s*[\"']%s[\"']\s*[,)]" % re.escape(k)),
    }
    no_read = []
    for sec, val in CL.DEFAULTS.items():
        if not isinstance(val, dict):
            continue
        for k in val:
            rxs = [rx(k) for rx in read_rx.values()]
            if not any(r.search(t) for t in texts.values() for r in rxs):
                no_read.append({"key": "%s.%s" % (sec, k),
                                "in_comments_only": any(
                                    re.search(r"\b%s\b" % re.escape(k), t)
                                    for t in texts.values())})
    return {"pairs": len(pairs), "used": used, "unused": unused,
            "keys": sum(len(v) for v in CL.DEFAULTS.values() if isinstance(v, dict)),
            "no_read": no_read}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    r = scan()
    if "--json" in argv:
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return 0
    print("config.py 里带配置键的常量映射：%d 个（被引用 %d，**零引用 %d**）"
          % (r["pairs"], len(r["used"]), len(r["unused"])))
    print("\n=== 映射了却没人引用（改了也没用）===")
    for x in r["unused"]:
        print("   %-28s <- %-24s config.py:%d" % (x["const"], x["key"], x["config_line"]))
    print("\n=== DEFAULTS 键里**没有任何读形态**的：%d / %d ==="
          % (len(r["no_read"]), r["keys"]))
    for x in r["no_read"]:
        tag = "（只在注释/文档里出现过）" if x["in_comments_only"] else ""
        print("   %-34s %s" % (x["key"], tag))
    return 0


if __name__ == "__main__":
    sys.exit(main())
