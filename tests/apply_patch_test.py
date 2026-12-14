# -*- coding: utf-8 -*-
"""apply_patch 精确编辑工具（2026-11-03 能力开发）回归。

承诺（对模型可见的语义）
------------------------
· 标准 unified diff，可多文件、多 hunk、新建/删除；
· 严格语境匹配：任一 hunk 不匹配 → 整份拒绝，**一个文件都不写**；
· 事务性：全部校验通过才落盘；落盘中途异常回滚已写文件；
· 路径安全：绝对路径 / `..` 越界拒绝；
· 换行风格保持（CRLF 文件写回仍 CRLF，末尾换行保持）；
· dry_run=true 只预览不动盘。

纯离线：临时目录里造文件与补丁。
"""
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-ap-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.tools import apply_patch as AP  # noqa: E402
from xlly_harness.tools import load_builtin  # noqa: E402
from xlly_harness.tools import registry as R  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _write(root, rel, text, newline=""):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline=newline) as f:
        f.write(text)
    return p


def _read(root, rel):
    with open(os.path.join(root, rel), "r", encoding="utf-8", newline="") as f:
        return f.read()


MODIFY = """--- a/src/a.py
+++ b/src/a.py
@@ -1,3 +1,4 @@
 line1
-old2
+new2
 line3
+line4
"""

CREATE = """--- /dev/null
+++ b/docs/new.md
@@ -0,0 +1,2 @@
+第一行
+第二行
"""

DELETE = """--- a/obsolete.txt
+++ /dev/null
@@ -1,2 +0,0 @@
-gone1
-gone2
"""


# ── 1. 正常修改（多行变化） ──────────────────────────
def t1_modify():
    print("[1] 修改：多行变化正确应用")
    root = tempfile.mkdtemp(prefix="ap-mod-")
    _write(root, "src/a.py", "line1\nold2\nline3\n")
    out = AP.apply_patch(MODIFY, root=root)
    check("成功输出", "[ok] 已应用" in out, out)
    got = _read(root, "src/a.py")
    check("内容正确", got == "line1\nnew2\nline3\nline4\n", repr(got))
    check("报告 +2/-1", "+2" in out and "-1" in out, out)


# ── 2. 多文件：修改 + 新建 + 删除，事务一起落盘 ───────
def t2_multi():
    print("[2] 多文件：修改 + 新建 + 删除")
    root = tempfile.mkdtemp(prefix="ap-multi-")
    _write(root, "src/a.py", "line1\nold2\nline3\n")
    _write(root, "obsolete.txt", "gone1\ngone2\n")
    out = AP.apply_patch(MODIFY + CREATE + DELETE, root=root)
    check("成功输出 3 个文件", "3 个文件" in out, out)
    check("修改生效", _read(root, "src/a.py") ==
          "line1\nnew2\nline3\nline4\n")
    check("新建生效", _read(root, "docs/new.md") == "第一行\n第二行\n",
          repr(_read(root, "docs/new.md")))
    check("删除生效", not os.path.exists(os.path.join(root, "obsolete.txt")))


# ── 3. dry_run 不动盘 ────────────────────────────────
def t3_dry():
    print("[3] dry_run：只预览，不动盘")
    root = tempfile.mkdtemp(prefix="ap-dry-")
    _write(root, "src/a.py", "line1\nold2\nline3\n")
    before = _read(root, "src/a.py")
    out = AP.apply_patch(MODIFY, dry_run=True, root=root)
    check("预览标记", "[预览]" in out and "未落盘" in out, out)
    check("内容未变", _read(root, "src/a.py") == before)
    check("列出将改文件", "src/a.py" in out, out)


# ── 4. 语境不匹配：整份拒绝、不写任何文件 ─────────────
def t4_context_mismatch():
    print("[4] 语境不匹配：整份拒绝 + 一个文件都不写")
    root = tempfile.mkdtemp(prefix="ap-bad-")
    _write(root, "src/a.py", "line1\nDIFFERENT\nline3\n")
    good_file_before = _write(root, "b.txt", "keep\n")
    bad = MODIFY.replace("src/a.py", "src/a.py")  # 同补丁，但 a.py 语境不符
    try:
        AP.apply_patch(bad, root=root)
        check("应当拒绝", False)
    except AP.PatchError as e:
        check("报语境不匹配", "语境不匹配" in str(e), str(e))
        check("说明整份拒绝", "未写任何文件" in str(e), str(e))
    check("a.py 未改", _read(root, "src/a.py") == "line1\nDIFFERENT\nline3\n")
    check("b.txt 未动", _read(root, "b.txt") == "keep\n")


