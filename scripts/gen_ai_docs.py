#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从代码生成 AI 文档事实表。

不导入 xlly_harness，避免初始化数据根/工具注册；全部基于 AST + 文本扫描。
用法：
  python scripts/gen_ai_docs.py --write
  python scripts/gen_ai_docs.py --check
"""
from __future__ import annotations
import argparse, ast, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
AI = DOCS / "ai"


def text(rel):
    return (ROOT / rel).read_text(encoding="utf-8", errors="replace")


def routes():
    src = text("xlly_harness/server/app.py")
    method = "?"
    out = []
    lines = src.splitlines()
    # [2026-11-07] 路径拼接硬化：原来只抓单个字符串字面量，`if p == "/a" + "/b":`
    # 会在第一个引号处截断（SSE 端点曾被记成 `/events`）。这里把 `+` 连接的
    # 相邻字面量先拼起来再登记，避免生成器产出残缺路径。
    strcat = r'"(?:[^"\\]|\\.)*"(?:\s*\+\s*"(?:[^"\\]|\\.)*")*'
    for i, line in enumerate(lines, 1):
        if re.match(r"^\s*def do_GET\b", line):
            method = "GET"
        elif re.match(r"^\s*def do_POST\b", line):
            method = "POST"
        m = re.search(r'if p\s*==\s*(' + strcat + ')', line)
        if m:
            path = "".join(re.findall(r'"((?:[^"\\]|\\.)*)"', m.group(1)))
            if path.startswith("/v1/"):
                out.append((method, path, "exact", i)); continue
        m = re.search(r'if p\.startswith\(\s*(' + strcat + ')', line)
        if m:
            path = "".join(re.findall(r'"((?:[^"\\]|\\.)*)"', m.group(1)))
            if path.startswith("/v1/"):
                out.append((method, path + "*", "prefix", i)); continue
        # [2026-10-22] `if p in ("/v1/mode/goal", "/v1/mode/plan", ...)` 这种
        # 批量路由：原来只认 `p ==` / startswith，API.md 会漏掉 plan/team/goal/
        # resume（goal_contract_doc_test 因此报「文档没提到端点」）。
        if re.search(r'if p\s+in\s*\(', line):
            chunk = line
            j = i
            while ")" not in chunk[j - i:].split("(", 1)[-1] and j < len(lines):
                j += 1
                if j <= len(lines):
                    chunk += " " + lines[j - 1]
            head = chunk.split("(", 1)[-1]
            for sub in re.findall(r'"(/v1/[^"]*)"', head.split(")")[0]):
                out.append((method, sub, "exact", i))
    seen, uniq = set(), []
    for item in out:
        if item[1] not in seen:
            seen.add(item[1]); uniq.append(item)
    return uniq


# 不走 `@tool` 装饰器、而是由 helper 调用动态注册的工具别名。
# helper 的首个位置参数就是最终注册进 TOOL_MAP 的名字（如
# `_make_win_alias("win_uia_click", ...)` / `_make_alias("win_ask_dialog", ...)`），
# 只扫装饰器的纯 AST 口径会漏掉这些名字：588 vs 运行时 TOOL_MAP 599。
_TOOL_DYNAMIC_HELPERS = {"_make_alias", "_make_win_alias"}


def tools():
    rows = []      # `@tool` 装饰器声明
    dyn = []       # helper 动态注册（`_make_alias` / `_make_win_alias`）
    for path in sorted((ROOT / "xlly_harness").rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        rel = path.relative_to(ROOT).as_posix()
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for dec in node.decorator_list:
                name = None
                if isinstance(dec, ast.Call) and dec.args:
                    fn = getattr(dec.func, "id", None) or getattr(dec.func, "attr", None)
                    if fn == "tool":
                        a0 = dec.args[0]
                        if isinstance(a0, ast.Constant) and isinstance(a0.value, str):
                            name = a0.value
                elif isinstance(dec, ast.Name) and dec.id == "tool":
                    name = node.name
                if name:
                    rows.append((name, rel))
        # 补扫 helper 动态注册，保证静态口径与运行时注册表一致。
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            fn = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if fn in _TOOL_DYNAMIC_HELPERS:
                a0 = node.args[0]
                if isinstance(a0, ast.Constant) and isinstance(a0.value, str):
                    dyn.append((a0.value, rel))
    uniq = {}
    for name, rel in rows + dyn:
        uniq.setdefault(name, rel)
    return rows, uniq

def tests():
    src = text("tests/run_quick.py")
    quick, full, section = [], [], None
    for line in src.splitlines():
        if re.match(r"^QUICK:\s*list", line):
            section = quick
        elif re.match(r"^FULL:\s*list", line):
            section = full
        elif section is not None:
            m = re.search(r'\(\s*"([^"]+\.py)"\s*,\s*(True|False)\s*\)', line)
            if m:
                section.append(m.group(1))
            elif re.match(r"^\]", line):
                section = None
    return quick, full


def platforms():
    src = text("xlly_harness/platforms/__init__.py")
    m = re.search(r"_REGISTRY\s*=\s*\{(.*?)\n\}", src, re.S)
    return re.findall(r'"([a-z]+)"\s*:', m.group(1)) if m else []


def protocol():
    src = text("xlly_harness/agents_lang/protocol.py")
    m = re.search(r"KINDS\s*=\s*\((.*?)\)", src, re.S)
    kinds = re.findall(r'"([a-z]+)"', m.group(1)) if m else []
    p = re.search(r'PROTO\s*=\s*"([^"]+)"', src)
    return (p.group(1) if p else ""), kinds


def config_top():
    try:
        tree = ast.parse(text("xlly_harness/config.py"))
    except SyntaxError:
        return []
    out = []
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id.isupper():
                    out.append(t.id)
    return out


def facts_md():
    r, (tr, u), (q, f), pl, (proto, kinds), cfg = (
        routes(), tools(), tests(), platforms(), protocol(), config_top())
    deco = {name for name, _ in tr}
    dyn = len(u) - len(deco)
    lines = ["# 代码事实表（自动生成）", "",
             "> 由 `scripts/gen_ai_docs.py --write` 生成；改代码后重跑。"
             "数字对应生成时点，不是常数；条目数见下方「规模」一节的现算值。", "",
             "## 规模", "",
             "- 服务端路由（去重后）：%d" % len(r),
             "- 工具装饰器：%d；唯一工具名：%d（含 helper 动态注册 %d）" % (len(tr), len(u), dyn),
             "- 回归套件：QUICK %d + FULL %d = %d" % (len(q), len(f), len(q) + len(f)),
             "- 平台适配器：%d（%s）" % (len(pl), " / ".join(pl)),
             "- 配置顶层常量：%d" % len(cfg), "",
             "## 分布式协议", "",
             "- PROTO：`%s`" % (proto or "?"),
             "- 消息 kind：%s" % ", ".join("`%s`" % k for k in kinds), "",
             "## 平台键", ""]
    lines += ["- `%s`" % x for x in pl]
    lines += ["", "## 回归套件（QUICK）", ""]
    lines += ["- `%s`" % x for x in q]
    lines += ["", "## 回归套件（FULL）", ""]
    lines += ["- `%s`" % x for x in f]
    return "\n".join(lines) + "\n"


def api_md():
    lines = ["# XLLY HTTP API（自动生成）", "",
             "> 由 `scripts/gen_ai_docs.py --write` 生成；方法按 server/app.py 的 do_GET/do_POST 分区推断。", "",
             "| 方法 | 路径 | 类型 | 源行 |", "|---|---|---|---|"]
    for m, p, k, ln in routes():
        lines.append("| %s | `%s` | %s | %d |" % (m, p, k, ln))
    lines += ["", "## 鉴权与暴露面", "",
              "- 回环客户端默认放行；非回环默认只允许 `/v1/agents/lang/*`。",
              "- 配了服务端 token 时，API 需要 `X-XLLY-Token` 或 `Authorization: Bearer`"
              "（`?token=` 查询参数通道已于 2026-10-23 D4.4 删除）。",
              "- 静态页/`/health` 免 token；跨源 CORS 默认不发头，需显式白名单。"]
    return "\n".join(lines) + "\n"


def tools_md():
    _rows, uniq = tools()
    deco = {name for name, _ in _rows}
    dyn = len(uniq) - len(deco)
    by = {}
    for name, rel in uniq.items():
        by.setdefault(rel, []).append(name)
    lines = ["# 工具清单（自动生成）", "",
             "> 唯一工具名 %d；口径：`@tool(...)` 装饰器 %d + helper 动态注册 %d，"
             "与运行时 `TOOL_MAP` 实测一致（详见 `docs/ai/TOOLS.md`）。"
             % (len(uniq), len(deco), dyn), ""]
    for rel in sorted(by):
        lines += ["## `%s`" % rel] + ["- `%s`" % n for n in sorted(by[rel])] + [""]
    return "\n".join(lines) + "\n"


GENERATED = {
    "docs/ai/FACTS.md": facts_md,
    "docs/ai/API.md": api_md,
    "docs/reference/TOOLS-INVENTORY.md": tools_md,
}


def main(argv=None):
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--write", action="store_true")
    g.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    bad = []
    for rel, fn in GENERATED.items():
        path = ROOT / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        new = fn()
        if args.write:
            path.write_text(new, encoding="utf-8", newline="\n")
            print("wrote", rel)
        else:
            if not path.exists():
                bad.append("missing " + rel)
            elif path.read_text(encoding="utf-8", errors="replace") != new:
                bad.append("drift " + rel)
    if bad:
        print("[!!] AI 文档事实表漂移：")
        for b in bad:
            print("  " + b)
        return 1
    print("[ok] AI 文档事实表与代码一致")
    return 0


if __name__ == "__main__":
    sys.exit(main())