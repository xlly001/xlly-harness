"""Z2 回归：自我编辑成功后必须提示「需重启进程生效」。

为什么要守它：`_safe_edit` 只改磁盘源码，**当前进程仍跑旧代码**。少这一句，
模型会把「写盘成功」当成「新行为已生效」。本测试三向：

  · 保存成功（回归已投递）→ 提示必须出现；
  · 保存成功（回归未启动）→ 提示同样必须出现（改动已落盘）；
  · 自检失败→已回滚 → 提示必须**不**出现（没改成功就不该要求重启）。

副作用全部打桩：备份、自检、回归投递都不真跑，只写真临时文件。
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.i18n import LANGS, _MESSAGES, t, load_all_languages  # noqa: E402
from xlly_harness.tools import self_upgrade as SU                      # noqa: E402

KEY = "self_upgrade.restart_required"


def check(name, cond, extra=""):
    if cond:
        print("  [ok] " + name)
    else:
        print("  [!!] " + name + ((" -> " + str(extra)) if extra else ""))
        check.fails += 1


check.fails = 0


class _Patch(object):
    """临时替换 `_backup` / `_sanity` / `_regression_check`，退出时还原。"""

    def __init__(self, sanity=(True, ""), regression=("已投递后台回归", "job-1", True)):
        self.sanity = sanity
        self.regression = regression

    def __enter__(self):
        self.old = (SU._backup, SU._sanity, SU._regression_check, SU._rollback)
        self.rolled = []
        SU._backup = lambda tag="": ("bk-z2-test", "/tmp/xlly-z2")
        SU._sanity = lambda: self.sanity
        SU._regression_check = lambda backup_name="": self.regression
        SU._rollback = lambda name: self.rolled.append(name)
        return self

    def __exit__(self, *exc):
        (SU._backup, SU._sanity,
         SU._regression_check, SU._rollback) = self.old
        return False


def _tmpfile(text="a = 1\n"):
    fd, p = tempfile.mkstemp(suffix=".py")
    os.close(fd)
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    return p


def t_i18n():
    print("\n[1] 多语言：restart 提示 10 语齐全")
    load_all_languages()
    item = _MESSAGES.get(KEY) or {}
    missing = [lang for lang in LANGS if not item.get(lang)]
    check("10 语种无缺项", not missing, missing)
    check("t() 能渲染出文案", t(KEY) != KEY, t(KEY))


def t_saved_with_regression():
    print("\n[2] 保存成功（回归已投递）→ 含重启提示")
    p = _tmpfile()
    try:
        with _Patch():
            _name, msg = SU._safe_edit(p, old_text="a = 1", new_text="a = 2")
        check("返回串含 i18n 渲染后的提示", t(KEY) in msg, msg)
        check("改动确实落盘", open(p, encoding="utf-8").read().strip() == "a = 2")
    finally:
        os.unlink(p)


def t_saved_without_regression():
    print("\n[3] 保存成功（回归未启动）→ 含重启提示")
    p = _tmpfile()
    try:
        with _Patch(regression=("bash 未找到", "未投递", False)):
            _name, msg = SU._safe_edit(p, content="b = 3\n")
        check("返回串含 i18n 渲染后的提示", t(KEY) in msg, msg)
        check("回归未启动仍如实标注", "[回归未验证]" in msg, msg)
    finally:
        os.unlink(p)


def t_rolled_back_no_hint():
    print("\n[4] 自检失败已回滚 → 不得出现重启提示")
    p = _tmpfile()
    try:
        with _Patch(sanity=(False, "compileall 报错")) as pat:
            _name, msg = SU._safe_edit(p, old_text="a = 1", new_text="a = 2")
        check("如实报自检失败", "自检失败已回滚" in msg, msg)
        check("没有要求重启（改动未生效）", t(KEY) not in msg, msg)
        # 回滚本身被真的触发（打桩只记录调用，不碰真实备份目录）
        check("确实调用了 _rollback", pat.rolled == ["bk-z2-test"], pat.rolled)
    finally:
        os.unlink(p)


if __name__ == "__main__":
    t_i18n()
    t_saved_with_regression()
    t_saved_without_regression()
    t_rolled_back_no_hint()
    print()
    if check.fails:
        print("失败 %d 项" % check.fails)
        sys.exit(1)
    print("自我编辑重启提示三向回归全部通过")
