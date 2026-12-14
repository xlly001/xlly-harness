# -*- coding: utf-8 -*-
"""评测集分组报告：能力组 / 环境组分开报分 + 反例 + 能力基线（R136.86）。

用法（在 `xlly-harness` 根目录）：
    python scripts/eval_split_report.py                 # 全量：分组跑分 + 反例
    python scripts/eval_split_report.py --check-baseline # 只跑能力组并与基线比
    python scripts/eval_split_report.py --update-baseline # 用本次能力组读数刷新基线

反例（本脚本的核心验收）：
  在 `git archive HEAD` 导出的两份**隔离副本**里，只改一行工具登记
  （把 `search_files` 补进 `READONLY_TOOLS`），其余代码逐字节相同，
  分别跑**能力组**。两次数值必须相同——不同就说明分组没做到位。

不做的事：不改 `scripts/self_eval.py`、不改 `evals/gate.py` 判定口径、
不删用例、不降门槛、不 skip。纯标准库，零新依赖。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from evals import split as S  # noqa: E402

BASELINE_PATH = os.path.join(ROOT, "evals", "baseline",
                             "capability_baseline.json")
DEFAULT_OUT = os.path.join(os.path.dirname(ROOT), "2026-11-09",
                           "eval-split", "outputs")


def _git(args, cwd=None):
    return subprocess.run(["git"] + list(args), cwd=cwd or ROOT,
                          capture_output=True, text=True)


def _head_info():
    sha = (_git(["rev-parse", "--short", "HEAD"]).stdout or "").strip()
    dirty = bool((_git(["status", "--porcelain"]).stdout or "").strip())
    return {"head": sha, "dirty": dirty}


def _port_free(port, timeout=20.0):
    end = time.time() + timeout
    while time.time() < end:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.5)
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return True
        time.sleep(0.5)
    return False


def export_head(dest):
    """把 HEAD 导出到 dest（git archive -> zip -> 解包）。返回 dest。"""
    if os.path.isdir(dest):
        shutil.rmtree(dest, ignore_errors=True)
    os.makedirs(dest, exist_ok=True)
    zpath = dest.rstrip("\\/") + ".zip"
    p = _git(["archive", "--format=zip", "-o", zpath, "HEAD"])
    if p.returncode != 0:
        raise RuntimeError("git archive 失败：%s" % (p.stderr or "")[-300:])
    with zipfile.ZipFile(zpath) as z:
        z.extractall(dest)
    try:
        os.remove(zpath)
    except OSError:
        pass
    return dest


def overlay(src_root, dest_root, rel_paths):
    """把工作树的指定文件覆盖进副本（只覆盖本线新增/改动）。"""
    for rel in rel_paths:
        s = os.path.join(src_root, rel)
        d = os.path.join(dest_root, rel)
        if not os.path.isfile(s):
            continue
        os.makedirs(os.path.dirname(d), exist_ok=True)
        shutil.copy2(s, d)


def add_registration(root, tool="search_files"):
    """只在副本里把 tool 补进 READONLY_TOOLS；其余字节不动。"""
    p = os.path.join(root, "xlly_harness", "safety", "permission.py")
    with open(p, "r", encoding="utf-8", errors="replace") as f:
        txt = f.read()
    if ('"%s"' % tool) in txt:
        return False
    marker = "READONLY_TOOLS = {"
    if marker not in txt:
        raise RuntimeError("副本里找不到 READONLY_TOOLS 定义：%s" % p)
    txt = txt.replace(marker, marker + '\n    "%s",' % tool, 1)
    with open(p, "w", encoding="utf-8") as f:
        f.write(txt)
    return True


def run_eval(root, group, out_json, timeout=1800):
    """在 root 里跑一次离线评测的指定分组，返回读数。"""
    if not _port_free(8901) or not _port_free(8765):
        raise RuntimeError("评测端口 8901/8765 仍被占用，拒绝开跑")
    env = dict(os.environ)
    env.pop("XLLY_DATA", None)
    env.pop("XLLY_ROOT", None)
    env["PYTHONPATH"] = root + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONUTF8"] = "1"
    cmd = [sys.executable, os.path.join(root, "evals", "run.py"),
           "--offline", "--group", group, "--json", "--json-out", out_json]
    try:
        p = subprocess.run(cmd, cwd=root, env=env, capture_output=True,
                           text=True, encoding="utf-8", errors="replace",
                           timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"ok": False, "exit": 124, "reason": "timeout", "data": None,
                "tail": ""}
    data = S.load_json(out_json) or {}
    return {
        "ok": p.returncode == 0,
        "exit": p.returncode,
        "tail": (p.stdout or "")[-600:],
        "err_tail": (p.stderr or "")[-300:],
        "data": data,
        "group": group,
        "root": root,
    }


def probe_decision(root, tool="search_files"):
    """在副本里问一次 permission.decide()：未登记 -> confirm，登记 -> allow。"""
    data_root = tempfile.mkdtemp(prefix="xlly-probe-")
    env = dict(os.environ)
    env["XLLY_DATA"] = data_root
    env["PYTHONPATH"] = root + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONUTF8"] = "1"
    code = ("import json;from xlly_harness.safety.permission import decide;"
            "print(json.dumps(decide(%r, {'path':'.','pattern':'x'}),"
            "ensure_ascii=False))" % tool)
    try:
        p = subprocess.run([sys.executable, "-c", code], cwd=root, env=env,
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=60)
        line = (p.stdout or "").strip().splitlines()[-1] if p.stdout else ""
        return json.loads(line) if line.startswith("{") else {
            "error": (p.stderr or "")[-200:]}
    finally:
        shutil.rmtree(data_root, ignore_errors=True)


def _brief(reading, group):
    d = reading.get("data") or {}
    gs = (d.get("groups") or {}).get(group) or {}
    return {
        "group": group,
        "exit": reading.get("exit"),
        "total": gs.get("total", d.get("total")),
        "passed": gs.get("passed", d.get("passed")),
        "rate": gs.get("rate", d.get("success_rate")),
        "failures": [f.get("id") for f in (d.get("failures") or [])],
    }


def build_counterfactual(work):
    """导出两份只差一行登记的副本。返回 (base, cand, added)。"""
    base = export_head(os.path.join(work, "base"))
    overlay(ROOT, base, ["evals/run.py", "evals/split.py"])
    cand = os.path.join(work, "cand")
    if os.path.isdir(cand):
        shutil.rmtree(cand, ignore_errors=True)
    shutil.copytree(base, cand)
    added = add_registration(cand, "search_files")
    return base, cand, added


def full_report(args):
    os.makedirs(args.out_dir, exist_ok=True)
    cases = S.load_cases()
    split = S.split_cases(cases)
    sizes = {g: len(split[g]) for g in S.GROUPS}
    manifest = S.split_manifest(cases)

    # 纯函数：登记改动能拉动多少分
    impact = S.registration_impact(cases)

    work = os.path.join(ROOT, "runtime", "tmp", "eval-split",
                        time.strftime("%Y%m%d-%H%M%S"))
    os.makedirs(work, exist_ok=True)
    base, cand, added = build_counterfactual(work)

    results = {"sizes": sizes, "impact": impact,
               "counterfactual_registration_added": added}

    # 1) 反例：两份只差登记的副本，各跑能力组
    base_cap_json = os.path.join(work, "cap-base.json")
    cand_cap_json = os.path.join(work, "cap-cand.json")
    r_base = run_eval(base, "capability", base_cap_json)
    r_cand = run_eval(cand, "capability", cand_cap_json)
    results["capability_base"] = _brief(r_base, "capability")
    results["capability_cand"] = _brief(r_cand, "capability")
    results["falsification"] = {
        "base_rate": results["capability_base"]["rate"],
        "cand_rate": results["capability_cand"]["rate"],
        "identical": results["capability_base"]["rate"]
        == results["capability_cand"]["rate"],
        "note": "只改工具登记时能力组分数必须相同；不同即为分组失败",
    }
    results["decision_probe"] = {
        "base": probe_decision(base),
        "cand": probe_decision(cand),
    }

    # 2) 环境组：候选（已登记）跑分；基线侧用 decide() 探针证明会被闸门拦
    env_json = os.path.join(work, "env-cand.json")
    r_env = run_eval(cand, "environment", env_json)
    results["environment_cand"] = _brief(r_env, "environment")

    # 3) 当前工作树：分组跑分（可能是他线未提交改动后的状态，如实标注）
    cur_cap_json = os.path.join(work, "cap-current.json")
    r_cur = run_eval(ROOT, "capability", cur_cap_json)
    results["capability_current"] = _brief(r_cur, "capability")

    cur_env_json = os.path.join(work, "env-current.json")
    r_cur_env = run_eval(ROOT, "environment", cur_env_json)
    results["environment_current"] = _brief(r_cur_env, "environment")

    results["head"] = _head_info()
    results["out_dir"] = args.out_dir

    # 能力基线快照：默认仍以候选副本（干净的 HEAD+仅登记）为准；
    # --update-baseline 时改成当前工作树读数。
    snap_src = r_cur if args.baseline_from_current else r_cand
    snap_results = _results_rows(snap_src.get("data"))
    snap = S.snapshot_from_results(
        cases, snap_results,
        meta={"source": ("working-tree" if args.baseline_from_current
                         else "head+registration"),
              "head": results["head"]["head"],
              "dirty": results["head"]["dirty"]})
    results["capability_snapshot"] = snap

    # 与已提交基线比（若有）
    old = S.load_json(BASELINE_PATH)
    if old:
        results["baseline_compare"] = S.compare_snapshot(old, snap)

    out_json = os.path.join(args.out_dir, "EVAL-SPLIT.json")
    S.atomic_write_json(out_json, results)
    results["_json"] = out_json

    if args.update_baseline:
        S.atomic_write_json(BASELINE_PATH, snap)
        results["_baseline_written"] = BASELINE_PATH

    print(json.dumps({k: v for k, v in results.items()
                      if not k.startswith("_")}, ensure_ascii=False, indent=1))
    return 0


def _results_rows(data):
    """把 run.py 的评测 JSON 还原成 [{id, ok}]；失败清单即 ok=False。"""
    if not data:
        return []
    bad = {f.get("id") for f in (data.get("failures") or [])}
    rows = []
    for c in S.load_cases():
        cid = c.get("id")
        rows.append({"id": cid, "ok": cid not in bad})
    return rows


def check_baseline(args):
    cases = S.load_cases()
    old = S.load_json(BASELINE_PATH)
    if not old:
        print("[!!] 没有能力基线：%s" % BASELINE_PATH, file=sys.stderr)
        return 2
    out = os.path.join(tempfile.mkdtemp(prefix="xlly-capchk-"), "cap.json")
    r = run_eval(ROOT, "capability", out)
    rows = _results_rows(r.get("data"))
    cur = S.snapshot_from_results(cases, rows,
                                  meta={"source": "working-tree",
                                        "head": _head_info()["head"]})
    v = S.compare_snapshot(old, cur)
    print(json.dumps({"baseline": old.get("capability_rate"),
                      "current": cur.get("capability_rate"),
                      "verdict": v}, ensure_ascii=False, indent=1))
    return 0 if v["ok"] else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default=DEFAULT_OUT)
    ap.add_argument("--check-baseline", action="store_true")
    ap.add_argument("--update-baseline", action="store_true")
    ap.add_argument("--baseline-from-current", action="store_true",
                    help="基线快照取当前工作树读数（默认取干净副本）")
    a = ap.parse_args()
    if a.check_baseline:
        return check_baseline(a)
    return full_report(a)


if __name__ == "__main__":
    sys.exit(main())
