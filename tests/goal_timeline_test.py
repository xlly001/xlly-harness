# -*- coding: utf-8 -*-
"""目标时间线：把 history 与逐轮记录合成"它到底经历了什么"。

为什么（2026-10-20）：
  排查"为什么停了/中间被驳回几次/是不是我 stop 的"要翻 goal_state 的 history 数组、
  selfdrive.rounds、各文件日志，几十条 JSON 挨个看容易漏。时间线合成一行一条。

本用例钉住：
  1. 空状态 -> 0 条、不崩；
  2. 已知动作有中文标签、未知动作原样显示（不假装认识）；
  3. 按时间稳定排序（同一时刻保持原始先后），**不猜日期**；
  4. limit 只保留最近 N 条，且 total/skipped 如实计数；
  5. 坏数据（history 是字符串、条目不是 dict、rounds 损坏、t 缺失）跳过并计数、绝不抛；
  6. CLI 与接口入口都在，且 API 与 CLI 同源。
"""
import atexit
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_tl_")
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志句柄，再删数据根

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def _st():
    return {
        "goal_id": "T-TL", "goal": "时间线测试", "state": "GOAL_PAUSED",
        "reason": "自续已跑满 3 轮仍未达成",
        "history": [
            {"t": "10:00:01", "action": "selfdrive_arm", "detail": "开始目标"},
            {"t": "10:00:05", "action": "selfdrive_round", "detail": "第 1 轮结束"},
            {"t": "10:00:09", "action": "selfdrive_claim_rejected",
             "detail": "你声称的 a.txt 不在盘上"},
            {"t": "10:00:12", "action": "budget_paused", "detail": "日预算熔断"},
            {"t": "10:00:20", "action": "某个没人认识的动作", "detail": "原样显示"},
            {"t": "10:00:21", "action": "goal_done", "detail": "已写入"},
        ],
        "selfdrive": {
            "armed": True, "round": 3, "max_rounds": 3, "next_step": "再复核一次",
            "rounds": [
                {"round": 1, "next_step": "写 a.txt", "reply_head": "写了", "at": "10:00:04"},
                {"round": 2, "next_step": "复核", "reply_head": "复核中", "at": "10:00:08"},
                {"round": 3, "next_step": "再复核一次", "reply_head": "好", "at": "10:00:11"},
            ],
        },
    }


