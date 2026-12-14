# -*- coding: utf-8 -*-
"""三界面 ↔ /v1 契约：UI/CLI 层不得绕过 client 直连 HTTP。

[2026-10-22 · 路线图 0.35「/v1 契约收口」]
`tui_loop.py` / `slash_commands.py` / `repl.py` / `session_loop.py` / `banner.py`
里曾经散布 ~40 处 `client._req("GET", "/v1/...")`：路由字符串长在 UI 层，
改路由要全局搜，也钉不住「三界面走同一条通路」。现在全部提升为
`XllyClient` 公共方法，这个测试守住三条：

  1. 活跃 UI/CLI 代码里不再出现 `._req(` 调用；
  2. 不再出现 `"/v1/..."` 字符串常量（docstring 除外）；
  3. UI 用到的每个 `self.client.<方法>` / `client.<方法>` 都真的存在于
     `XllyClient`（防止调用只存在于注释里的方法）。

刻意排除：`client/` 自身（就是传输层）、`server/`、`tools/`、`agents_lang/`，
以及 legacy 界面（`tui_native2.py` / `tui_advanced.py` / `tui_textual/`，
路线图里标注 legacy 后移除）。

运行：python tests/tui_client_contract_test.py
"""
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from xlly_harness.client.api import XllyClient  # noqa: E402

CLI_DIR = ROOT / "xlly_harness" / "cli"
LEGACY = {"tui_native2.py", "tui_advanced.py"}
LEGACY_PREFIX = ("tui_textual/",)

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def active_ui_files():
    out = []
    for p in CLI_DIR.rglob("*.py"):
        if "__pycache__" in p.parts:
            continue
        rel = p.relative_to(CLI_DIR).as_posix()
        if rel in LEGACY or rel.startswith(LEGACY_PREFIX):
            continue
        out.append(p)
    return sorted(out)


def legacy_ui_files():
    out = []
    for p in CLI_DIR.rglob("*.py"):
        if "__pycache__" in p.parts:
            continue
        rel = p.relative_to(CLI_DIR).as_posix()
        if rel in LEGACY or rel.startswith(LEGACY_PREFIX):
            out.append(p)
    return sorted(out)


def _doc_nodes(tree):
    """收集 docstring 对应的 AST 常量节点（按 id 比较，避免 cleandoc 造成不等）。"""
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.FunctionDef,
                          ast.AsyncFunctionDef, ast.ClassDef)) and n.body:
            first = n.body[0]
            if (isinstance(first, ast.Expr)
                    and isinstance(first.value, ast.Constant)
                    and isinstance(first.value.value, str)):
                out.add(id(first.value))
    return out


def _scan(path):
    src = path.read_text(encoding="utf-8-sig")
    tree = ast.parse(src)
    docs = _doc_nodes(tree)
    bad_req, bad_v1, attrs = [], [], set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
            if n.func.attr == "_req":
                bad_req.append(n.lineno)
        if (isinstance(n, ast.Constant) and isinstance(n.value, str)
                and "/v1/" in n.value and id(n) not in docs):
            bad_v1.append((n.lineno, n.value[:60]))
        # 形如 self.client.<m>() / client.<m>()
        if (isinstance(n, ast.Attribute) and n.attr
                and isinstance(n.value, ast.Attribute)
                and n.value.attr == "client"):
            attrs.add(n.attr)
        if (isinstance(n, ast.Attribute) and n.attr
                and isinstance(n.value, ast.Name)
                and n.value.id == "client"):
            attrs.add(n.attr)
    return bad_req, bad_v1, attrs


def main():
    files = active_ui_files()
    check("找到活跃 UI/CLI 文件", len(files) >= 6, len(files))

    print("\n[T1] 活跃 UI/CLI 不再直连 HTTP")
    all_req, all_v1, all_attrs = [], [], {}
    for p in files:
        bad_req, bad_v1, attrs = _scan(p)
        rel = p.relative_to(CLI_DIR).as_posix()
        all_req += ["%s:%d" % (rel, ln) for ln in bad_req]
        all_v1 += ["%s:%d %r" % (rel, ln, v) for ln, v in bad_v1]
        all_attrs[rel] = attrs
    check("无 client._req 调用", not all_req, all_req[:5])
    check("无 /v1 路由字符串", not all_v1, all_v1[:5])

    print("\n[T2] 用到的 client 方法都是公共 API")
    missing = []
    for rel, attrs in all_attrs.items():
        for a in sorted(attrs):
            if not hasattr(XllyClient, a):
                missing.append("%s:%s" % (rel, a))
    check("client.<方法> 全部存在于 XllyClient", not missing, missing[:8])

    print("\n[T3] 收口涉及的公共方法存在且可调用")
    for name in ("mode_start", "mode_stop", "mode_resume", "mode_status",
                 "mode_job", "plan_pending", "models", "workspaces",
                 "workspace_switch", "workspace_browse", "workspace_create",
                 "workspace_set_cwd", "workspace_delete", "workspace_memory",
                 "sessions_of", "agents_roster", "activity", "chat_ask_pending",
                 "config_reload", "logs", "logs_stats", "logs_set_level",
                 "logs_clear", "health_report", "health_fix", "vault_status",
                 "vault_unlock", "vault_save"):
        check("XllyClient.%s" % name, callable(getattr(XllyClient, name, None)))

    print("\n[T4] legacy 界面（路线图允许暂留，标注待移除）")
    lg = legacy_ui_files()
    print("  legacy 文件 %d 个：%s" % (len(lg), [p.name for p in lg]))
    check("legacy 清单可见", True, "")

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("三界面 ↔ /v1 契约测试全部通过（%d 个文件）" % len(files))
    return 0


if __name__ == "__main__":
    sys.exit(main())
