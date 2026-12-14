# -*- coding: utf-8 -*-
r"""验证器：**代码判定"做对了没有"**（不调模型）—— 架构层的"裁判"。"""

import json
import os
import re
import subprocess
import sys

VERIFIER_KINDS = ("file_exists", "file_contains", "json_valid", "shell")


def _cfg(name, default):
    try:
        from .. import config as _c
        return getattr(_c, name, default)
    except Exception:                                            # noqa: BLE001
        return default


def run_verifier(v: dict, cwd: str = "") -> dict:
    """跑一个代码验证器。返回 {ok, kind, detail}；**任何异常都当不通过**，不往上抛。"""
    v = v or {}
    kind = str(v.get("kind") or "").strip()
    out = {"ok": False, "kind": kind, "detail": ""}
    if kind not in VERIFIER_KINDS:
        out["detail"] = "未知校验类型 %r" % kind
        return out
    try:
        if kind == "file_exists":
            p = str(v.get("path") or "")
            ok = bool(p) and os.path.isfile(os.path.join(cwd, p) if cwd and not
                                            os.path.isabs(p) else p)
            out.update(ok=ok, detail=("存在" if ok else "不存在") + "：" + p)
        elif kind == "file_contains":
            p = str(v.get("path") or "")
            pat = str(v.get("pattern") or "")
            full = os.path.join(cwd, p) if cwd and not os.path.isabs(p) else p
            if not os.path.isfile(full):
                out["detail"] = "文件不存在：" + p
                return out
            with open(full, encoding="utf-8", errors="replace") as f:
                txt = f.read()
            ok = bool(pat) and re.search(pat, txt) is not None
            out.update(ok=ok, detail=("匹配" if ok else "未匹配") + "：" + pat[:60])
        elif kind == "json_valid":
            p = str(v.get("path") or "")
            full = os.path.join(cwd, p) if cwd and not os.path.isabs(p) else p
            if not os.path.isfile(full):
                out["detail"] = "文件不存在：" + p
                return out
            with open(full, encoding="utf-8", errors="replace") as f:
                json.load(f)
            out.update(ok=True, detail="JSON 合法：" + p)
        elif kind == "shell":
            cmd = v.get("cmd")
            if isinstance(cmd, str):
                cmd = [cmd]
            if not isinstance(cmd, (list, tuple)) or not cmd:
                out["detail"] = "shell 校验缺少 cmd"
                return out
            expect = int(v.get("expect_rc", 0))
            p = subprocess.run([str(x) for x in cmd], cwd=cwd or None,
                               capture_output=True, timeout=int(v.get("timeout") or 120))
            ok = int(p.returncode) == expect
            tail = (p.stderr or p.stdout or b"").decode("utf-8", "replace")[-200:]
            out.update(ok=ok, rc=int(p.returncode),
                       detail="rc=%d(期望 %d) %s" % (int(p.returncode), expect, tail))
    except subprocess.TimeoutExpired:
        out["detail"] = "校验超时"
    except Exception as e:                                       # noqa: BLE001
        out["detail"] = "%s: %s" % (type(e).__name__, e)
    return out


def infer_verifiers(goal: str, cwd: str = "") -> list:
    """从目标文本里**推断**可用的代码校验（没有就返回空 -> 不许用便宜档）。

    只认确定性线索：测试文件、JSON 文件、目标里出现的现存路径。
    这是刻意保守的：宁可判不出（于是从最高档开始），也不要瞎猜一个假校验。
    """
    # 统一分隔符：模型写 Windows 路径（tests\x_test.py）也要认
    g = str(goal or "").replace("\\", "/")
    out = []
    for m in re.finditer(r"(tests/[\w./-]+_test\.py|tests/[\w./-]+\.py)", g):
        p = m.group(1)
        full = os.path.join(cwd, p) if cwd and not os.path.isabs(p) else p
        if os.path.isfile(full) and p not in [x.get("path") for x in out]:
            out.append({"kind": "shell", "cmd": [sys.executable, p],
                        "expect_rc": 0, "path": p, "why": "目标里点了测试文件"})
    for m in re.finditer(r"([\w./\\-]+\.json)", g):
        p = m.group(1)
        full = os.path.join(cwd, p) if cwd and not os.path.isabs(p) else p
        if os.path.isfile(full):
            out.append({"kind": "json_valid", "path": p, "why": "目标里点了 JSON 文件"})
    return out[:3]


def pick_verifiers(goal: str, ctx=None, cwd: str = "") -> list:
    """挑校验器：调用方显式给（ctx.data['verifiers']）优先，否则按目标推断。"""
    explicit = None
    try:
        explicit = (ctx.data or {}).get("verifiers") if ctx is not None else None
    except Exception:                                            # noqa: BLE001
        explicit = None
    if isinstance(explicit, list) and explicit:
        return [v for v in explicit if isinstance(v, dict)][:5]
    if isinstance(explicit, list) and explicit == []:
        return []          # 显式给空 = 明确不要校验（测试与特殊场景）
    return infer_verifiers(goal, cwd)


def run_verifiers(verifiers: list, cwd: str = "", only_cheap: bool = False) -> list:
    """批量跑校验。only_cheap=True 时只跑"便宜"的（非 shell），用于最低档。"""
    out = []
    for v in verifiers or []:
        if only_cheap and str(v.get("kind") or "") == "shell":
            continue
        out.append(run_verifier(v, cwd))
    return out


def summarize_verdict(results: list) -> dict:
    """把校验结果压成判定：全部通过才算 pass；一个都没跑成算 unknown。"""
    rs = [r for r in (results or []) if isinstance(r, dict)]
    if not rs:
        return {"verdict": "unknown", "passed": 0, "total": 0, "failed": []}
    failed = [r for r in rs if not r.get("ok")]
    return {"verdict": "pass" if not failed else "fail",
            "passed": len(rs) - len(failed), "total": len(rs), "failed": failed}
