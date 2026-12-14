# -*- coding: utf-8 -*-
"""工具 schema ↔ 实现签名 漂移审计。

为什么查这个：发给模型的工具表来自 `@tool(...)` 声明的 schema，而**真正执行**的是
注册进来的函数。两边一旦漂移，坏法有两种，都在运行时才露：

  A) **schema 声明了、函数没有** → 模型按 schema 传参 → `TypeError: unexpected keyword`
     被 registry 兜成「[工具异常]」，用户只看到一句模糊错误；
  B) **函数有必填参数、schema 没说 required** → 模型不知道要传 → 运行时缺参失败；
  C) 函数有可选参数、schema 里没有 → 模型**永远传不了**它（能力被藏起来）。

用 `inspect.signature` 取真实签名（比静态解析准），逐条对账。
有 `**kwargs` 的工具在 A 类上豁免（它本来就吸收任意参数），但 C 类照报。

用法：python scripts/tool_schema_audit.py [--json]
"""
import inspect
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def scan():
    sys.path.insert(0, ROOT)
    from xlly_harness.tools import registry as REG
    try:
        from xlly_harness.tools import load_builtin
        load_builtin()
    except Exception as e:                                      # noqa: BLE001
        return {"error": "内置工具加载失败：%s" % e}
    schemas = {}
    for item in REG.TOOLS:
        f = item.get("function") if isinstance(item, dict) else None
        if isinstance(f, dict) and f.get("name"):
            schemas[f["name"]] = f
    out = {"A_schema_only": [], "B_missing_required": [], "C_undeclared": [],
           "checked": 0, "no_schema": [], "flexible": [], "sig_failed": []}
    for name, fn in sorted(REG.TOOL_MAP.items()):
        schema = schemas.get(name)
        if not schema:
            out["no_schema"].append(name)
            continue
        try:
            sig = inspect.signature(fn)
        except (TypeError, ValueError) as _e_sig:
            # [2026-10-16 修·不许静默跳过] 读不到签名就**记账**：以前是 `continue`，
            # 这个工具会从"对账过的数量"里消失而无人知晓（审计本身也会说谎）。
            out["sig_failed"].append({"name": name, "why": str(_e_sig)[:80]})
            continue
        out["checked"] += 1
        ps = list(sig.parameters.values())
        has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in ps)
        named = {p.name for p in ps if p.kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD,
                                                 inspect.Parameter.KEYWORD_ONLY)}
        no_default = {p.name for p in ps if p.name in named
                      and p.default is inspect.Parameter.empty}
        par = (schema.get("parameters") or {})
        props = set((par.get("properties") or {}).keys())
        req = set(par.get("required") or [])
        item = {"name": name, "file": getattr(fn, "__module__", "")}
        if has_var_kw:
            # [2026-10-16 修·假阳性] `(**kw)` 的工具**吸收任意关键字参数**：
            # 既不可能"声明了函数没有"，也谈不上"函数有却没声明"。
            # 第一版没排除它们，于是 dialogs / uia 那批 `(**kw)` 被全报成
            # 「schema 说必填、函数没这个参数」（5 个假阳性）。
            out["flexible"].append(item["name"])
            continue
        unknown = sorted(props - named)
        if unknown:
            out["A_schema_only"].append(dict(item, params=unknown))
        miss = sorted(req - named)
        if miss:
            out["B_missing_required"].append(dict(item, required=miss))
        undecl = sorted(named - props)
        if undecl:
            out["C_undeclared"].append(dict(item, params=undecl))
    return out


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    r = scan()
    if "--json" in argv:
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return 0
    if r.get("error"):
        print("[!!] %s" % r["error"])
        return 1
    print("对账了 %d 个有 schema 的工具（另有 %d 个没 schema、%d 个带 **kwargs）"
          % (r["checked"], len(r["no_schema"]), len(r["flexible"])))
    for key, title in (
            ("A_schema_only", "A) schema 声明了、函数没有（模型一传就 TypeError）"),
            ("B_missing_required", "B) schema 说必填、函数没这个参数"),
            ("C_undeclared", "C) 函数有、schema 没声明（模型传不了）")):
        print("\n=== %s：%d 个 ===" % (title, len(r[key])))
        for x in r[key]:
            extra = x.get("params") or x.get("required") or []
            print("   %-28s %s  %s" % (x["name"], x["file"], extra))
    return 0


if __name__ == "__main__":
    sys.exit(main())
