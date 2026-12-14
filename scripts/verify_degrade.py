"""降级验证：模拟「不支持动画/颜色」的终端，确认不崩、输出干净。

指令第四步要求：不跑打包，用 TERM=dumb 一类环境模拟，验证降级逻辑。

跑法：
    python3 scripts/verify_degrade.py

覆盖的场景：
  1) TERM=dumb            —— 老式/受限终端
  2) XLLY_ANIM=off        —— 用户显式关动画
  3) NO_COLOR=1           —— 通用「别上色」约定
  4) XLLY_ANIM_FRAMES=ascii —— 强制 ASCII 帧集
  5) 管道（非 TTY）        —— CI/重定向

判定标准：
  - 子进程退出码为 0（绝不崩）
  - 关闭动画时，stdout/stderr 里不出现 ANSI 转义（\\x1b）
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

SNIPPET = r"""
import sys
from xlly_harness.cli import anim, spinner

# 强制刷新探测缓存：在不同的环境变量下各测一次
anim._CACHE.clear()
print("enabled=%s" % anim.enabled())
print("frames=%r" % anim.frames())
print("fps=%s" % anim.fps())
print("unicode=%s" % anim.unicode_ok())

sp = spinner.Spinner("测试中")
sp.start()
sp.finish(True)
print("spinner_ok=True")
"""

CASES = [
    ("TERM=dumb", {"TERM": "dumb"}),
    ("XLLY_ANIM=off", {"XLLY_ANIM": "off"}),
    ("NO_COLOR=1", {"NO_COLOR": "1"}),
    ("XLLY_ANIM_FRAMES=ascii", {"XLLY_ANIM_FRAMES": "ascii"}),
    ("XLLY_ANIM_FPS=30", {"XLLY_ANIM_FPS": "30"}),
    ("非 TTY（管道）", {}),
]


def run_case(name, env_over, piped=True):
    env = dict(os.environ)
    env.update(env_over)
    env["PYTHONPATH"] = ROOT
    try:
        p = subprocess.run(
            [sys.executable, "-c", SNIPPET],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=30,
        )
    except Exception as e:
        return False, "启动失败: %s" % e, ""

    out = (p.stdout or "") + (p.stderr or "")
    if p.returncode != 0:
        return False, "退出码 %s" % p.returncode, out

    # 关闭动画的两种情形：输出里不该有 ANSI 转义
    off = (env_over.get("XLLY_ANIM") == "off"
           or env_over.get("NO_COLOR") == "1"
           or env_over.get("TERM") == "dumb"
           or piped)
    if off and "\x1b[" in out:
        return False, "关闭动画后仍出现 ANSI 转义", out
    return True, "ok", out


def main():
    print("=" * 56)
    print("降级验证：模拟受限终端 / 关动画 / 管道")
    print("=" * 56)
    bad = 0
    for name, env_over in CASES:
        ok, msg, out = run_case(name, env_over)
        flag = "[ok]" if ok else "[!!]"
        if not ok:
            bad += 1
        print("%s %-26s %s" % (flag, name, msg))
        if not ok:
            print("      输出尾部:", out.strip()[-300:])
    print("-" * 56)
    if bad:
        print("结果：%d 个场景未通过" % bad)
        return 1
    print("结果：全部通过 —— 受限终端不崩、关动画后输出干净")
    return 0


if __name__ == "__main__":
    sys.exit(main())
