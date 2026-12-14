# -*- coding: utf-8 -*-
"""[P0-1] 跑测环境去污染：调用者的颜色开关不得改变 QUICK 的红集合。

实测缺陷（2026-11-13）：`NO_COLOR=1` 启动 QUICK 时有 4 个 TUI 套件从绿变红
（`tui_app` / `tui_input_multiline` / `tui_render` / `tui_semantic_color_icon`）：
选中态退化成反显 `\\x1b[7m`，背景色断言拿不到序列。根因是
`tests/run_quick.py::_suite_env` 原样继承了调用者 shell 的颜色变量——
"绿"的定义随跑测者的 shell 漂移。

本用例钉四件事：
  1. `_suite_env` 的产物里没有 NO_COLOR / FORCE_COLOR / COLORTERM / CLICOLOR*，
     也没有它们的 `XLLY_` 别名；
  2. "父进程带这些变量"与"不带"得到的套件环境**逐键相同**——这是"红集合不变"
     的充要条件（环境相同则子进程行为不可能因颜色开关而不同）；
  3. **行为级正反两态**：用同一份套件环境起子进程问
     `cli/tui_roles.py::resolve_level`，显式 truecolor 必须拿到 `truecolor`；
     反过来，把 NO_COLOR 塞回去必须拿到 `none`（证明探针本身是有效的，
     不是恒真断言）；
  4. 既有行为不回退：临时根仍被强制成绝对路径，无关变量仍原样传递。

用法：`python tests/run_quick_env_test.py`（退出码 0 = 全过）。
"""
import atexit
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)

_TMP = tempfile.mkdtemp(prefix="xlly_rqenv_")
os.environ["XLLY_DATA"] = _TMP
atexit.register(lambda: shutil.rmtree(_TMP, ignore_errors=True))

import run_quick as RQ  # noqa: E402

PY = sys.executable
FAILS = []

# 探针：在子进程里问「显式 truecolor 档位会得到什么」。这条路径正是
# `tui_roles` 判定颜色的真实入口，也是那 4 个套件变红的直接判据。
_PROBE = (
    "import os, sys\n"
    "from xlly_harness.cli import tui_roles as T\n"
    "e = dict(os.environ)\n"
    "e['XLLY_CLI_COLOR'] = 'truecolor'\n"
    "print(T.resolve_level(env=e))\n"
)


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _probe(env):
    """用给定环境跑探针，返回 (stdout 首行, rc, 全文)。"""
    proc = subprocess.run([PY, "-c", _PROBE], cwd=ROOT, env=env,
                          stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, encoding="utf-8", errors="replace",
                          timeout=120)
    out = proc.stdout or ""
    first = out.strip().splitlines()[0] if out.strip() else ""
    return first, proc.returncode, out


_INJECTED = {
    "NO_COLOR": "1",
    "XLLY_NO_COLOR": "1",
    "FORCE_COLOR": "1",
    "XLLY_FORCE_COLOR": "1",
    "COLORTERM": "truecolor",
    "CLICOLOR": "1",
    "CLICOLOR_FORCE": "1",
}
_SAVED = {k: os.environ.get(k) for k in _INJECTED}


def _inject():
    for k, v in _INJECTED.items():
        os.environ[k] = v


def _restore_color():
    for k, v in _SAVED.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def main():
    print("[*] 跑测环境去污染（QUICK 红集合不得随调用者颜色开关漂移）")

    # ── 1. 逐键剥离 ───────────────────────────────────────────────
    _inject()
    os.environ["CUSTOM_KEEP_ME"] = "kept"
    os.environ["XLLY_CLI_COLOR"] = "truecolor"
    try:
        env_dirty_parent = RQ._suite_env(False)
    finally:
        _restore_color()
        os.environ.pop("CUSTOM_KEEP_ME", None)
        os.environ.pop("XLLY_CLI_COLOR", None)

    leaked = sorted(k for k in env_dirty_parent
                    if k in RQ._COLOR_ENV_KEYS or k.startswith("CLICOLOR"))
    check("父进程注入的颜色变量全部剥离", not leaked, leaked)
    check("NO_COLOR 不在套件环境里", "NO_COLOR" not in env_dirty_parent)
    check("FORCE_COLOR 不在套件环境里", "FORCE_COLOR" not in env_dirty_parent)
    check("COLORTERM 不在套件环境里", "COLORTERM" not in env_dirty_parent)
    check("CLICOLOR* 不在套件环境里",
          not any(k.startswith("CLICOLOR") for k in env_dirty_parent))
    check("XLLY_NO_COLOR 别名一并剥离",
          "XLLY_NO_COLOR" not in env_dirty_parent)
    check("XLLY_FORCE_COLOR 别名一并剥离",
          "XLLY_FORCE_COLOR" not in env_dirty_parent)

    # ── 2. 无关变量保留 / 既有强制项不回退 ─────────────────────────
    check("无关变量原样传递（只剥颜色，不做白名单）",
          env_dirty_parent.get("CUSTOM_KEEP_ME") == "kept",
          env_dirty_parent.get("CUSTOM_KEEP_ME"))
    check("XLLY_CLI_COLOR 不被剥离（它是显式档位，不是终端约定）",
          env_dirty_parent.get("XLLY_CLI_COLOR") == "truecolor",
          env_dirty_parent.get("XLLY_CLI_COLOR"))
    tmp = env_dirty_parent.get("TMPDIR") or ""
    check("临时根仍被强制成绝对路径（既有行为不回退）",
          bool(tmp) and os.path.isabs(tmp), tmp)
    check("TEMP/TMP 与 TMPDIR 一致",
          env_dirty_parent.get("TEMP") == tmp
          and env_dirty_parent.get("TMP") == tmp)

    # ── 3. 两态环境逐键相同 = 红集合不可能因颜色开关变化 ────────────
    _inject()
    try:
        env_a = RQ._suite_env(False)
    finally:
        _restore_color()
    env_b = RQ._suite_env(False)
    only_a = sorted(set(env_a) - set(env_b))
    only_b = sorted(set(env_b) - set(env_a))
    diff = sorted(k for k in set(env_a) & set(env_b) if env_a[k] != env_b[k])
    check("带颜色变量与不带：键集相同", not only_a and not only_b,
          {"only_dirty": only_a, "only_clean": only_b})
    check("带颜色变量与不带：同名键取值相同", not diff, diff)

    # ── 4. 行为级正反两态（探针有效性自证）─────────────────────────
    got, rc, out = _probe(env_a)
    check("套件环境里显式 truecolor 仍是 truecolor", rc == 0 and got == "truecolor",
          "rc=%s first=%r out=%s" % (rc, got, out[-300:]))

    neg = dict(env_a)
    neg["NO_COLOR"] = "1"
    got_neg, rc_neg, out_neg = _probe(neg)
    check("负向对照：塞回 NO_COLOR 后同一探针返回 none",
          rc_neg == 0 and got_neg == "none",
          "rc=%s first=%r out=%s" % (rc_neg, got_neg, out_neg[-300:]))

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("跑测环境去污染测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