def main():
    from xlly_harness.goal_mode import timeline as T
    from xlly_harness.cli import slash_commands as SC
    from xlly_harness.server import routes_mode as M

    print("=" * 62)
    print("目标时间线：合并/排序/截断/坏数据容错")
    print("=" * 62)

    print()
    print("1. 空状态")
    empty = T.build({}, 10)
    check("ok=True", empty.get("ok") is True)
    check("0 条记录", empty.get("total") == 0, empty.get("total"))
    check("不崩且给出状态字段", "state" in empty, empty.keys())

    print()
    print("2. 已知动作有中文标签，未知动作原样显示")
    info = T.build(_st(), 50)
    labels = [ln["label"] for ln in info["lines"]]
    check("开始目标", "开始目标" in labels, labels)
    check("一轮完成", "一轮完成" in labels, labels)
    check("完成声明被驳回", "完成声明被驳回" in labels, labels)
    check("日预算熔断", "日预算熔断" in labels, labels)
    check("宣告达成", "宣告达成" in labels, labels)
    check("未知动作原样显示", "某个没人认识的动作" in labels, labels)
    check("状态与原因带出来",
          info.get("state") == "GOAL_PAUSED"
          and "跑满 3 轮" in str(info.get("reason")), info.get("reason"))
    check("进度带出来", info.get("round") == 3 and info.get("max_rounds") == 3,
          (info.get("round"), info.get("max_rounds")))

    print()
    print("3. 排序：按时间升序，同一时刻 history 在前（不猜日期）")
    times = [ln["t"] for ln in info["lines"] if ln["t"]]
    check("时间非递减", all(a <= b for a, b in zip(times, times[1:])), times)
    # 10:00:04 的 round 应该早于 10:00:05 的 history
    seq = [(ln["t"], ln["kind"]) for ln in info["lines"]]
    check("round(10:00:04) 排在 history(10:00:05) 之前",
          seq.index(("10:00:04", "round")) < seq.index(("10:00:05", "history")), seq)

    print()
    print("4. limit：只留最近 N 条，total 如实")
    small = T.build(_st(), 3)
    check("只显示 3 条", len(small["lines"]) == 3, len(small["lines"]))
    check("total 仍是全部", small["total"] == 9, small["total"])
    check("skipped 记了被截掉的数", int(small.get("hidden_by_limit") or 0) >= 6,
          small.get("hidden_by_limit"))
    check("截断不算「坏记录」", int(small.get("skipped_bad") or 0) == 0,
          small.get("skipped_bad"))
    check("留下的是最近的事件（末尾是 10:00:21 达成）",
          small["lines"][-1]["t"] == "10:00:21", small["lines"][-1])

    print()
    print("5. 坏数据：跳过并计数，绝不抛")
    bad = {
        "state": "GOAL_PAUSED",
        "history": "我不是列表",
        "selfdrive": {"rounds": "也不是列表", "round": "x", "max_rounds": -1},
    }
    try:
        b = T.build(bad, 10)
        ok = b.get("ok") is True
    except Exception as e:                                       # noqa: BLE001
        ok, b = False, e
    check("坏结构不抛", ok, b)
    check("坏结构被计数", int((b or {}).get("skipped_bad") or 0) >= 1,
          (b or {}).get("skipped_bad"))
    mixed = _st()
    mixed["history"].insert(0, "不是 dict 的条目")
    mixed["history"].append({"action": "no_t"})          # 缺时间
    mixed["selfdrive"]["rounds"].append(123)             # 坏轮次
    try:
        m = T.build(mixed, 50)
        ok2 = m.get("ok") is True and m.get("total") >= 9
    except Exception as e:                                       # noqa: BLE001
        ok2, m = False, e
    check("混合坏数据仍能出时间线", ok2, m if not ok2 else "")
    check("缺时间的条目也显示了（不静默丢）",
          any(ln["t"] == "" for ln in m["lines"]) if ok2 else False,
          [ln["t"] for ln in (m or {}).get("lines") or []][:3])

    print()
    print("6. CLI 与接口入口同源（先把状态写到盘上，它们读的是盘）")
    import json
    from xlly_harness import config
    p = os.path.join(config.ROOT_DIR, "goal_state.json")
    backup = open(p, "rb").read() if os.path.isfile(p) else None
    try:
        with open(p, "w", encoding="utf-8") as f:
            json.dump(_st(), f, ensure_ascii=False)
        txt = SC._goal_timeline("5")
        check("CLI 输出标题", "目标时间线" in txt, txt[:120])
        check("CLI 有内容行", "宣告达成" in txt or "第 3 轮" in txt, txt[-220:])
        api = M.timeline("5")
        check("接口 ok", api.get("ok") is True, api.get("reason"))
        check("接口带 lines", isinstance(api.get("lines"), list) and api["lines"],
              api.get("lines"))
        check("接口与 CLI 同源（都能看到 10:00:21 达成）",
              any(ln.get("t") == "10:00:21" for ln in api.get("lines") or []),
              [ln.get("t") for ln in api.get("lines") or []])
    finally:
        if backup is not None:
            with open(p, "wb") as f:
                f.write(backup)
        else:
            try:
                os.unlink(p)
            except OSError:
                pass
    with open(os.path.join(ROOT, "xlly_harness", "server", "app.py"),
              encoding="utf-8") as f:
        app_src = f.read()
    check("app.py 注册了 /v1/mode/timeline", "/v1/mode/timeline" in app_src)
    # [2026-11-10 拆分] 扫描 slash_commands.py + cli/slash/*.py 并集，断言不变
    _cli = os.path.join(ROOT, "xlly_harness", "cli")
    _parts = [open(os.path.join(_cli, "slash_commands.py"), encoding="utf-8").read()]
    _sd = os.path.join(_cli, "slash")
    if os.path.isdir(_sd):
        for _fn in sorted(os.listdir(_sd)):
            if _fn.endswith(".py"):
                _parts.append(open(os.path.join(_sd, _fn), encoding="utf-8").read())
    sc_src = "\n".join(_parts)
    check("CLI 分发了 timeline 子命令", '"timeline"' in sc_src)

    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("目标时间线测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
