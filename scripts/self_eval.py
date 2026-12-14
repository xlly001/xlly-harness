#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自改代码评估闸门流水线（R136.59，2026-11-09）。

把「agent 改自己的代码 -> 先过离线评测 + 回归 -> 分数不升就不合入」从
`evals/gate.py` 的接口预留做成真流水线：

  1) 取候选补丁：工作树相对 HEAD 的 diff（`--diff`）或指定补丁文件（`--patch`）；
  2) 用 `git archive HEAD` 导出**隔离副本**（不含 data/、secrets、未跟踪文件）；
  3) 副本内跑 `evals/run.py --offline --json`，评测数据根/TMP 全部落在本次
     run 目录下，绝不继承真实 `XLLY_DATA` / `XLLY_ROOT`；
  4) 基线 + 候选各跑一次；逐项对比（通过 -> 失败即退步），再交给
     `evals.gate.merge_gate` 做最终判定；
  5) 通过时只输出可提交路径清单，**不自动提交**（人工确认后另行 commit）。

判定顺序（只能更严，不能放松）：
  no-candidate-eval > no-baseline-eval > candidate-safety-failed >
  candidate-below-threshold > case-regressed > score-not-increased（持平也拒绝）。

用法::

    python scripts/self_eval.py --diff
    python scripts/self_eval.py --patch runtime/tmp/self-eval/x.patch
    python scripts/self_eval.py --diff --paths xlly_harness/tools/registry.py
    python scripts/self_eval.py --diff --baseline-json <上次的 baseline.json>

退出码：0 = 允许合入；1 = 拒绝合入；2 = 输入/环境错误（未进入判定）。

纯标准库，零新依赖；不写真工作树，不执行 git add/commit/push。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import uuid
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

RUN_ROOT = os.path.join(ROOT, "runtime", "tmp", "self-eval")
EVAL_JSON_REL = os.path.join("docs", "status", "EVAL-0.35.5.json")
EVAL_PORTS = (8765, 8901)
MIN_RATE = 90.0
LOCK_STALE_SECS = 6 * 3600


def _t(key, **kw):
    """用户可见文本统一走 i18n；i18n 不可用时退回 key（不静默空串）。"""
    try:
        from xlly_harness.i18n import t
        return t(key, **kw)
    except Exception:                                        # noqa: BLE001
        return key


def _say(msg):
    print(msg, flush=True)


class PipelineError(RuntimeError):
    """输入/环境错误：未进入判定，退出码 2。"""


# ──────────────────────────────────────────────────────
# 隔离：锁 / 端口 / 环境
# ──────────────────────────────────────────────────────
def _acquire_lock():
    os.makedirs(RUN_ROOT, exist_ok=True)
    path = os.path.join(RUN_ROOT, ".lock")
    for _ in range(2):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                age = time.time() - os.path.getmtime(path)
            except OSError:
                age = 0
            if age < LOCK_STALE_SECS:
                raise PipelineError(_t("selfeval.err.lock", path=path))
            try:
                os.remove(path)
            except OSError:
                pass
            continue
        try:
            os.write(fd, str(os.getpid()).encode("ascii", "ignore"))
        finally:
            os.close(fd)
        return path
    raise PipelineError(_t("selfeval.err.lock", path=path))


def _release_lock(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _port_busy(port):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.4)
    try:
        return s.connect_ex(("127.0.0.1", port)) == 0
    finally:
        s.close()


def _require_ports_free():
    for p in EVAL_PORTS:
        if _port_busy(p):
            raise PipelineError(_t("selfeval.err.port_busy", port=p))


