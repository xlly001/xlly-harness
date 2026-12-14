#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""项目规则文件（AGENTS.md 家族）回归测试。

背景
----
对照「AI CLI 落地清单」审计发现：Codex / Claude Code / Gemini CLI / Cursor
都有项目规则文件入口（AGENTS.md / CLAUDE.md / GEMINI.md / .cursorrules），
而 XLLY 全仓 0 处。本测试守住新加的 `agent/project_rules.py`：
发现、优先级、预算、编码容错、缓存稳定性。

缓存稳定性是**重点**：system prompt 必须 byte-stable，否则整条前缀的
token 缓存失效（见 agent/prompt.py 的 runtime_snapshot 说明）。
"""
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT, tmpdir  # noqa: E402

from xlly_harness.agent import project_rules as PR  # noqa: E402

fails = []


def check(name, cond, extra=""):
    print("  %-44s %s %s" % (name, "[ok]" if cond else "[!!]", extra))
    if not cond:
        fails.append(name)


def _make_root():
    """优先用系统临时目录；不可写则回退到项目内（某些沙箱会拒系统临时区）。"""
    for cand in (None, os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            ".selftest", "rules_tmp")):
        try:
            if cand is None:
                root = tempfile.mkdtemp(prefix="xlly-rules-")
            else:
                shutil.rmtree(cand, ignore_errors=True)
                os.makedirs(cand, exist_ok=True)
                root = cand
            probe = os.path.join(root, ".w")
            with open(probe, "w", encoding="utf-8") as f:
                f.write("x")
            os.remove(probe)
            return root
        except Exception:
            continue
    return None


def w(path, text, enc="utf-8"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding=enc) as f:
        f.write(text)


ROOT = _make_root()
if ROOT is None:
    print("  [skip-env] 无法创建可写临时目录，跳过")
    sys.exit(0)

try:
    print("=== 发现与向上查找 ===")
    p1 = os.path.join(ROOT, "proj1")
    w(os.path.join(p1, "AGENTS.md"), "规则A：用中文注释。")
    txt, src = PR.load_rules(p1)
    check("cwd 直接命中 AGENTS.md", len(src) == 1 and "规则A" in txt)
    check("带来源标题", "【项目规则 · 来自 AGENTS.md】" in txt)

    p2 = os.path.join(ROOT, "proj2")
    w(os.path.join(p2, "AGENTS.md"), "规则B：测试必须跑。")
    sub = os.path.join(p2, "src", "deep", "nested")
    os.makedirs(sub, exist_ok=True)
    txt2, src2 = PR.load_rules(sub)
    check("从深层子目录向上找到", "规则B" in txt2 and len(src2) == 1)

    p3 = os.path.join(ROOT, "proj3")
    w(os.path.join(p3, "AGENTS.md"), "外层规则C。")
    inner = os.path.join(p3, "inner")
    w(os.path.join(inner, "AGENTS.md"), "内层规则D。")
    txt3, _ = PR.load_rules(inner)
    check("最近一层命中即停", "内层规则D" in txt3 and "外层规则C" not in txt3)
    _, src14 = PR.load_rules(sub, max_levels=1)
    check("max_levels=1 不向上找", src14 == [])

    print("=== 多文件与优先级 ===")
    p4 = os.path.join(ROOT, "proj4")
    for n, t in (("AGENTS.md", "AAA"), ("CLAUDE.md", "BBB"),
                 ("GEMINI.md", "CCC"), (".cursorrules", "DDD"),
                 ("XLLY.md", "EEE")):
        w(os.path.join(p4, n), t)
    txt4, src4 = PR.load_rules(p4)
    order = [s["name"] for s in src4]
    check("5 个文件全部加载", len(src4) == 5, order)
    check("按优先级排序", order == ["AGENTS.md", "CLAUDE.md", "GEMINI.md",
                                    ".cursorrules", "XLLY.md"], order)
    check("拼接顺序与优先级一致",
          txt4.index("AAA") < txt4.index("BBB") < txt4.index("CCC"))

    print("=== 预算控制 ===")
    p5 = os.path.join(ROOT, "proj5")
    w(os.path.join(p5, "AGENTS.md"), "X" * 5000)
    w(os.path.join(p5, "CLAUDE.md"), "Y" * 5000)
    txt5, src5 = PR.load_rules(p5, max_chars=3000)
    check("超预算被截断", len(txt5) <= 3200, len(txt5))
    check("截断有标注", "截断" in txt5)
    check("未收全部文件", len(src5) <= 2)
    txt6, _ = PR.load_rules(p5, max_chars=10)
    check("极小预算不崩", isinstance(txt6, str))

    print("=== 边界与编码 ===")
    p7 = os.path.join(ROOT, "empty")
    os.makedirs(p7, exist_ok=True)
    t7, s7 = PR.load_rules(p7)
    check("无规则返回空串", t7 == "" and s7 == [])
    check("cwd 不存在不崩", PR.load_rules(os.path.join(ROOT, "nope"))[0] == "")
    # [2026-10-11 修·真 bug] 原来空 cwd 直接返回空 -> 规则静默消失。
    # 现在回落到进程当前目录；用"与 load_rules(os.getcwd()) 完全一致"来钉死。
    check("cwd 为空不崩（回落到进程当前目录）",
          PR.load_rules("")[0] == PR.load_rules(os.getcwd())[0])

    p9 = os.path.join(ROOT, "proj9")
    w(os.path.join(p9, "AGENTS.md"), "中文规则：不要删库。", enc="gbk")
    check("GBK 文件可读", "不要删库" in PR.load_rules(p9)[0])

    p10 = os.path.join(ROOT, "proj10")
    w(os.path.join(p10, "AGENTS.md"), "\ufeff带BOM的规则")
    check("BOM 不残留", "带BOM的规则" in PR.load_rules(p10)[0])

    print("=== 缓存稳定性（前缀 token 缓存的前提）===")
    a = PR.load_rules(p1)[0]
    b = PR.load_rules(p1)[0]
    check("同轮内 byte-stable", a == b)
    PR.clear_cache()
    check("清缓存后内容一致", a == PR.load_rules(p1)[0])
    time.sleep(0.02)
    w(os.path.join(p1, "AGENTS.md"), "规则A：改过了。")
    d = PR.load_rules(p1)[0]
    check("文件改动后缓存失效", "改过了" in d and d != a)

    print("=== 指纹（给 context.py 缓存键用）===")
    sig = PR.rules_signature(p1)
    check("指纹非空且是元组", isinstance(sig, tuple) and len(sig) == 1, sig)
    check("无规则时指纹为空", PR.rules_signature(p7) == ())
    sig2 = PR.rules_signature(p1)
    check("指纹可重复", sig == sig2)

    print("=== /rules 摘要 ===")
    lines, n = PR.summarize(p4)
    check("有规则时列出文件", n > 0 and any("AGENTS.md" in l for l in lines))
    lines0, n0 = PR.summarize(p7)
    check("无规则时给出提示与候选名",
          n0 == 0 and any("未找到" in l for l in lines0)
          and any("AGENTS.md" in l for l in lines0))
    print("=== 本工作区规则文件不许被静默截断（[2026-10-11]）===")
    _ws = os.path.dirname(ROOT)
    _ws_rule = os.path.join(_ws, "xlly.md")
    if os.path.isfile(_ws_rule):
        with open(_ws_rule, encoding="utf-8") as _fh:
            _raw = _fh.read()
        _txt, _src = PR.load_rules(_ws)
        check("工作区 xlly.md 未被截断（默认上限内）", "被截断" not in _txt,
              "原文件 %d 字符 / 上限 %d" % (len(_raw), PR.DEFAULT_MAX_CHARS))
        check("规则内容基本完整（切掉不超过 60 字符的头尾开销）",
              len(_raw) - len(_txt) <= 60, (len(_raw), len(_txt)))
    else:
        check("没有工作区 xlly.md 时跳过（不算失败）", True)

    print("=== 空 cwd 回落（[2026-10-11] 真 bug 护栏）===")
    _tmp_empty = tempfile.mkdtemp(prefix="rules-emptycwd-")
    w(os.path.join(_tmp_empty, "XLly.md"), "空cwd规则")
    _old_cwd = os.getcwd()
    try:
        os.chdir(_tmp_empty)
        _files = PR.find_rule_files("")
        check("空 cwd 也能找到规则", len(_files) == 1, _files)
        _txt, _src = PR.load_rules("")
        check("load_rules('') 读到内容", "空cwd规则" in _txt and len(_src) == 1, _txt[:40])
    finally:
        os.chdir(_old_cwd)
        shutil.rmtree(_tmp_empty, ignore_errors=True)

finally:
    shutil.rmtree(ROOT, ignore_errors=True)

print()
if fails:
    print("失败 %d 项：%s" % (len(fails), "; ".join(fails)))
    sys.exit(1)
print("项目规则测试全部通过")
