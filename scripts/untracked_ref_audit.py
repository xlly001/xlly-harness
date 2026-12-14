# -*- coding: utf-8 -*-
"""「被引用但未入库」审计（只读，不接门禁）。

由来：`tui_layout.py:167` 曾 `from .tui_render_bind import split_columns`，
而 `tui_render_bind.py` **从未入库** —— 工作树能跑、干净 clone 启动即 ImportError。
这类缺陷不会让任何测试变红（测试跑在有文件的机器上），只能靠"问 git"发现。

判据
----
1. 扫全仓 `.py` 的 import：
   · `from .X import ...` / `from ..pkg.X import ...`（按文件所在包解析层级）
   · `from xlly_harness.… import ...`
   · `import xlly_harness.…`
2. 把目标模块映射到候选文件：`pkg/a/b.py` 或 `pkg/a/b/__init__.py`；
   **只报文件在磁盘上真的存在**的目标（不存在的是"模块名写错"，不是本判据）。
3. 问 git：该路径是否在 **HEAD** 的跟踪清单里（`git ls-tree -r HEAD`）。
   不在 = 干净 clone 必炸；与"是否已 `git add`"无关。

用法
----
    python scripts/untracked_ref_audit.py            # 人看
    python scripts/untracked_ref_audit.py --json     # 机器读

历史回放（[2026-11-10] 加）
--------------------------
"首跑 0 命中"不构成验证：修完之后再跑当然是 0。要证明检测器真的能抓到，
必须把它放回**目标文件尚未入库**的时点跑：

    git archive --format=zip <rev> -o tree.zip      # 导出回放树
    # 解压后：
    python scripts/untracked_ref_audit.py --root <解压目录> \
        --repo <本仓库> --rev <rev>

  · `--root` 扫描哪棵树（默认脚本上两级）；
  · `--repo` 向谁问 git 跟踪清单（默认同 `--root`）；
  · `--rev`  以哪个提交的跟踪清单为准（默认 HEAD）。
  三者分开，才能表达"磁盘上有文件、但那个提交里没有"这一真实历史状态。

退出码：0 = 没有发现；1 = 有发现（方便手工复跑时一眼看出）。
"""
import argparse
import ast
import io
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(ROOT, "xlly_harness")
SCAN_DIRS = ("xlly_harness", "tests", "scripts", "demos", "ops")
SKIP_DIRS = {"__pycache__", "_attic", "attic", ".git", "node_modules",
             "runtime", "data"}


def _iter_py(base):
    for dp, dn, fn in os.walk(base):
        dn[:] = sorted(d for d in dn if d not in SKIP_DIRS)
        for f in sorted(fn):
            if f.endswith(".py"):
                yield os.path.join(dp, f)


def _rel(path, root=ROOT):
    return os.path.relpath(path, root).replace(os.sep, "/")