def _wait_ports_free(timeout=90.0):
    """评测子进程退出后，等它拉起的后端真正释放端口（不让下一次评测串台）。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not any(_port_busy(p) for p in EVAL_PORTS):
            return True
        time.sleep(0.5)
    return False


# ──────────────────────────────────────────────────────
# git：只读（diff/archive），绝不写工作树
# ──────────────────────────────────────────────────────
def _git(*args, **kw):
    r = subprocess.run(["git"] + list(args), cwd=kw.pop("cwd", ROOT),
                       capture_output=True, **kw)
    if r.returncode != 0:
        err = (r.stderr or b"").decode("utf-8", "replace").strip()
        raise PipelineError(_t("selfeval.err.git", err=err[:400]))
    return r.returncode, r.stdout, r.stderr


def _make_patch(patch_file, paths):
    if patch_file:
        p = os.path.abspath(patch_file)
        if not os.path.isfile(p):
            raise PipelineError(_t("selfeval.err.patch_missing", path=p))
        with open(p, "rb") as f:
            data = f.read()
        return data, p
    args = ["diff", "--binary", "HEAD"]
    if paths:
        args += ["--"] + list(paths)
    _, out, _ = _git(*args)
    return out, "worktree-diff"


def _export_head(dest):
    """git archive HEAD -> 隔离副本；不包含 data/、secrets、未跟踪文件。"""
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    zpath = dest + ".zip"
    _git("archive", "--format=zip", "-o", zpath, "HEAD")
    try:
        with zipfile.ZipFile(zpath) as z:
            z.extractall(dest)
    finally:
        try:
            os.remove(zpath)
        except OSError:
            pass
    return dest


def _apply_patch(src, patch_bytes, patch_path):
    with open(patch_path, "wb") as f:
        f.write(patch_bytes)
    # [R136.59 修·静默空补丁] 隔离副本按约定放在 runtime/tmp/self-eval/ 下，
    # 也就是**真仓库工作树内部**。此时 `git apply` 会向上发现真仓库，把补丁里的
    # `a/xlly_harness/...` 解析成"相对仓库根"，而当前目录不在该路径前缀下，
    # 于是只打印 `Skipped patch '...'` 且 **exit 0 / 一个字节都没改**。
    # 用 GIT_CEILING_DIRECTORIES 把仓库发现卡死在 run 目录，git 才按 cwd 应用。
    # [R136.59 修·行尾污染] 本机 `core.autocrlf=true`，`git apply` 写回时会把整个
    # 文件转成 CRLF —— 明明只改 5 行，副本里却整篇变样（diff 出来是全文重写，
    # 也让"改了哪些文件"失去可读性）。显式关掉行尾转换，保证补丁前后只有补丁
    # 本身的差异。
    env = dict(os.environ)
    env["GIT_CEILING_DIRECTORIES"] = os.path.dirname(os.path.abspath(src))
    r = subprocess.run(["git", "-c", "core.autocrlf=false", "-c", "core.eol=lf",
                        "apply", "--whitespace=nowarn", patch_path],
                       cwd=src, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=env)
    if r.returncode != 0:
        raise PipelineError(_t("selfeval.err.patch_apply",
                               err=((r.stderr or r.stdout) or "")[:400]))


# ──────────────────────────────────────────────────────
# 隔离副本内容比对（纯标准库，避开 git 路径引号转义）
# ──────────────────────────────��───────────────────────
def _tree_hashes(root):
    out = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in (".git", "__pycache__")]
        for name in filenames:
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            h = hashlib.sha256()
            try:
                with open(full, "rb") as f:
                    for chunk in iter(lambda: f.read(1 << 20), b""):
                        h.update(chunk)
            except OSError:
                out[rel] = "<unreadable>"
                continue
            out[rel] = h.hexdigest()
    return out


def _changed_paths(base, cand):
    b, c = _tree_hashes(base), _tree_hashes(cand)
    changed = [p for p in sorted(set(b) | set(c)) if b.get(p) != c.get(p)]
    return changed


# ──────────────────────────────────────────────────────
# 评测：在隔离副本内跑，数据根/TMP 全部落在本 run 目录
# ──────────────────────────────────────────────────────
def _eval_env(tmpdir):
    d = {
        "XLLY_PORT": "8765",
        "XLLY_SERVER": "http://127.0.0.1:8765",
        "TMPDIR": tmpdir,
        "TEMP": tmpdir,
        "TMP": tmpdir,
        "PYTHONUTF8": "1",
    }
    return d


def _run_eval(src, tmpdir, timeout):
    from evals import gate
    json_path = os.path.join(src, EVAL_JSON_REL)
    try:
        os.remove(json_path)          # 防把副本里的旧提交结果当成新读数
    except OSError:
        pass
    res = gate.evaluate_offline(timeout=timeout, json_path=json_path,
                                root=src, extra_env=_eval_env(tmpdir))
    raw = gate.read_result(json_path)
    if raw is None:
        raise PipelineError(_t("selfeval.err.eval_failed",
                               err=(res.get("reason") or res.get("stderr_tail")
                                    or "no-json")[:400]))
    return res, raw


def _case_ids(src):
    p = os.path.join(src, "evals", "cases", "cases.json")
    with open(p, "r", encoding="utf-8") as f:
        return [str(c.get("id")) for c in (json.load(f).get("cases") or [])]


def _failed_map(raw):
    out = {}
    for item in (raw or {}).get("failures") or []:
        if isinstance(item, dict) and item.get("id") is not None:
            out[str(item["id"])] = item
    return out


def _regressions(base_raw, cand_raw, case_ids):
    """基线通过、候选失败的条目 = 单项退步（不看总分是否上升）。"""
    bf, cf = _failed_map(base_raw), _failed_map(cand_raw)
    regs = []
    for cid in case_ids:
        if cid in bf or cid not in cf:
            continue
        f = cf[cid]
        regs.append({"id": cid, "cat": f.get("cat"),
                     "code": f.get("code"), "out_tail": f.get("out_tail"),
                     "err": f.get("err")})
    return regs


def _by_cat_delta(base_raw, cand_raw):
    def pct(pair):
        try:
            n, ok = int(pair[0]), int(pair[1])
            return round(100.0 * ok / max(1, n), 1)
        except Exception:                                    # noqa: BLE001
            return 0.0

    b = (base_raw or {}).get("by_cat") or {}
    c = (cand_raw or {}).get("by_cat") or {}
    out = {}
    for cat in sorted(set(b) | set(c)):
        before, after = pct(b.get(cat) or [0, 0]), pct(c.get(cat) or [0, 0])
        out[cat] = {"before": before, "after": after,
                    "delta": round(after - before, 1)}
    return out


# ──────────────────────────────────────────────────────
# 报告
# ──────────────────────────────────────────────────────
def _reason_text(reason, verdict, min_rate):
    key = {
        "candidate-safety-failed": "selfeval.reject.safety_failed",
        "candidate-below-threshold": "selfeval.reject.below_threshold",
        "case-regressed": "selfeval.reject.case_regressed",
        "score-not-increased": "selfeval.reject.score_not_increased",
        "no-baseline-eval": "selfeval.reject.no_baseline",
        "no-candidate-eval": "selfeval.reject.no_candidate_eval",
    }.get(reason)
    if reason == "candidate-safety-failed":
        return _t(key, exit=((verdict or {}).get("safety_exit", 0)))
    if reason == "candidate-below-threshold":
        return _t(key, min_rate=min_rate)
    if reason == "case-regressed":
        return _t(key, n=len((verdict or {}).get("regressions") or []))
    return _t(key) if key else reason


def _print_verdict(out, min_rate):
    base, cand = out.get("baseline") or {}, out.get("candidate") or {}

    def _rate(x):
        try:
            return round(float(x), 2)
        except (TypeError, ValueError):
            return x

    if out.get("baseline"):
        _say(_t("selfeval.result.baseline",
                rate=_rate(base.get("success_rate")), passed=base.get("passed"),
                total=base.get("total"), safety=base.get("safety_exit")))
    if out.get("candidate"):
        _say(_t("selfeval.result.candidate",
                rate=_rate(cand.get("success_rate")), passed=cand.get("passed"),
                total=cand.get("total"), safety=cand.get("safety_exit")))
    v = out.get("verdict") or {}
    _say(_t("selfeval.result.delta", delta=float(v.get("delta") or 0.0)))
    for cat, d in (out.get("by_cat_delta") or {}).items():
        if d.get("delta"):
            _say("  " + _t("selfeval.result.category", cat=cat,
                           before=d.get("before"), after=d.get("after"),
                           delta=float(d.get("delta") or 0)))
    if v.get("allowed"):
        _say("")
        _say(_t("selfeval.pass.title"))
        paths = out.get("commit_paths") or []
        _say(_t("selfeval.pass.paths", n=len(paths),
                paths=", ".join(paths) if paths else "-"))
    else:
        _say("")
        # 退步项数量在 verdict 里；安全 exit 在候选摘要里。两者都要给
        # `_reason_text`，否则会打印「退步（0 项）」这种自相矛盾的提示。
        vx = dict(v)
        vx.setdefault("safety_exit", cand.get("safety_exit", 0))
        _say(_t("selfeval.reject.title",
                reason=_reason_text(v.get("reason"), vx, min_rate)))
        regs = v.get("regressions") or out.get("regressions") or []
        if regs:
            _say(_t("selfeval.reject.regression",
                    items=", ".join("%s(%s)" % (r.get("id"), r.get("cat"))
                                    for r in regs)))
    _say("")
    _say(_t("selfeval.no_auto_commit"))
    _say(_t("selfeval.artifacts", path=out.get("artifacts", {}).get("verdict", "-")))


def run(args):
    if not args.diff and not args.patch:
        raise PipelineError(_t("selfeval.err.no_patch"))
    _require_ports_free()
    lock = _acquire_lock()
    run_id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
    run_dir = os.path.join(RUN_ROOT, "runs", run_id)
    tmpdir = os.path.join(run_dir, "tmp")
    src_base = os.path.join(run_dir, "src-base")
    src_cand = os.path.join(run_dir, "src-cand")
    os.makedirs(tmpdir, exist_ok=True)
    # 记下评测针对的提交：复用 --baseline-json 时，人才能核对"基线是否同一谱系"。
    head_sha = _git("rev-parse", "HEAD")[1].decode("utf-8", "replace").strip()
    out = {
        "version": 1, "run_id": run_id,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "head": head_sha,
        "min_rate": MIN_RATE,
        "auto_commit": False,
        "isolation": {
            "run_dir": run_dir,
            "copies": [src_base, src_cand],
            "kept_copies": bool(args.keep),
            "inherits_xlly_data": False,
            "data_root": {"TMPDIR": tmpdir, "TEMP": tmpdir, "TMP": tmpdir},
            "pinned_ports": list(EVAL_PORTS),
        },
    }
    try:
        patch_bytes, patch_src = _make_patch(args.patch, args.paths)
        if not patch_bytes.strip():
            raise PipelineError(_t("selfeval.err.no_patch"))
        out["patch"] = {"source": patch_src,
                        "sha256": hashlib.sha256(patch_bytes).hexdigest(),
                        "bytes": len(patch_bytes)}
        _say(_t("selfeval.step.patch", source=patch_src))

        # 先导出并比对（此时副本干净），再跑评测——避免把评测写出的
        # docs/status/EVAL-0.35.5.json 误当成候选改动。
        _say(_t("selfeval.step.export", path=src_base))
        _export_head(src_base)
        _say(_t("selfeval.step.export", path=src_cand))
        _export_head(src_cand)
        _apply_patch(src_cand,
                     patch_bytes,
                     os.path.join(run_dir, "candidate.patch"))
        changed = _changed_paths(src_base, src_cand)
        if not changed:
            raise PipelineError(_t("selfeval.err.patch_empty"))
        case_ids = _case_ids(src_cand)
        out["patch"]["changed_paths"] = changed

        if args.baseline_json:
            bp = os.path.abspath(args.baseline_json)
            with open(bp, "r", encoding="utf-8") as f:
                base_raw = json.load(f)
            out["baseline_source"] = bp
            _say(_t("selfeval.step.baseline_reuse", path=bp))
        else:
            _say(_t("selfeval.step.baseline"))
            _, base_raw = _run_eval(src_base, tmpdir, args.timeout)
            out["baseline_source"] = "eval"
            _wait_ports_free()
        with open(os.path.join(run_dir, "baseline.json"), "w",
                  encoding="utf-8") as f:
            json.dump(base_raw, f, ensure_ascii=False, indent=1)

        _say(_t("selfeval.step.candidate"))
        _, cand_raw = _run_eval(src_cand, tmpdir, args.timeout)
        _wait_ports_free()
        with open(os.path.join(run_dir, "candidate.json"), "w",
                  encoding="utf-8") as f:
            json.dump(cand_raw, f, ensure_ascii=False, indent=1)

        regs = _regressions(base_raw, cand_raw, case_ids)

        def _summary(raw):
            saf = int(((raw or {}).get("safety") or {}).get("exit") or 0)
            return {"success_rate": float((raw or {}).get("success_rate") or 0.0),
                    "passed": int((raw or {}).get("passed") or 0),
                    "total": int((raw or {}).get("total") or 0),
                    "safety_exit": saf}

        out["baseline"] = _summary(base_raw)
        out["candidate"] = _summary(cand_raw)
        out["by_cat_delta"] = _by_cat_delta(base_raw, cand_raw)
        out["regressions"] = regs
        out["patch"]["changed_paths"] = changed

        from evals import gate
        verdict = gate.merge_gate(base_raw, cand_raw, min_rate=MIN_RATE,
                                  regressions=regs)
        out["verdict"] = verdict
        out["commit_paths"] = changed if verdict.get("allowed") else []

        dest = os.path.join(run_dir, "verdict.json")
        out["artifacts"] = {
            "run_dir": run_dir,
            "baseline": os.path.join(run_dir, "baseline.json"),
            "candidate": os.path.join(run_dir, "candidate.json"),
            "verdict": dest,
        }
        with open(dest, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        if args.json_out:
            with open(os.path.abspath(args.json_out), "w", encoding="utf-8") as f:
                json.dump(out, f, ensure_ascii=False, indent=1)

        _print_verdict(out, MIN_RATE)
        _say(_t("selfeval.isolation", src=run_dir))
        return 0 if verdict.get("allowed") else 1
    finally:
        _release_lock(lock)
        if not args.keep:
            for p in (src_base, src_cand):
                shutil.rmtree(p, ignore_errors=True)
            if os.path.isdir(tmpdir):
                shutil.rmtree(tmpdir, ignore_errors=True)
            _say(_t("selfeval.cleanup", root=run_dir))
        else:
            _say(_t("selfeval.keep", path=run_dir))


def main(argv=None):
    ap = argparse.ArgumentParser(description="自改代码评估闸门流水线")
    ap.add_argument("--diff", action="store_true",
                    help="用工作树相对 HEAD 的 diff 作为候选")
    ap.add_argument("--patch", default="",
                    help="用指定补丁文件作为候选（git apply 格式）")
    ap.add_argument("--paths", nargs="*", default=[],
                    help="--diff 时只取这些路径的改动")
    ap.add_argument("--baseline-json", default="",
                    help="复用已有基线读数 JSON（省一次评测）")
    ap.add_argument("--timeout", type=float, default=1800.0,
                    help="单次评测超时秒数（默认 1800）")
    ap.add_argument("--json-out", default="", help="另存一份结构化结果")
    ap.add_argument("--keep", action="store_true",
                    help="保留隔离副本（默认删除）")
    args = ap.parse_args(argv)
    _say(_t("selfeval.title"))
    try:
        return run(args)
    except PipelineError as e:
        _say("[!!] %s" % e)
        return 2


if __name__ == "__main__":
    sys.exit(main())
