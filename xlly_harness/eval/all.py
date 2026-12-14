# -*- coding: utf-8 -*-
"""`xlly eval all` 的**单一实现**：CLI 与 `/v1/eval/run` 共用（2026-11-03）。

为什么抽出来：CLI `_cmd_all` 与服务端 `POST /v1/eval/run` 要产出完全一致的
`eval-all.json`（三界面读同一份）。两处各写一遍必然漂移（本项目反复踩过）。

口径：
  · 每次跑 proactive_gate.run() + memory_recall.run(k=5)；
  · Δ 在**保存基线之前**算（对比上一次基线），然后按需保存新基线；
  · 报告结构固定：{kind:"eval_all", proactive:{summary,baseline},
    memory:{summary,baseline}, summary:{扁平指标}}。
"""
from __future__ import annotations

import os


def run_all(update_baseline=False):
    """跑三套离线评测并组装报告（确定性；不写文件）。"""
    from . import proactive_gate as PG
    from . import memory_recall as MR
    from . import compact_quality as CQ
    from . import baseline as BL
    pro = PG.run()
    mem = MR.run(k=5)
    cq = CQ.run()
    pro_diff = BL.diff("proactive", pro.get("summary") or {})
    mem_diff = BL.diff("memory", mem.get("summary") or {})
    cq_diff = BL.diff("compact", cq.get("summary") or {})
    if update_baseline:
        BL.save("proactive", pro.get("summary") or {},
                fixtures=pro.get("fixtures"))
        BL.save("memory", mem.get("summary") or {}, fixtures=mem.get("seeded"))
        BL.save("compact", cq.get("summary") or {}, fixtures=cq.get("fixtures"))
    ps = pro.get("summary") or {}
    ms = mem.get("summary") or {}
    cs = cq.get("summary") or {}
    return {
        "kind": "eval_all",
        "proactive": {"summary": ps, "baseline": pro_diff},
        "memory": {"summary": ms, "baseline": mem_diff},
        "compact": {"summary": cs, "baseline": cq_diff},
        "summary": {
            "proactive_pass_rate": ps.get("pass_rate"),
            "proactive_misallow": ps.get("misallow"),
            "proactive_misblock": ps.get("misblock"),
            "memory_precision": ms.get("macro_precision"),
            "memory_recall": ms.get("macro_recall"),
            "memory_hit_rate": ms.get("hit_rate"),
            "compact_after_retention": cs.get("after_retention"),
            "compact_pass_rate": cs.get("pass_rate"),
            "compact_compensated": cs.get("compensated_total"),
        },
    }


def report_path(path=None):
    """报告默认位置：<数据根>/eval/eval-all.json。"""
    if path:
        return str(path)
    try:
        from .. import config
        root = config.ROOT_DIR
    except Exception:                                        # noqa: BLE001
        root = os.getcwd()
    return os.path.join(root, "eval", "eval-all.json")


def write_report(rep, path=None):
    """原子落盘报告（utils/io.save_json：tmp+fsync+replace）；返回最终路径。

    [2026-11-03 全量体检] 原来手写 tmp+replace 但没 fsync，被
    `atomic_write_guard_test` 逮到（rename 可能先于数据落盘 -> 空文件）。
    统一收口到 utils/io.save_json，别处不再各写一份。
    """
    from ..utils.io import save_json
    p = report_path(path)
    ok, why = save_json(p, rep, backup=False)
    if not ok:
        raise OSError("报告落盘失败：%s" % why)
    return p
