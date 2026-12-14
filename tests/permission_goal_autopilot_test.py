#!/usr/bin/env python3
r"""goal 自续 ≠ 免审批：goal 模式跑着的时候，高危/改自身代码的工具仍要裁决。

由来（本轮复核，实测）
----------------------
`safety/permission.py::_pre_gates()` 里，旧实现在 `decide()` 的**最前面**：

    if _goal_autopilot():
        return {"action": "allow", ...}      # 对所有工具无条件放行

后果不只是"绕过 DEV_TOOLS"：

  1. 改自身代码 / 改安全策略（self_write_file、set_permission…）被直接放行；
  2. dangerous / critical 级工具被直接放行（不经过风险分级）；
  3. 连紧跟其后的 **goal 工作区沙盒**（GOAL_SANDBOX_ROOT）都被跳过 ——
     越界写盘/命令根本没机会被拦。

也就是说 goal 自续期间"所有闸门一起消失"，而 goal 恰恰是最需要护栏的
无人值守场景。

本测试锁住修好后的口径：
  · 自续中，普通安全/谨慎动作照常放行（goal 模式还是能干活）；
  · 改自身代码 / 改权限策略 → confirm（full 档也不例外）；
  · dangerous 级命令在 auto 档 → confirm；
  · 越出 goal 沙盒 → confirm；
  · full 档的危险命令仍 allow —— 那是档位自己的承诺，不是"自续特权"。

用法：python tests/permission_goal_autopilot_test.py    （退出码 0 = 全通过）
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

# 独立数据根：不碰真实 data/，也不受其它套件残留的 goal 状态影响。
_root = os.environ.get("XLLY_DATA") or ""
os.environ["XLLY_DATA"] = tempfile.mkdtemp(
    prefix="xllygoalperm-", dir=_root if os.path.isdir(_root) else None)
os.environ["XLLY_TEST"] = "1"

from xlly_harness import config as C                        # noqa: E402
from xlly_harness.safety import permission as P             # noqa: E402

C.SAFETY_SENTINEL = False       # 关掉语义复核：测试不联网、不依赖模型
C.GOAL_SANDBOX_ROOT = ""        # 默认不启用沙盒；用到的那条用例临时打开

# 自动审批的**出厂默认**（见 auto_approve._defaults）：风险上限 caution、
# 开发方向不自动批、兜底询问。用它才能代表"用户没特意放宽"的常态。
AUTO_DEFAULTS = {"enabled": True, "default": "ask", "max_risk": "caution",
                 "dev": False, "audit": False, "protect": False,
                 "deny_tools": [], "allow_tools": []}

rows = []


def check(name, ok, detail=""):
    rows.append((name, bool(ok), detail))


def set_level(level):
    C.PERMISSION_LEVEL = level
    C.PERMISSION_AUTO = dict(AUTO_DEFAULTS)


def action(tool, args=None):
    return P.decide(tool, args or {}).get("action")


# ── 布置一个**真实的**"goal 自续中"状态（不是 monkeypatch 判定函数）──────
# 旧实现靠 goal_state.json 的 selfdrive.armed 判定自续；本测试写真实文件，
# 这样"修前红"证明的是真实路径被放行，而不是测试替身替它放行。
_state_file = os.path.join(os.environ["XLLY_DATA"], "goal_state.json")
with open(_state_file, "w", encoding="utf-8") as f:
    json.dump({"goal_id": "g-test", "state": "GOAL_IN_PROGRESS",
               "selfdrive": {"armed": True}}, f)
with open(_state_file, encoding="utf-8") as f:
    _back = json.load(f)
check("前置 · goal 自续状态已落盘（armed=True）",
      (_back.get("selfdrive") or {}).get("armed") is True, _back)

# ── auto 档（出厂默认）：能干活，但高危与改自身不再豁免 ─────────────────
set_level("auto")
check("auto·自续 · read_file 仍放行", action("read_file", {"path": "a.txt"}) == "allow",
      action("read_file", {"path": "a.txt"}))
check("auto·自续 · 普通写文件仍放行（goal 要能干活）",
      action("write_file", {"path": os.path.join(tempfile.gettempdir(),
                                                 "goal-perm-note.txt"),
                            "content": "x"}) == "allow")
check("auto·自续 · self_write_file 必须确认（旧实现直接放行）",
      action("self_write_file", {"path": os.path.join(ROOT, "xlly_harness", "x.py"),
                                 "content": "x"}) == "confirm")
check("auto·自续 · self_git_pull 必须确认（DEV_TOOLS）",
      action("self_git_pull", {}) == "confirm")
check("auto·自续 · set_permission 必须确认（改权限策略＝改自己）",
      action("set_permission", {"level": "full"}) == "confirm")
check("auto·自续 · 危险命令必须确认（旧实现直接放行）",
      action("run_shell", {"command": "rm -rf /tmp/definitely-not-exist"}) == "confirm")

# ── full 档：档位承诺照旧，但"改自己"仍不豁免 ───────────────────────────
set_level("full")
check("full·自续 · 改自身代码仍要确认（任何档位都不放行）",
      action("self_write_file", {"path": os.path.join(ROOT, "xlly_harness", "x.py"),
                                 "content": "x"}) == "confirm")
check("full·自续 · 危险命令放行（这是 full 档的承诺，不是自续特权）",
      action("run_shell", {"command": "nmap -sT 10.0.0.0/24"}) == "allow")
# 对照：普通 rm -rf 不在 force_ask 名单里，仍受自动审批上限（默认 caution）约束。
# 这条与 goal 自续无关——关掉自续状态也是 confirm——但它说明"full 一键全放行"
# 这个印象并不成立，省得日后拿本测试去论证错误结论。
check("full·自续 · 非 force_ask 的 dangerous 命令仍受 max_risk 上限约束",
      action("run_shell", {"command": "rm -rf /tmp/definitely-not-exist"}) == "confirm")

# ── manual 档：自续不得把最严档位放宽 ───────────────────────────────────
set_level("manual")
check("manual·自续 · 只读仍放行", action("read_file", {"path": "a.txt"}) == "allow")
check("manual·自续 · 普通写仍要确认",
      action("write_file", {"path": "user-notes.txt", "content": "y"}) == "confirm")

# ── goal 工作区沙盒：自续期间不再被跳过 ─────────────────────────────────
_sb_root = tempfile.mkdtemp(prefix="xllygoal-sb-")
_outside = os.path.join(tempfile.mkdtemp(prefix="xllygoal-out-"), "escape.txt")
try:
    set_level("auto")
    C.GOAL_SANDBOX_ROOT = _sb_root
    _d = P.decide("write_file", {"path": _outside, "content": "x"})
    check("auto·自续 · 越出 goal 沙盒必须确认（旧实现跳过沙盒闸门）",
          _d.get("action") == "confirm", _d)
    check("auto·自续 · 越界裁决标明是沙盒拦的", bool(_d.get("sandbox")), _d)
    _d2 = P.decide("write_file", {"path": os.path.join(_sb_root, "inside.txt"),
                                  "content": "x"})
    check("auto·自续 · 沙盒内写入不被误伤", _d2.get("action") == "allow", _d2)
finally:
    C.GOAL_SANDBOX_ROOT = ""

# 清理：别把自续状态留给后面的用例
try:
    os.remove(_state_file)
except OSError:
    pass

w = max(len(n) for n, _, _ in rows)
for n, ok, d in rows:
    print(("ok  " if ok else "X   ") + n.ljust(w)
          + (("  " + str(d)) if d and not ok else ""))
bad = sum(1 for _, ok, _ in rows if not ok)
print("\n%d/%d checks passed" % (len(rows) - bad, len(rows)))
sys.exit(1 if bad else 0)
