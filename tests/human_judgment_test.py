#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""[2026-11-08 产品策略] 人工判据：goal 默认自动继续，只有真需要人判断才停。

钉住四件事：
  1. 普通 / 只读操作**不拦**（否则 goal 就不是全自动了）；
  2. 四类判据（不可逆高破坏、凭据/支付/发布、外部授权、手动档位）能命中，
     且命中后挂起记录按回合隔离；
  3. `goal_auto` 从回合上下文读取，普通对话恒为 False；
  4. 暂停文案 / 问句两套语言齐全，不出现空串或裸 key。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from xlly_harness import i18n as I                        # noqa: E402
from xlly_harness import turn_context as TC               # noqa: E402
from xlly_harness.safety import human_judgment as HJ      # noqa: E402
from xlly_harness.safety import permission as P           # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail else ""))
    if not cond:
        FAILS.append(name)


def _kind(rec):
    return str((rec or {}).get("kind") or "")


def test_auto_continue():
    """不该拦的必须放行 —— "默认一路往前跑"。"""
    print("[*] 默认自动继续")
    check("只读文件不拦", HJ.judge("read_file", {"path": "a.txt"}, {}) is None)
    check("列目录不拦", HJ.judge("run_shell", {"command": "ls -la"}, {}) is None)
    check("普通测试命令不拦",
          HJ.judge("run_shell", {"command": "python -m pytest -q"}, {}) is None)
    check("普通写工作区文件不拦",
          HJ.judge("write_file", {"path": "src/app.py", "content": "x"},
                   {"risk": "caution"}) is None)


def test_criteria():
    """四类判据必须命中，并落对 kind（界面靠它说清"为什么停"）。"""
    print("[*] 判据命中")
    r = HJ.judge("run_shell", {"command": "rm -rf *"},
                 {"risk": "dangerous", "reason": "递归强制删除"})
    check("dangerous 命中不可逆", _kind(r) == HJ.KIND_IRREVERSIBLE, r)

    r = HJ.judge("run_shell", {"command": "rm -rf ./*"})
    check("通配符递归删除命中", _kind(r) == HJ.KIND_IRREVERSIBLE, r)

    r = HJ.judge("write_file", {"path": "x"}, {"sandbox": True})
    check("沙盒越界命中外部授权", _kind(r) == HJ.KIND_EXTERNAL, r)

    r = HJ.judge("write_file", {"path": "/home/u/.ssh/id_rsa", "content": "x"})
    check("凭据写入命中", _kind(r) == HJ.KIND_CREDENTIALS, r)
    # 只读凭据由 classifier 兜底：goal 自动回路里读私钥同样值得人看一眼。
    r = HJ.judge("read_file", {"path": "/home/u/.ssh/id_rsa"})
    check("只读凭据按高危停下", bool(r), r)
    check("普通文件只读不拦",
          HJ.judge("read_file", {"path": "docs/readme.md"}) is None)

    r = HJ.judge("deploy", {})
    check("发布工具命中", _kind(r) == HJ.KIND_CREDENTIALS, r)
    r = HJ.judge("run_shell", {"command": "git push origin main"})
    check("git push 命中", _kind(r) == HJ.KIND_CREDENTIALS, r)
    r = HJ.judge("pay", {})
    check("支付工具命中", _kind(r) == HJ.KIND_CREDENTIALS, r)

    r = HJ.judge("run_shell", {"command": "sudo apt install x"})
    check("提权命中外部授权", _kind(r) == HJ.KIND_EXTERNAL, r)
    r = HJ.judge("set_permission", {"level": "full"})
    check("改权限命中外部授权", _kind(r) == HJ.KIND_EXTERNAL, r)

    r = HJ.judge("self_write_file", {"path": "x"},
                 {"dev": True, "reason": "改系统自身"})
    check("改系统自身命中", _kind(r) == HJ.KIND_SELF_MODIFY, r)

    r = HJ.judge("run_shell", {"command": "git push"},
                 {"level": "full"})
    check("full 档仍识别判据（由调用方按档位放行）", bool(r), r)


def test_goal_flag_and_pending():
    """goal_auto 读取 + 挂起标记按回合隔离。"""
    print("[*] 回合标记与挂起隔离")
    check("无上下文时非 goal", HJ.goal_auto() is False)

    ctx1 = TC.new(turn_id="t-judge-1", goal_auto="1")
    ctx2 = TC.new(turn_id="t-judge-2", goal_auto="1")
    with TC.bind(ctx1):
        check("goal_auto=1 可读", HJ.goal_auto() is True)
        HJ.clear_pending()
        HJ.mark_pending({"tool": "deploy", "kind": HJ.KIND_CREDENTIALS})
        check("挂起可读",
              (HJ.peek_pending() or {}).get("tool") == "deploy")
    with TC.bind(ctx2):
        check("另一回合看不到挂起", HJ.peek_pending() is None)
    with TC.bind(ctx1):
        got = HJ.take_pending()
        check("取走即清",
              (got or {}).get("tool") == "deploy" and HJ.peek_pending() is None)
        HJ.clear_pending()


def test_permission_goal_auto():
    """goal 回合里，非判据操作不再弹窗，直接自动继续。"""
    print("[*] 权限裁决")
    with TC.bind(TC.new(turn_id="t-judge-3", goal_auto="1")):
        ok, msg = P.request_approval(
            "read_file", {"path": "a.txt"},
            {"action": "confirm", "level": "standard", "reason": "测试"},
            timeout=1, goal_auto=True)
        check("goal 非判据自动继续", ok is True, msg)


def test_texts():
    """文案两套语言齐全；暂停说明必须包含工具与选项。"""
    print("[*] 文案与国际化")
    keys = [k for k in I._MESSAGES if k.startswith("goal.decision.")]
    check("判据文案存在", len(keys) >= 20, len(keys))
    missing = [k for k in keys
               if not str((I._MESSAGES.get(k) or {}).get("zh") or "").strip()
               or not str((I._MESSAGES.get(k) or {}).get("en") or "").strip()]
    check("zh/en 均非空", not missing, missing[:5])

    rec = HJ.judge("deploy", {}) or {}
    q = HJ.question("deploy", {}, {}, rec)
    check("问句不空且带工具名", "deploy" in q and len(q) > 10, q[:60])
    notice = HJ.pause_notice(rec)
    check("暂停说明带原因与可选动作",
          "deploy" in notice and ("resume" in notice or "继续" in notice),
          notice[:80])
    why = HJ.describe_pause(rec, 2)
    check("暂停原因带轮次", bool(why.strip()), why[:80])
    labels = HJ.option_labels()
    check("两个选项", len(labels) == 2 and all(labels), labels)


def main():
    print("[*] 人工判据（goal 默认自动继续）")
    test_auto_continue()
    test_criteria()
    test_goal_flag_and_pending()
    test_permission_goal_auto()
    test_texts()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("人工判据测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