def _tracked(repo=ROOT, rev="HEAD"):
    p = subprocess.run(["git", "ls-tree", "-r", "--name-only", rev],
                       cwd=repo, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if p.returncode != 0:
        raise SystemExit("[!!] git ls-tree %s 失败：%s"
                         % (rev, (p.stderr or "")[-200:]))
    return {ln.strip() for ln in (p.stdout or "").splitlines() if ln.strip()}


def _mod_parts(rel):
    """文件 → (模块点号, 是否 __init__)。"""
    if not rel.endswith(".py"):
        return None, False
    mod = rel[:-3].replace("/", ".")
    if mod.endswith(".__init__"):
        return mod[:-len(".__init__")], True
    return mod, False


def _resolve(dotted, root=ROOT):
    """点号模块 → 磁盘上的候选文件（存在才返回）。"""
    base = os.path.join(root, *dotted.split("."))
    for cand in (base + ".py", os.path.join(base, "__init__.py")):
        if os.path.isfile(cand):
            return _rel(os.path.abspath(cand), root)
    return None


def _literal_module(lit, pkg_parts):
    """`importlib.import_module("…")` 的纯字面量 → 绝对模块名。

    相对字面量（`".foo"` / `"..bar"`）按调用者所在包解析；含变量拼接的
    （`"." + name`）不是字面量，调用方不会传进来。
    """
    if not lit.startswith("."):
        return lit
    lvl = len(lit) - len(lit.lstrip("."))
    rest = lit[lvl:]
    up = lvl - 1
    base_parts = pkg_parts[:len(pkg_parts) - up] if up else pkg_parts
    base = ".".join(base_parts)
    return "%s.%s" % (base, rest) if base and rest else (base or rest)


def scan(root=ROOT, repo=None, rev="HEAD"):
    tracked = _tracked(repo or root, rev)
    refs = {}          # 目标文件 -> [(引用点, 原文目标)]
    for d in SCAN_DIRS:
        base = os.path.join(root, d)
        if not os.path.isdir(base):
            continue
        for path in _iter_py(base):
            rel = _rel(path, root)
            try:
                tree = ast.parse(io.open(path, encoding="utf-8-sig",
                                        errors="replace").read())
            except SyntaxError:
                continue
            mod, is_init = _mod_parts(rel)
            pkg_parts = mod.split(".") if mod else []
            if not is_init and pkg_parts:
                pkg_parts = pkg_parts[:-1]
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    if node.level:
                        up = node.level - 1
                        base_parts = pkg_parts[:len(pkg_parts) - up] \
                            if up else pkg_parts
                        # [2026-11-10 fix] 这个局部变量原来叫 `root`：默认根时
                        # `_resolve` 用全局 ROOT，无害；加了 --root 参数后它会
                        # 遮蔽 scan(root=…)，让后面的 _resolve 拿点号模块名
                        # （如 "tests"）当文件系统根 → 永远 0 命中。改名 pkg_root。
                        pkg_root = ".".join(base_parts)
                        targets = [pkg_root]
                        if node.module:
                            targets = ["%s.%s" % (pkg_root, node.module)
                                       if pkg_root else node.module]
                        # `from . import X`：X 可能是子模块
                        for a in node.names:
                            if a.name != "*":
                                targets.append("%s.%s" % (targets[0], a.name)
                                               if targets[0] else a.name)
                    else:
                        if not (node.module or "").startswith("xlly_harness"):
                            continue
                        targets = [node.module]
                        for a in node.names:
                            if a.name != "*":
                                targets.append("%s.%s" % (node.module, a.name))
                    for t in targets:
                        if not t or not t.startswith("xlly_harness"):
                            continue
                        hit = _resolve(t, root)
                        if hit and hit not in tracked:
                            refs.setdefault(hit, []).append(
                                ("%s:%d" % (rel, node.lineno),
                                 "from %s%s import ..."
                                 % ("." * node.level, node.module or "")))
                elif isinstance(node, ast.Import):
                    for a in node.names:
                        if not a.name.startswith("xlly_harness"):
                            continue
                        hit = _resolve(a.name, root)
                        if hit and hit not in tracked:
                            refs.setdefault(hit, []).append(
                                ("%s:%d" % (rel, node.lineno),
                                 "import %s" % a.name))
                elif isinstance(node, ast.Call):
                    # [2026-11-10 加] 字符串形式的延迟导入：
                    # `importlib.import_module("xlly_harness.cli.foo")`。
                    # 只认**纯字面量**，`"." + name` 这种动态拼接不猜。
                    fn = node.func
                    fname = fn.id if isinstance(fn, ast.Name) else (
                        fn.attr if isinstance(fn, ast.Attribute) else "")
                    if fname != "import_module" or not node.args:
                        continue
                    a0 = node.args[0]
                    if not (isinstance(a0, ast.Constant)
                            and isinstance(a0.value, str)):
                        continue
                    t = _literal_module(a0.value, pkg_parts)
                    if not t or not t.startswith("xlly_harness"):
                        continue
                    hit = _resolve(t, root)
                    if hit and hit not in tracked:
                        refs.setdefault(hit, []).append(
                            ("%s:%d" % (rel, node.lineno),
                             "importlib.import_module(%r)" % a0.value))
    return {k: v for k, v in sorted(refs.items())}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--root", default=ROOT,
                    help="扫描哪棵树（默认脚本上两级）")
    ap.add_argument("--repo", default=None,
                    help="向谁问 git 跟踪清单（默认同 --root）")
    ap.add_argument("--rev", default="HEAD",
                    help="以哪个提交的跟踪清单为准（默认 HEAD）")
    args = ap.parse_args(argv)
    root = os.path.abspath(args.root)
    found = scan(root=root, repo=args.repo or root, rev=args.rev)
    if args.json:
        print(json.dumps(found, ensure_ascii=False, indent=2))
    else:
        total = sum(len(v) for v in found.values())
        print("[*] 被引用但未入库：%d 个目标 / %d 个引用点"
              "（root=%s，tracked=%s）" % (len(found), total, root, args.rev))
        for target, uses in found.items():
            print("  [!!] %s  （磁盘存在，但不在 %s 的跟踪清单）"
                  % (target, args.rev))
            for where, how in uses:
                print("         <- %s   %s" % (where, how))
        if not found:
            print("  [ok] 没有「被引用但未入库」的目标")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
