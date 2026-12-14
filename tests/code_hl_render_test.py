#!/usr/bin/env python3
"""代码高亮回归测试：思考区用灰调 muted、正文用亮调 bright。

为什么要有它：
    高亮是纯显示层，写错了不会报错、只会「难看」；而且思考区和正文走的是
    两条完全不同的渲染路径（前者逐行折行直印，后者入队后整块渲染），
    必须分别断言，否则改了一边另一边静默失效。

同时断言「内容不被改动」——加颜色绝不能吃掉或改写源码文本。
"""
import io
import os
import re
import sys
import contextlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 必须在 import rich 之前设：rich._COLOR_OK 是模块导入时由 ui.color_enabled()
# 算好的，而本测试用重定向捕获输出（stdout 不是 tty），不强制开启彩色的话
# render_rich 会把 ANSI 全剥掉，正文那半边就永远测不到颜色。
os.environ["XLLY_FORCE_COLOR"] = "1"

from xlly_harness.state import STATE
import xlly_harness.cli.repl as R
import xlly_harness.cli.session_loop as SL

ANSI = re.compile(r"\x1b\[[0-9;]*m")

# 配色锚点（与 code_hl.PALETTES 对应）
BRIGHT_KW = "\033[38;5;213m"   # 正文关键字：亮品红
BRIGHT_STR = "\033[38;5;120m"  # 正文字符串：亮绿
MUTED_KW = "\033[38;5;103m"    # 思考关键字：灰紫
MUTED_STR = "\033[38;5;108m"   # 思考字符串：灰绿

THINK_CODE = '```python\ndef add(a, b):\n    # 求和\n    return "结果"\n```'
BODY_CODE = '```python\ndef mul(a, b):\n    return f"{a} * {b}"   # 相乘\n```'


class FakeClient:
    def chat(self, text, session=None, goal_auto=False):
        return {"ok": True, "turn_id": "hl-t1"}

    def stream(self, turn_id, timeout=600, poll_interval=0.2, on_idle=None):
        yield "reasoning", {"text": THINK_CODE + "\n"}
        yield "thinking_done", {"text": "思考完成"}
        yield "content", {"text": "说明文字\n" + BODY_CODE + "\n"}
        yield "end", {"turn_id": turn_id, "status": "ok"}

    def steer(self, *a):
        return {"ok": True}

    def answer(self, *a):
        return {"ok": True}

    def interrupt(self, *a):
        return {"ok": True}


def main():
    fails = []
    tmp_session = "hl_verify_tmp"
    old_session = STATE.get("session")
    STATE["session"] = tmp_session

    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            SL._run_turn(FakeClient(), "测试代码高亮")
    except Exception as e:
        import traceback
        traceback.print_exc()
        fails.append("_run_turn 抛异常: %s" % e)
    finally:
        STATE["session"] = old_session
        for p in (
            os.path.join(os.path.expanduser("~"), ".xlly_harness", "sessions",
                         "default", tmp_session + ".json"),
            os.path.join(os.path.expanduser("~"), ".xlly_harness", "sessions",
                         tmp_session + ".json"),
        ):
            if os.path.exists(p):
                os.remove(p)

    out = buf.getvalue()
    plain = ANSI.sub("", out)

    def check(name, cond, extra=""):
        print("  %-34s %s %s" % (name, "[ok]" if cond else "[!!]", extra))
        if not cond:
            fails.append(name)

    # 1) 思考区：muted 配色
    check("思考区用灰调关键字色", MUTED_KW in out)
    check("思考区用灰调字符串色", MUTED_STR in out)
    # 2) 正文：bright 配色
    check("正文用亮色关键字色", BRIGHT_KW in out)
    check("正文用亮色字符串色", BRIGHT_STR in out)
    # 3) 两种配色都出现（说明确实分了场景，而不是只染了一边）
    check("思考与正文配色不混同", MUTED_KW in out and BRIGHT_KW in out)
    # 4) 内容完整性：加色不能改文本
    check("思考区代码文本未被改动", "def add(a, b):" in plain and "# 求和" in plain)
    check("正文代码文本未被改动",
          "def mul(a, b):" in plain and 'return f"{a} * {b}"' in plain)
    # [CLI 输出规范 v1] 正文代码块不再显示 ``` 围栏行：换成「▸ 语言」徽标
    # + 左侧行号栏；思考区仍是低干扰流，围栏行原样保留。
    check("正文代码块带语言徽标", "▸ python" in plain or "> python" in plain)
    check("正文代码行有行号栏", "┆" in plain)
    # [CLI 输出规范 v1.1] 思考区代码改为迷你代码块：围栏行换成 ▸ 语言
    check("思考区代码有语言徽标", "▸ python" in plain)
    check("思考区代码有行号栏", "┆" in plain)
    check("思考区不再打印围栏行", "```python" not in plain)
    print()
    if fails:
        print("结果：失败 %d 项 -> %s" % (len(fails), ", ".join(fails)))
        return 1
    print("结果：全部通过——思考灰调 / 正文亮调，内容完整")
    return 0


if __name__ == "__main__":
    sys.exit(main())