# ── 5. 多文件中第二个文件无效 → 第一个也不写（事务） ─
def t5_transaction():
    print("[5] 事务：第一份合法 + 第二份语境不符 → 两个都不写")
    root = tempfile.mkdtemp(prefix="ap-tx-")
    _write(root, "src/a.py", "line1\nold2\nline3\n")
    _write(root, "src/b.py", "totally\ndifferent\n")
    try:
        AP.apply_patch(MODIFY + MODIFY.replace("src/a.py", "src/b.py"),
                       root=root)
        check("应当拒绝", False)
    except AP.PatchError as e:
        check("拒绝（语境不匹配或位置越界）",
              ("语境不匹配" in str(e) or "位置越界" in str(e)), str(e))
    check("a.py 未被写（先校验后落盘）",
          _read(root, "src/a.py") == "line1\nold2\nline3\n")
    check("b.py 未改", _read(root, "src/b.py") == "totally\ndifferent\n")


# ── 6. 路径安全 ──────────────────────────────────────
def t6_paths():
    print("[6] 路径安全：绝对路径 / .. 越界拒绝")
    root = tempfile.mkdtemp(prefix="ap-path-")
    abs_patch = ("--- a/x\n+++ /tmp/x\n@@ -1 +1 @@\n-a\n+b\n")
    try:
        AP.apply_patch(abs_patch, root=root)
        check("绝对路径应拒绝", False)
    except AP.PatchError as e:
        check("拒绝绝对路径", "绝对路径" in str(e), str(e))
    trav = ("--- a/../escape.txt\n+++ b/../escape.txt\n"
            "@@ -1 +1 @@\n-a\n+b\n")
    try:
        AP.apply_patch(trav, root=root)
        check(".. 应拒绝", False)
    except AP.PatchError as e:
        check("拒绝越界", "越界" in str(e), str(e))


# ── 7. CRLF 保持 ─────────────────────────────────────
def t7_crlf():
    print("[7] 换行风格保持：CRLF 文件写回仍是 CRLF")
    root = tempfile.mkdtemp(prefix="ap-crlf-")
    _write(root, "win.txt", "alpha\r\nbeta\r\ngamma\r\n", newline="")
    patch = ("--- a/win.txt\n+++ b/win.txt\n@@ -1,3 +1,3 @@\n"
             " alpha\n-beta\n+beta2\n gamma\n")
    AP.apply_patch(patch, root=root)
    with open(os.path.join(root, "win.txt"), "rb") as f:
        raw = f.read()
    check("仍是 CRLF", raw == "alpha\r\nbeta2\r\ngamma\r\n".encode(), raw)


# ── 8. 工具注册 + 通过 registry.execute 调用 ─────────
def t8_tool():
    print("[8] 工具注册：apply_patch 可被 registry 调用（错误前缀可判定）")
    load_builtin()
    check("工具已注册", callable(R.TOOL_MAP.get("apply_patch")))
    root = tempfile.mkdtemp(prefix="ap-tool-")
    _write(root, "src/a.py", "line1\nold2\nline3\n")
    out = R.execute("apply_patch", {"patch": MODIFY, "root": root},
                    _trusted=True)
    check("执行成功", "[ok] 已应用" in out, out[:120])
    check("内容已改", _read(root, "src/a.py").startswith("line1\nnew2"))
    bad = R.execute("apply_patch", {"patch": "not a patch", "root": root},
                    _trusted=True)
    check("坏补丁返回错误前缀", bad.startswith("[错误]"), bad[:80])
    check("坏补丁被判失败", R.result_ok(bad) is False)


def main():
    print("[*] apply_patch 精确编辑（离线）")
    t1_modify()
    t2_multi()
    t3_dry()
    t4_context_mismatch()
    t5_transaction()
    t6_paths()
    t7_crlf()
    t8_tool()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("apply_patch 精确编辑测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
