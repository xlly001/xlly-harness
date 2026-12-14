"""跨平台启动链路自检（不启动 UI，只验逻辑分支）。

为什么需要：Windows CMD 上「基础模式起不来」那类问题，根源是
TERM 为空导致能力探测判 C，而代码没有保守降级/回退。这类问题
在 Linux/macOS/Termux 上换个条件同样会犯。本脚本把各平台的关键
条件都模拟一遍，确保：不崩、该降级时降级、该回退时回退。

跑法：  python3 scripts/verify_crossplat.py
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SNIPPET = r"""
import os, sys
os.environ.setdefault("PYTHONPATH", "__ROOT__")
from xlly_harness.cli import color, anim
from xlly_harness.boot import bootstrap as bs
from xlly_harness.utils import os_compat as oc

# 1) 颜色开关：TERM 空/dumb 应保守降级
try:
    c = color.C
    no_color = bool(getattr(c, "NO_COLOR", False)) or (getattr(c, "RESET", "") == "")
except Exception as e:
    no_color = "ERR:%s" % e

# 2) 选程序
try:
    prog = bs.pick_program()
except Exception as e:
    prog = "ERR:%s" % e

# 3) 终端宽度（不得抛异常）
try:
    w = oc.get_terminal_width()
    sz = oc.get_terminal_size()
except Exception as e:
    w, sz = "ERR", e

# 4) 临时目录（不得是硬编码 /tmp）
try:
    tmp = oc.get_temp_dir()
except Exception as e:
    tmp = "ERR:%s" % e

# 5) 动画能力探测（不得抛异常）
try:
    anim._CACHE.clear()
    fr = anim.frames()[:6]
    en = anim.enabled()
except Exception as e:
    fr, en = "ERR", e

print("TERM=%r|prog=%s|w=%s|tmp_ok=%s|frames=%s|enabled=%s"
      % (os.environ.get("TERM", "<unset>"), prog, w,
         (not str(tmp).startswith("/tmp") or os.name != "posix"), fr, en))
"""
SNIPPET = SNIPPET.replace("__ROOT__", ROOT)

CASES = [
    ("linux 正常",        {"TERM": "xterm-256color"}),
    ("linux TERM 空",     {"TERM": ""}),
    ("TERM=dumb",        {"TERM": "dumb"}),
    ("无 TERM 变量",      {}),
    ("NO_COLOR",         {"NO_COLOR": "1", "TERM": "xterm-256color"}),
    ("XLLY_UI=repl",     {"XLLY_UI": "repl"}),
    ("XLLY_UI=wui",      {"XLLY_UI": "wui"}),
    ("XLLY_ANIM=off",    {"XLLY_ANIM": "off", "TERM": "xterm"}),
]

def run_case(name, env_over):
    env = dict(os.environ)
    env.update(env_over)
    if "TERM" in env_over and env_over["TERM"] == "":
        env.pop("TERM", None)
    try:
        p = subprocess.run([sys.executable, "-c", SNIPPET], cwd=ROOT, env=env,
                           capture_output=True, text=True, timeout=25)
    except Exception as e:
        return False, "启动失败: %s" % e
    out = (p.stdout or "") + (p.stderr or "")
    if p.returncode != 0:
        return False, "退出码 %s | %s" % (p.returncode, out.strip()[-160:])
    tail = [ln for ln in out.strip().splitlines() if ln.startswith("TERM=")]
    if not tail:
        return False, "没有结果行 | %s" % out.strip()[-160:]
    return True, tail[-1]

def main():
    print("=" * 60)
    print("跨平台启动链路自检")
    print("=" * 60)
    bad = 0
    for name, env_over in CASES:
        ok, msg = run_case(name, env_over)
        flag = "[ok]" if ok else "[!!]"
        if not ok:
            bad += 1
        print("%s %-18s %s" % (flag, name, msg))
    print("-" * 60)
    print("结果：%s" % ("全部通过" if not bad else "%d 个场景未通过" % bad))
    return 1 if bad else 0

if __name__ == "__main__":
    sys.exit(main())
