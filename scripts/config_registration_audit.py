# -*- coding: utf-8 -*-
"""配置**登记**对账：apply() 会读的键，DEFAULTS 里登记了吗？

来历（第 24 轮）：工具 schema 按需加载那四件套（`tool_schema_lean*`）——
`config.py` 定义了常量、`apply()` 也从 **agent 段**读它们，看起来一切正常；
但 **`config_loader.DEFAULTS` 没登记、设置界面也没有** → 用户只能手改 config.toml，
那个"开了省 67% schema 字符"的开关等于**打不开**。

本脚本把这一类做成**可执行的对账**：
  ① 解析 `config.py` 的 `apply()` 与全部 `_apply_*` 辅助函数（2026-10-27 拆分后
     apply 只做分发，真正的段读取在辅助函数里）；
  ② 段变量（`a = cfg.get("agent")` 这种；辅助函数的 `a` 参数按调用点回推）→ 段名；
  ③ 每个 `大写常量 = … 段变量.get("键")` 的赋值 → (常量, 段, 键)；
  ④ 看 (段, 键) 是否在 `config_loader.DEFAULTS` 里 → 不在就是"没登记"。

两种后果要分清：
  · **没登记 + 界面也没有** → 用户只能手改 config.toml（真正的"打不开"）；
  · **没登记** → 至少 `preset_audit_test` 的「界面暴露的键必须在 DEFAULTS 里」能兜住
    （所以只要界面暴露了，就一定登记过；反过来，登不登记主要靠界面是否暴露来判断）。

用法：python scripts/config_registration_audit.py [--json]
"""
import ast
import io
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _apply_fns(src):
    """apply() 与全部 _apply_* 辅助函数（apply 拆分后真正的段读取在辅助函数里）。"""
    tree = ast.parse(src)
    return [n for n in tree.body if isinstance(n, ast.FunctionDef)
            and (n.name == "apply" or n.name.startswith("_apply_"))]


def _fn_params(fn):
    args = [a.arg for a in (fn.args.posonlyargs or []) + fn.args.args]
    return args


def scan(root=ROOT):
    cfg_path = os.path.join(root, "xlly_harness", "config.py")
    src = io.open(cfg_path, encoding="utf-8-sig", errors="replace").read()
    fns = _apply_fns(src)
    if not fns:
        return {"error": "config.py 里找不到 apply()/_apply_*()"}
    fnames = {f.name: f for f in fns}

    # ① 段变量：`a = cfg.get("agent") or {}` / `a = (cfg.get("agent") or {})`
    var2sec = {}
    for fn in fns:
        for node in ast.walk(fn):
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                seg = ast.get_source_segment(src, node.value) or ""
                m = re.match(r'\(?\s*cfg\.get\(\s*"([a-z0-9_]+)"', seg.strip())
                if m:
                    var2sec[node.targets[0].id] = m.group(1)

    # ①b 辅助函数的段参数：按调用点 `_apply_xxx(cfg, a)` 里的 a 回推段名
    fn_param_sec = {}
    for fn in fns:
        for node in ast.walk(fn):
            if not (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id in fnames):
                continue
            callee = fnames[node.func.id]
            params = _fn_params(callee)
            for i, arg in enumerate(node.args):
                if i == 0 or i >= len(params):
                    continue          # 跳过 cfg 本身
                if isinstance(arg, ast.Name) and arg.id in var2sec:
                    fn_param_sec.setdefault((callee.name, params[i]),
                                            var2sec[arg.id])

    def _sec_of(fn, var):
        return var2sec.get(var) or fn_param_sec.get((fn.name, var))

    # ② 常量赋值里的 (段变量, 键)
    pairs = []
    for fn in fns:
        for node in ast.walk(fn):
            if not (isinstance(node, ast.Assign)
                    and isinstance(node.targets[0], ast.Name)):
                continue
            const = node.targets[0].id
            if not (const.isupper() and len(const) > 2):
                continue
            seg = ast.get_source_segment(src, node.value) or ""
            for var, key in re.findall(r'(\w+)\.get\(\s*"([a-z0-9_]+)"', seg):
                sec = _sec_of(fn, var)
                if not sec:
                    # 链式 `cfg.get("agent", {}).get("key")`
                    m2 = re.search(r'cfg\.get\(\s*"([a-z0-9_]+)"[^)]*\)\.get\('
                                   r'\s*"([a-z0-9_]+)"', seg)
                    if m2 and m2.group(2) == key:
                        sec = m2.group(1)
                if sec:
                    pairs.append({"const": const, "section": sec, "key": key,
                                  "line": node.lineno})
            # 形如 a["key"]
            for var, key in re.findall(r'(\w+)\[\s*"([a-z0-9_]+)"\s*\]', seg):
                sec = _sec_of(fn, var)
                if sec:
                    pairs.append({"const": const, "section": sec, "key": key,
                                  "line": node.lineno})

    # ③ 对账 DEFAULTS
    sys.path.insert(0, root)
    from xlly_harness import config_loader as CL
    missing, ok = [], []
    seen = set()
    for p in pairs:
        sig = (p["section"], p["key"])
        if sig in seen:
            continue
        seen.add(sig)
        if p["key"] in (CL.DEFAULTS.get(p["section"]) or {}):
            ok.append(p)
        else:
            missing.append(p)
    return {"pairs": len(seen), "ok": ok, "missing": missing, "funcs": sorted(fnames)}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    r = scan()
    if "--json" in argv:
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return 0
    if r.get("error"):
        print("[!!] %s" % r["error"])
        return 1
    print("apply() 从配置段读的 (段,键) 共 %d 个（扫描函数 %d 个）；"
          "已登记 %d，**未登记 %d**"
          % (r["pairs"], len(r.get("funcs") or []), len(r["ok"]),
             len(r["missing"])))
    if r["missing"]:
        print("\n=== 未登记：这些键在 DEFAULTS 里没有 → 只能手改 config.toml ===")
        for x in r["missing"]:
            print("   %-30s <- %s.%s  (config.py:%d)"
                  % (x["const"], x["section"], x["key"], x["line"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
