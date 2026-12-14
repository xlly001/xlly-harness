# -*- coding: utf-8 -*-
"""[R137.1 / T728–T731] 「给定 commit → D2 值」可重跑脚本。

为什么需要它
------------
2026-11-10 那轮争论「D2 从 32 涨到 39，7 条落在哪个文件」时，结论是靠
手工导出旧提交的文件树、再用新旧两版扫描器各跑一遍才拿到的。同一件事
下一次必须能一条命令重放，否则「基线到底准不准」永远只能靠人肉考古。

用法::

    python scripts/d2_at_commit.py                 # 默认四个校准点
    python scripts/d2_at_commit.py HEAD 4b05bb1    # 指定任意 revision
    python scripts/d2_at_commit.py --json          # 机器可读

默认四点为什么是这四个
----------------------
`4b05bb1`  文件树误删事故之前最后一个**完整**树（D2 的可用锚点）
`8c9f512`  恢复提交之一（事故后第一次回到完整树）
`fdbd763`  2026-11-03 那次把 `ORPHAN_D2` 记为 32 的校准提交
`HEAD`     当前提交

**历史回放的前提**：任何 commit 的 D2 值只有在**那个 commit 的文件树是
完整的**时候才可比。`9936167` / `a7eee3d` 的树只剩 `tests` + `xlly_harness`，
对它们跑任何静态审计都会得到塌缩的数字 —— 见 `spec.md` R137.1 的
「树误删事故」条目。

口径
----
判据只用 `scripts/orphan_audit.py::scan()`，且**用被扫那棵树自带的扫描器**——
数据与执行体必须同源，否则「扫 HEAD 的树、跑工作树的脚本」会得出随别人改
扫描器而漂移的读数（实测同一棵树 347 / 115 / 120）。

基线取自哪棵树
--------------
`ORPHAN_D2` **故意仍读工作树的** `scripts/audit_baselines.py`：它不是「从代码
算出来的量」，而是**人工登记值**（单一事实源）。每个历史提交树里那份副本记录的
是**当时的**登记值——`fdbd763` 的树写的是 32，之后的树写别的。若改成「读被扫
那棵树自己的基线」，`6d649d4b` 与 `HEAD` 会各自减掉**不同的数**，两行的
「相对基线」就不再可比：那是把混源从扫描器搬到基线，问题只会更隐蔽。

所以本脚本的列分工是固定的：

- **D2 条数与具名清单**：取自**被扫那棵树**（扫描器与数据同源）；
- **delta 列**：一律相对**当前工作树这一份**登记值，含义是「现在怎么记账」，
  不是「当时怎么记账」。

`6d649d4b` 那组比对因此不受影响：否证「81/61 差各 1」用的证据是**条数与具名
集合逐条相同、差异集为空**，delta 列没有参与。

为了让「工作树那份可能正被人改成半截」这件事**可见**而不是靠记性，`main()` 会
打印基线文件的**路径 + sha256 前 12 位 + 与 HEAD 是否一致**；`--json` 里对应
`baseline_source`。

脚本只读 Git 对象（`git archive`），不 checkout、不改索引、不动工作树。
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

#: 默认校准点（顺序即输出顺序）。见模块 docstring 的「默认四点」。
DEFAULT_POINTS = ("4b05bb1", "8c9f512", "fdbd763", "HEAD")

#: 审计需要的最小目录集；不导全仓，避免 docs/ 里非 UTF-8 文件名干扰解包。
TREE_PATHS = ("xlly_harness", "tests", "demos", "scripts", "ops")


def _import_baselines():
    """把 `scripts/` 放进 sys.path 后导入基线事实源。

    这里**不**导入工作树的 `orphan_audit`：那份可能正被别人改到半截，导入它会让
    本脚本在无关的时间点崩掉；扫描器按需从被扫的提交树里加载（见
    `_load_audit_from_tree`）。
    """
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import audit_baselines
    return audit_baselines


def _load_audit_from_tree(tree_dir, rev):
    """从**该提交自己的树**里加载扫描器。

    [2026-11-10 修·执行体同源] 原来 `d2_at()` 用的是 `import orphan_audit` ——
    工作树那份。于是「扫的是 HEAD 的树、跑的却是工作树的脚本」，两套执行体。
    切片05 正在改写 `scripts/orphan_audit.py` 时，同一个 rev 连续三次读出
    347 / 115 / 120：数字看着像"数据不稳定"，其实是**执行体在变**。
    现在扫描器与数据同源：从导出树的 `scripts/` 里按文件路径加载，工作树怎么改
    都不影响已提交 rev 的读数。
    """
    scripts = os.path.join(tree_dir, "scripts")
    path = os.path.join(scripts, "orphan_audit.py")
    if not os.path.isfile(path):
        return None, "该提交树里没有 scripts/orphan_audit.py"
    saved = list(sys.path)
    sys.path.insert(0, scripts)          # 让树里的同目录依赖（如 audit_baselines）可导入
    try:
        modname = "xlly_orphan_audit_at_" + re.sub(r"[^0-9A-Za-z]", "_", str(rev))
        spec = importlib.util.spec_from_file_location(modname, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[modname] = mod
        spec.loader.exec_module(mod)
        return mod, ""
    except Exception as exc:                                    # noqa: BLE001
        return None, "加载该提交的扫描器失败：%s" % (exc,)
    finally:
        sys.path[:] = saved


def export_tree(rev, dest):
    """把 `rev` 的相关目录导出成 zip 并解到 `dest`；返回是否成功。"""
    zip_path = dest + ".zip"
    cmd = ["git", "archive", "--format=zip", "-o", zip_path, rev] + list(TREE_PATHS)
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    if proc.returncode != 0 or not os.path.isfile(zip_path):
        return False, (proc.stderr or "").strip()[-200:]
    os.makedirs(dest, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf:
        zf.extractall(dest)
    return True, ""


def d2_at(rev, audit=None):
    """导出 `rev` 的树，用**该树自带的扫描器**扫描，返回 `(D2 条数, 符号清单, 错误)`。

    `audit` 参数只为兼容旧调用方而保留（传 None 即按提交树加载）；传进来也**不用**它，
    否则又回到"数据与执行体不同源"的老路。
    """
    tmp = tempfile.mkdtemp(prefix="xlly-d2-")
    try:
        ok, err = export_tree(rev, tmp)
        if not ok:
            return None, [], err or "git archive 失败（revision 不存在或缺目录）"
        scanner, load_err = _load_audit_from_tree(tmp, rev)
        if scanner is None:
            return None, [], load_err
        result = scanner.scan(tmp)
        items = [{"name": x["name"], "file": x.get("file", "?"),
                  "line": x.get("line", "?")} for x in result["D2"]]
        return len(items), items, ""
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _baseline_source(mod):
    """`ORPHAN_D2` 到底读的是哪一份文件：路径 + sha256 + 与 HEAD 是否一致。

    [2026-11-10 补·基线来源可核验] 扫描器已同源，但基线仍读工作树。为了让
    「工作树那份可能正被人改成半截」变成**读数**而不是注释里的一句承诺，
    这里把来源三件事一次打印出来，读的人不必信任 docstring。
    """
    path = os.path.abspath(getattr(mod, "__file__", "") or "")
    info = {"path": path, "sha256": "", "same_as_head": None, "note": ""}
    try:
        with open(path, "rb") as fh:
            info["sha256"] = hashlib.sha256(fh.read()).hexdigest()[:12]
    except OSError as exc:                                      # noqa: BLE001
        info["note"] = "读不到基线文件：%s" % (exc,)
        return info
    rel = os.path.relpath(path, ROOT).replace(os.sep, "/")
    proc = subprocess.run(["git", "diff", "--quiet", "HEAD", "--", rel], cwd=ROOT)
    if proc.returncode == 0:
        info["same_as_head"] = True
    elif proc.returncode == 1:
        info["same_as_head"] = False
        info["note"] = "工作树这份与 HEAD 不同：有人正在改基线，delta 列按工作树这份算"
    else:
        info["note"] = "git diff rc=%s，无法判定与 HEAD 是否一致" % (proc.returncode,)
    return info


def main(argv=None):
    parser = argparse.ArgumentParser(description="给定 commit 重放 D2 实测值")
    parser.add_argument("revs", nargs="*", default=list(DEFAULT_POINTS),
                        help="要重放的 revision（默认四个校准点）")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--names", action="store_true", help="附 D2 符号清单")
    args = parser.parse_args(argv)

    baselines = _import_baselines()
    baseline = baselines.ORPHAN_D2
    src = _baseline_source(baselines)
    rows = []
    for rev in (args.revs or list(DEFAULT_POINTS)):
        count, items, err = d2_at(rev)
        rows.append({"rev": rev, "d2": count, "baseline": baseline,
                     "delta": (count - baseline) if count is not None else None,
                     "error": err, "items": items if args.names else []})

    if args.json:
        print(json.dumps({"baseline": baseline, "baseline_source": src, "rows": rows},
                         ensure_ascii=False, indent=2))
        return 0 if all(r["d2"] is not None for r in rows) else 2

    print("基线 ORPHAN_D2 = %d  来源 %s  sha256:%s  与 HEAD %s" % (
        baseline, src["path"], src["sha256"] or "?",
        "一致" if src["same_as_head"] is True
        else ("不同" if src["same_as_head"] is False else "无法判定")))
    if src["note"]:
        print("  [注] " + src["note"])
    for row in rows:
        if row["d2"] is None:
            print("  %-9s  无法重放：%s" % (row["rev"], row["error"]))
            continue
        print("  %-9s  D2 = %2d   相对基线 %+d" % (row["rev"], row["d2"], row["delta"]))
        for item in row["items"]:
            print("      - %-22s %s:%s" % (item["name"], item["file"], item["line"]))
    return 0 if all(r["d2"] is not None for r in rows) else 2


if __name__ == "__main__":
    sys.exit(main())
