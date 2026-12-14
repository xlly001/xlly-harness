# -*- coding: utf-8 -*-
"""目标模式**取证包**：把一次运行的可核对材料打成一个可交付目录。

为什么需要（2026-10-18）：
  跑完一个目标，能核对的材料散在四处：`goal_state.json` 的 selfdrive 段、
  `goal_ledger/<run_id>.json` + `.steps.jsonl`、`goal_runlogs/<…>.jsonl` + manifest。
  事后复盘（"它到底做了几轮、花了多少、有没有被改过"）要人自己去拼，还容易拼错。
  这里一次性收齐，并给出**每个文件的 sha256** + **校验结论**，整个包可以拷走、可以自校验。

三层 API：
  · `build(run_id="")`  -> 内存里的清单（不写盘）。给接口用。
  · `export(run_id="")` -> 写成目录（默认 `<data>/evidence/<ts>-<rid尾8>`），返回同一份清单。
  · `verify_bundle(dir)` -> 重新核对包内文件的 sha256 是否与 `bundle.json` 一致，
                            并重新校验 runlog 哈希链。**包被改过就会 False**。

任何异常都如实返回（不吞、不假装成功）。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import time

from ..quiet import note as _qnote

BUNDLE_VERSION = 1


def _root() -> str:
    """数据根：**复用 state._root 的唯一口径**。

    [2026-10-20 修·静态审计抓到] 本模块第一版自己写了一份
    `expanduser("~/.xlly_harness")` 回退 —— 静态扫描的"盘外持久路径"基线因此 +1
    （bundle.py:39），而且等于又造了一份"数据根从哪来"的逻辑（与 ledger/runlog/state
    各写一份的毛病一样）。现在直接复用 state 的实现，删掉这份拷贝。
    """
    from .state import _root as _state_root
    return _state_root()


def evidence_dir() -> str:
    return os.path.join(_root(), "evidence")


def _sha256(path: str) -> str:
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for blk in iter(lambda: f.read(65536), b""):
                h.update(blk)
        return h.hexdigest()
    except Exception:                                            # noqa: BLE001
        return ""


def _pick_run(run_id: str = "") -> dict:
    from . import ledger as L
    rid = str(run_id or "").strip()
    if rid:
        doc = L.load_run(rid)
        return doc if doc else {}
    runs = L.list_runs(limit=1)
    return runs[0] if runs else {}


def _pick_runlog(rid: str = "", goal_id: str = "") -> dict:
    """找与这次 run 对应的 runlog manifest（优先 run_id，其次 goal_id 最新）。"""
    from . import runlog as RL
    items = RL.list_runs(limit=50)
    for m in items:
        if rid and str(m.get("run_id") or "") == rid:
            return m
    if goal_id:
        for m in items:
            if str(m.get("goal_id") or "") == goal_id:
                return m
    return {}


def _state_slice(goal_id: str = "") -> dict:
    """当前 goal_state 的**相关片段**（不是整份：里面可能有别的目标的残留字段）。"""
    try:
        from . import state as S
        st = S.load_state() or {}
    except Exception as _e:                                      # noqa: BLE001
        # [2026-10-29 修] 原来写 type(e)，而 except 绑的是 _e —— e 未定义，
        # load_state 一旦抛异常这里就再抛 NameError，把原始错误吞掉。
        return {"error": "%s: %s" % (type(_e).__name__, _e)}
    if goal_id and str(st.get("goal_id") or "") != goal_id:
        # 盘上的"当前槽"不是这次的目标：如实注明，不冒充
        return {"stale": True,
                "note": "goal_state 当前槽不是这次的目标（%s）" % str(st.get("goal_id") or "")[:24]}
    keep = ("goal_id", "goal", "state", "reason", "tokens", "steps_executed",
            "consec_fails", "started", "updated", "run_id")
    out = {k: st.get(k) for k in keep if k in st}
    from .state import selfdrive_of                     # 唯一口径
    sd = selfdrive_of(st)
    if sd:
        # rounds 明细可能很长，只留末 10 条与关键计数
        sd2 = dict(sd)
        if isinstance(sd2.get("rounds"), list):
            sd2["rounds"] = sd2["rounds"][-10:]
            sd2["rounds_total"] = len(sd.get("rounds") or [])
        out["selfdrive"] = sd2
    return out


def build(run_id: str = "") -> dict:
    """内存清单：不写任何文件，给接口/预览用。"""
    from . import ledger as L
    from . import runlog as RL
    doc = _pick_run(run_id)
    if not doc:
        return {"ok": False, "reason": "找不到 run（用 /goal ledger 看现有 run）"}
    rid = str(doc.get("run_id") or "")
    gid = str(doc.get("goal_id") or "")
    summary = L.run_summary(rid)
    rlman = _pick_runlog(rid, gid)
    files = []
    rl_jsonl = ""
    if rlman:
        mp = str(rlman.get("manifest_path") or "")
        if mp:
            rl_jsonl = mp[:-len(".manifest.json")] + ".jsonl"
    # ledger 明细两份
    try:
        from . import ledger as _L2
        led_json = _L2.run_path(rid)
        led_steps = _L2.steps_path(rid)
    except Exception:                                            # noqa: BLE001
        led_json, led_steps = "", ""
    cand = [(".run.json", led_json), (".steps.jsonl", led_steps)]
    # [2026-10-20] 账本哈希链的**锚点**也进包：它是"整条链被重造"的外部凭据，
    # 单独拷走/外发才有意义，随取证包一起给最自然。
    try:
        from . import ledger as _L3
        cand.append((".ledger.anchors.jsonl", _L3.anchor_path()))
    except Exception:                                            # noqa: BLE001
        pass
    if rlman:
        cand += [(".runlog.jsonl", rl_jsonl),
                 (".runlog.manifest.json", str(rlman.get("manifest_path") or ""))]
    for suffix, src in cand:
        if src and os.path.isfile(src):
            files.append({"name": rid + suffix, "src": src,
                          "bytes": os.path.getsize(src), "sha256": _sha256(src)})
    verify = {}
    if rl_jsonl and os.path.isfile(rl_jsonl):
        verify["runlog"] = RL.verify(rl_jsonl)
    # [2026-10-20] 账本运行级哈希链 + 锚点结论：与 runlog 一起放进"能否举证"的判断里
    try:
        verify["ledger_chain"] = L.verify_chain()
    except Exception as _e:                                      # noqa: BLE001
        verify["ledger_chain"] = {"ok": False, "reason": str(_e)}
    try:
        verify["budget_claim"] = L.verified_budget_claim(rid)
    except Exception as _e:                                      # noqa: BLE001
        verify["budget_claim"] = {"verified": False, "reason": str(_e)}
    return {
        "ok": True,
        "bundle_version": BUNDLE_VERSION,
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "run_id": rid,
        "goal_id": gid,
        "goal": str((doc.get("manifest") or {}).get("goal") or "")[:200],
        "ledger_summary": {
            "tokens_recorded": int(summary.get("tokens_recorded") or 0),
            "attempts": int(summary.get("attempts") or 0),
            "usage_sources": summary.get("usage_sources") or {},
            "inconsistent_totals": summary.get("inconsistent_totals") or [],
            "has_end": bool(summary.get("has_end")),
            "state": (summary.get("end") or {}).get("state") if summary.get("end") else "",
        },
        "runlog": {
            "records": int((verify.get("runlog") or {}).get("records") or 0),
            "ok": bool((verify.get("runlog") or {}).get("ok")),
            "reason": str((verify.get("runlog") or {}).get("reason") or ""),
        },
        "ledger_chain": {
            "ok": (verify.get("ledger_chain") or {}).get("ok"),
            "links": int((verify.get("ledger_chain") or {}).get("links") or 0),
            "anchors": int(((verify.get("ledger_chain") or {}).get("anchors") or {}).get("count") or 0),
            "anchors_ok": bool(((verify.get("ledger_chain") or {}).get("anchors") or {}).get("ok", True)),
        },
        "state_slice": _state_slice(gid),
        "files": files,
        "verify": verify,
    }


def export(run_id: str = "", out_dir: str = "") -> dict:
    """把清单 + 材料写成目录。返回清单（附 `out_dir`）。"""
    info = build(run_id)
    if not info.get("ok"):
        return info
    rid = str(info.get("run_id") or "")
    ts = time.strftime("%Y%m%d-%H%M%S")
    dst = str(out_dir or os.path.join(evidence_dir(),
                                      "%s-%s" % (ts, rid[-8:] or "run")))
    try:
        os.makedirs(dst, exist_ok=True)
        copied = []
        for f in info["files"]:
            d = os.path.join(dst, f["name"])
            shutil.copyfile(f["src"], d)
            got = _sha256(d)
            copied.append({"name": f["name"], "bytes": os.path.getsize(d),
                           "sha256": got, "sha256_ok": got == f["sha256"]})
        info["files"] = copied
        info["out_dir"] = dst
        # [2026-10-18 修·非原子写] 导出清单写坏 = 用户拿到的包"签名对不上"。
        from ..utils.io import save_json
        save_json(os.path.join(dst, "bundle.json"), info, backup=False)
        return info
    except Exception as e:                                       # noqa: BLE001
        return {"ok": False, "reason": "导出失败：%s: %s"
                % (type(e).__name__, e), "out_dir": dst}


def verify_bundle(path: str) -> dict:
    """重新核对一个导出目录：文件 sha256 与 bundle.json 一致 + runlog 链仍能验过。"""
    p = str(path or "").strip()
    if not p or not os.path.isdir(p):
        return {"ok": False, "reason": "目录不存在：%s" % p}
    bp = os.path.join(p, "bundle.json")
    if not os.path.isfile(bp):
        return {"ok": False, "reason": "缺少 bundle.json"}
    try:
        with open(bp, encoding="utf-8") as f:
            info = json.load(f)
    except Exception as e:                                       # noqa: BLE001
        return {"ok": False, "reason": "bundle.json 读不了：%s" % e}
    bad = []
    for f in info.get("files") or []:
        d = os.path.join(p, f.get("name") or "")
        got = _sha256(d) if os.path.isfile(d) else ""
        if got != f.get("sha256"):
            bad.append(f.get("name"))
    rl_name = next((f.get("name") for f in (info.get("files") or [])
                    if str(f.get("name") or "").endswith(".runlog.jsonl")), "")
    rl_ok, rl_reason = True, ""
    if rl_name:
        try:
            from . import runlog as RL
            v = RL.verify(os.path.join(p, rl_name))
            rl_ok, rl_reason = bool(v.get("ok")), str(v.get("reason") or "")
        except Exception as e:                                   # noqa: BLE001
            rl_ok, rl_reason = False, str(e)
    return {"ok": (not bad) and rl_ok,
            "files_checked": len(info.get("files") or []),
            "tampered": bad,
            "runlog_ok": rl_ok, "runlog_reason": rl_reason,
            "reason": ("包内文件被改动：%s" % "、".join(x for x in bad if x))
            if bad else (rl_reason if not rl_ok else "")}
