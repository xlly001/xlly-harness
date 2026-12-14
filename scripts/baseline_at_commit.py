# -*- coding: utf-8 -*-
"""给定 commit → 各条审计基线的实测值（可重跑）。

为什么单独成篇
--------------
`d2_at_commit.py` 只重放 D2 一条。但 2026-11-03 那次校准里同时记了五个数
（D2 / 转调壳 / 未登记键 / 盘外持久路径 / ROOT_ENV_SETDEFAULT），后来四条各自
「看起来像」都来自恢复提交 —— **看起来像不是证据**。四条必须各自重放，
一条一套，不许共用 D2 的证据。

判据归属：用**那个 commit 自己的** `scripts/*.py` 扫它自己的树。
理由：跨版本「拿今天的尺量去年的树」会把口径漂移算进结果（实测 0.44 的
`orphan_audit --json` 还没有 `qualified` 桶）。该提交没有这条审计 → 记 `n/a`，
不猜、不替代。

用法：
    python scripts/baseline_at_commit.py                 # 默认四点
    python scripts/baseline_at_commit.py 4b05bb1 HEAD
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import audit_baselines as AB  # noqa: E402
from d2_at_commit import ROOT, export_tree  # noqa: E402

DEFAULT_POINTS = ("4b05bb1", "8c9f512", "fdbd763", "HEAD")
ENV = dict(os.environ, PYTHONIOENCODING="utf-8")


def _now():
    """本次测量的时点（与各提交自身时间区分开）。"""
    import datetime
    return datetime.datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%S%z")


def _git(*args):
    """读 git 的单行输出；取不到返回 None（不编）。"""
    try:
        return subprocess.check_output(["git", *args], cwd=ROOT,
                                       stderr=subprocess.DEVNULL
                                       ).decode("utf-8", "replace").strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def _commit_time(rev):
    """该提交的提交时间（对比的另一侧时点）。"""
    return _git("show", "-s", "--format=%cI", rev)


def _record_time():
    """记录值那一侧的时点：`audit_baselines.py` 最后一次变更的提交与时间。"""
    line = _git("log", "-1", "--format=%h %cI", "--",
                "scripts/audit_baselines.py")
    return line or None


def _record_side():
    """记录值一侧的**来路**：(上次提交, 工作树是否脏, 文件 mtime)。

    [2026-11-10 第六轮] 上一版只打印「@ <上次提交>」，但 `RECORD` 是从**工作树**
    import 的：只要文件有未提交修改，打印出来的提交号就不含这组数字 —— 时点看着
    有、其实张冠李戴，正是「缺一侧即未测」要防的。这里把「工作树是否脏 + 文件
    mtime」一并打出来，让对比两侧的来路都能核对。
    """
    import datetime
    lineage = _record_time()
    dirty = bool(_git("status", "--porcelain", "--",
                      "scripts/audit_baselines.py"))
    try:
        mtime = datetime.datetime.fromtimestamp(
            os.path.getmtime(os.path.join(ROOT, "scripts",
                                           "audit_baselines.py"))
        ).astimezone().strftime("%Y-%m-%dT%H:%M:%S%z")
    except OSError:
        mtime = "<取不到>"
    return lineage, dirty, mtime


def _run(tree, script, *args):
    """跑**该树自带**的审计脚本，返回 (rc, stdout, stderr)。"""
    path = os.path.join(tree, "scripts", script)
    if not os.path.isfile(path):
        return None, "", "该提交无 scripts/%s" % script
    proc = subprocess.run([sys.executable, path, *args], cwd=tree,
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=ENV)
    return proc.returncode, proc.stdout, proc.stderr


def _json(tree, script):
    rc, out, err = _run(tree, script, "--json")
    if rc is None:
        return None, err.strip()
    try:
        return json.loads(out), ""
    except ValueError:
        return None, (err or out).strip().splitlines()[-1][:160] if (err or out) else "无输出"


def measure(tree):
    """→ ({(指标): (值|None, 备注)}, 错误列表)。"""
    out, notes = {}, []
    d, why = _json(tree, "orphan_audit.py")
    if d is None:
        out["ORPHAN_D2"] = (None, why)
        out["ORPHAN_WRAPPERS"] = (None, why)
    else:
        out["ORPHAN_D2"] = (len(d.get("D2") or []), "")
        q = d.get("qualified") or {}
        out["ORPHAN_WRAPPERS"] = (
            (len(q.get("confirmed_wrappers") or []), "")
            if "confirmed_wrappers" in q else (None, "该提交 --json 无 qualified 桶"))
    d, why = _json(tree, "portable_path_audit.py")
    out["OUTSIDE_PATHS"] = ((d.get("count"), "") if d else (None, why))
    d, why = _json(tree, "config_registration_audit.py")
    out["CONFIG_UNREGISTERED"] = (
        (len(d.get("missing") or []), "") if d else (None, why))
    rc, so, se = _run(tree, "root_env_audit.py")
    m = re.search(r"ROOT_ENV_SETDEFAULT\]\s+HITS=(\d+)", so or "")
    out["ROOT_ENV_SETDEFAULT"] = (
        (int(m.group(1)), "") if m else
        (None, "该提交 root_env_audit.py 非现行输出格式"))
    return out, notes


RECORD = {
    "ORPHAN_D2": AB.ORPHAN_D2,
    "ORPHAN_WRAPPERS": AB.ORPHAN_WRAPPERS,
    "OUTSIDE_PATHS": AB.OUTSIDE_PATHS,
    "CONFIG_UNREGISTERED": AB.CONFIG_UNREGISTERED,
    "ROOT_ENV_SETDEFAULT": AB.ROOT_ENV_SETDEFAULT,
}


def main(argv):
    points = tuple(argv) or DEFAULT_POINTS
    results = {}
    for rev in points:
        tmp = tempfile.mkdtemp(prefix="xlly-base-")
        try:
            ok, err = export_tree(rev, tmp)
            if not ok:
                print("[!!] %s 导出失败：%s" % (rev, err))
                results[rev] = None
                continue
            vals, _ = measure(tmp)
            results[rev] = vals
            print("[ok] %s 已测" % rev)
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)

    print("\n基线记录值（scripts/audit_baselines.py）vs 各 commit 实测"
          "（每条用该 commit 自带的审计脚本扫自己的树）")
    record_at, record_dirty, record_mtime = _record_side()
    if record_dirty:
        print("[时点] 记录值一侧：**工作树（含未提交修改）**，文件 mtime %s；"
              "上次提交 %s" % (record_mtime, record_at or "<取不到=不可考>"))
    else:
        print("[时点] 记录值一侧：scripts/audit_baselines.py @ %s（工作树干净）"
              % (record_at or "<取不到=不可考>"))
    print("[时点] 本次测量：%s" % _now())
    for rev in points:
        print("[时点] %-8s commit @ %s" % (rev, _commit_time(rev) or "<取不到>"))
    if not record_at:
        print("[i] 记录侧时点不可考：下面的差值对比未成立（未测），只列实测值")
    head = "  %-22s %6s" % ("指标", "记录") + "".join(
        " %9s" % r for r in points)
    print(head)
    print("  " + "-" * (len(head) - 2))
    for key in ("ORPHAN_D2", "ORPHAN_WRAPPERS", "OUTSIDE_PATHS",
                "CONFIG_UNREGISTERED", "ROOT_ENV_SETDEFAULT"):
        cells = ""
        for rev in points:
            vals = results.get(rev)
            v = vals.get(key, (None, ""))[0] if vals else None
            cells += " %9s" % ("n/a" if v is None else v)
        print("  %-22s %6s%s" % (key, RECORD[key], cells))
    print("\n差 1 单列（记录值 − 各点实测）：")
    if not record_at:
        print("  未测：记录侧时点不可考，差值无意义")
    else:
        for key in ("ORPHAN_D2", "ORPHAN_WRAPPERS", "OUTSIDE_PATHS",
                    "CONFIG_UNREGISTERED", "ROOT_ENV_SETDEFAULT"):
            deltas = []
            for rev in points:
                vals = results.get(rev)
                v = vals.get(key, (None, ""))[0] if vals else None
                if v is not None:
                    deltas.append("%s %+d" % (rev, RECORD[key] - v))
            print("  %-22s %s" % (key, "  ".join(deltas) if deltas else "无可比点"))
    notes = []
    for rev in points:
        vals = results.get(rev) or {}
        for key, (v, why) in vals.items():
            if v is None and why:
                notes.append("%s %s: %s" % (rev, key, why))
    if notes:
        print("\n不可测项（不猜、不替代）：")
        for n in notes:
            print("  · " + n)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
