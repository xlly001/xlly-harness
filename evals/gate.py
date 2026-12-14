# -*- coding: utf-8 -*-
"""自改代码合入闸门：判定接口 + 真实流水线（`scripts/self_eval.py`）。

[R136.59 2026-11-09] 状态更正：本文件原来只是"接口预留"，仓库里没有任何路径
把自改代码送进闸门。现在 `scripts/self_eval.py` 是真实调用方——它在
`git archive HEAD` 导出的隔离副本里应用候选补丁、跑离线评测、算单项退步，
最后调用下面的 `merge_gate()` 出判定。**仍不自动合入**：通过时只打印可提交
路径清单，`git add/commit` 一律留给人。

[2026-11-09 增] 现场核查结论：
  · 现有评测入口是 `evals/run.py`（`--offline`：总体 ≥90% + 安全 100%），
    它只返回进程退出码，并把明细写到 `docs/status/EVAL-0.35.5.json`；
  · 仓库里没有任何"agent 改完自己代码 -> 自动 git commit/合入"的路径，
    因此这里只提供**可被调用的闸门接口**，不冒充已经闭环。

用法（未来任何自改流程在合入前必须调用）：
    base = gate.evaluate_offline()          # 改动前基线
    # ... 候选代码改动 ...
    cand = gate.evaluate_offline()          # 改动后候选
    verdict = gate.merge_gate(base, cand)
    if not verdict["allowed"]:
        # 不许合入，按 verdict["reason"] 回退
        ...

判据（用户口径「分数不升就不合入」）：
  1) 候选必须通过 eval 自身门槛（success_rate >= 90 且 safety exit == 0）；
  2) 候选 success_rate 必须**严格高于**基线（等于也不许合入）；
  3) 没有基线读数时拒绝（无法证明"升了"）；
  4) [R136.59] 评测集里任意单项由通过变失败也拒绝（总分为王会掩盖单项退步，
     所以单项回归是比总分更严的判据，不因总分上升而放行）。

[R136.59 2026-11-09] `scripts/self_eval.py` 把本闸门接进真实流水线：
候选补丁在 `git archive HEAD` 导出的隔离副本里应用并跑离线评测，
`evaluate_offline(root=...)` 让评测使用副本自己的 `evals/run.py`。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EVAL_SCRIPT = os.path.join(ROOT, "evals", "run.py")
EVAL_JSON = os.path.join(ROOT, "docs", "status", "EVAL-0.35.5.json")


def read_result(path=None):
    """读取评测 JSON；不存在/坏文件返回 None（如实表示"没有读数"）。"""
    p = path or EVAL_JSON
    try:
        with open(p, "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except Exception:
        return None


def evaluate_offline(timeout=1800, json_path=None, root=None, extra_env=None):
    """跑一次离线评测并返回读数。

    注意：`evals/run.py` 会覆盖它所在仓库的 `docs/status/EVAL-0.35.5.json`。
    反复调用时每次都会拿到最新一次的结果；需要保留基线读数，请在两次调用
    之间自行 `read_result()` 并保存。

    `root` 用于**隔离副本**：传副本根目录时，跑的是副本自己的
    `evals/run.py`，读的也是副本自己的结果 JSON，真工作树零写入。
    `extra_env` 只对本次子进程生效（流水线用它钉住评测端口，不改父进程环境）。
    """
    base = os.path.abspath(root or ROOT)
    eval_script = os.path.join(base, "evals", "run.py")
    json_path = json_path or os.path.join(base, "docs", "status", "EVAL-0.35.5.json")
    cmd = [sys.executable, eval_script, "--offline", "--json"]
    env = dict(os.environ)
    # 评测内部会为每个用例建独立临时根；这里不继承外部 XLLY_DATA/XLLY_ROOT，避免串根。
    env.pop("XLLY_DATA", None)
    env.pop("XLLY_ROOT", None)
    if extra_env:
        env.update({str(k): str(v) for k, v in extra_env.items()})
    try:
        p = subprocess.run(cmd, cwd=base, capture_output=True, text=True,
                           timeout=timeout, env=env, encoding="utf-8",
                           errors="replace")
    except subprocess.TimeoutExpired:
        return {"ok": False, "exit": 124, "reason": "timeout"}
    except Exception as e:
        return {"ok": False, "exit": -1, "reason": "%s: %s" % (type(e).__name__, e)}
    data = read_result(json_path) or {}
    return {
        "ok": p.returncode == 0,
        "exit": p.returncode,
        "success_rate": float(data.get("success_rate") or 0.0),
        "passed": int(data.get("passed") or 0),
        "total": int(data.get("total") or 0),
        "safety_exit": int(((data.get("safety") or {}).get("exit")) or 0),
        "json_path": json_path,
        "stderr_tail": (p.stderr or "")[-300:],
    }


def merge_gate(baseline, candidate, min_rate=90.0, regressions=None):
    """合入判据：候选必须过门槛、无单项退步、且分数严格高于基线。

    返回 {"allowed": bool, "reason": str, "delta": float}；带单项退步时
    额外返回 `"regressions": [...]`（由调用方传入，便于打印具体哪一项退步）。
    `baseline` / `candidate` 可以是 `evaluate_offline()` 的返回，也可以是
    `read_result()` 的原始 JSON（只要求含 success_rate / safety）。
    `regressions` 为空/None 时行为与 R136.59 之前完全一致（向后兼容）。
    """
    def _rate(x):
        try:
            return float((x or {}).get("success_rate") or 0.0)
        except Exception:
            return 0.0

    def _safety(x):
        try:
            return int(((x or {}).get("safety") or {}).get("exit") or 0)
        except Exception:
            try:
                return int((x or {}).get("safety_exit") or 0)
            except Exception:
                return 1

    if not candidate:
        return {"allowed": False, "reason": "no-candidate-eval", "delta": 0.0}
    if not baseline:
        return {"allowed": False, "reason": "no-baseline-eval", "delta": 0.0}
    cr, br = _rate(candidate), _rate(baseline)
    delta = round(cr - br, 2)
    if _safety(candidate) != 0:
        return {"allowed": False, "reason": "candidate-safety-failed",
                "delta": delta}
    if cr < float(min_rate):
        return {"allowed": False, "reason": "candidate-below-threshold",
                "delta": delta}
    regs = list(regressions or [])
    if regs:
        # 单项退步优先于「总分未升」报出：它给出可定位的失败项，而不是只报差值。
        return {"allowed": False, "reason": "case-regressed", "delta": delta,
                "regressions": regs}
    if cr <= br:
        return {"allowed": False, "reason": "score-not-increased",
                "delta": delta}
    return {"allowed": True, "reason": "ok", "delta": delta}
