# -*- coding: utf-8 -*-
"""渲染入口不许被"模型乱给的块"弄崩（低级 bug：AttributeError）。

为什么（2026-10-18 三端审计发现）：
  `rich.render_block` 是**多层猴补丁链**（v1→v5 + rich_advanced.install()）。
  最后一层 `rich_advanced` 的包装是"先 dispatch(block)，失败再回退 prev"，
  而 `dispatch` 第一句就是 `block.get("type")` —— 传进来的不是 dict 时**直接崩**，
  连 rich 里那道 `isinstance` 守卫（给出"无效块"友好提示）都轮不到。

  render_block 的输入来自模型输出的 styled 块，模型给字符串/列表完全可能；
  一崩就是整轮渲染中断。本用例钉住：**任何输入都必须返回字符串，不许抛**。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = __import__("tempfile").mkdtemp(prefix="xlly_render_")

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def _try_render(fn, block):
    try:
        out = fn(block)
        return True, out, ""
    except Exception as e:                                       # noqa: BLE001
        return False, "", "%s: %s" % (type(e).__name__, e)


def main():
    import xlly_harness.cli.rich as R

    print("=" * 62)
    print("渲染入口：任何输入都不许抛（模型输出不可信）")
    print("=" * 62)

    print()
    print("1. 非 dict 输入：必须给可读提示，不许 AttributeError")
    for bad in ("just a string", None, 123, ["a", "b"], ("t",), 3.14, True):
        ok, out, err = _try_render(R.render_block, bad)
        check("render_block(%r) 不抛" % (bad,), ok, err)
        if ok:
            check("render_block(%r) 返回字符串" % (bad,), isinstance(out, str), out)
    ok, out, err = _try_render(R.render_block, "just a string")
    check("非 dict 给出「无效块」提示", ok and "无效块" in str(out),
          (ok, str(out)[:80], err))

    print()
    print("2. 未知块类型：给可读提示，不抛")
    ok, out, err = _try_render(R.render_block, {"type": "no_such_type_xyz"})
    check("未知类型不抛", ok, err)
    check("未知类型提示含类型名", ok and "no_such_type_xyz" in str(out),
          str(out)[:100])

    print()
    print("3. 空 dict / 缺 type：不抛（按 text 处理）")
    for blk in ({}, {"text": "hi"}, {"type": "text"}):
        ok, out, err = _try_render(R.render_block, blk)
        check("render_block(%r) 不抛" % (blk,), ok, err)

    print()
    print("4. 正常块仍能渲染（链没被我改坏）")
    cases = [
        {"type": "text", "text": "hello"},
        {"type": "code", "text": "print(1)", "lang": "python"},
        {"type": "next_steps", "items": ["a", "b"]},
        {"type": "hr"},
        {"type": "table", "headers": ["a"], "rows": [["1"]]},
    ]
    for blk in cases:
        ok, out, err = _try_render(R.render_block, blk)
        check("正常块 %r 渲染成功" % blk.get("type"), ok, err)
        check("正常块 %r 有输出" % blk.get("type"), ok and bool(str(out).strip()), out)

    print()
    print("5. 包装链完整性：install 之后仍是 callable 且逐层可回退")
    check("render_block 可调用", callable(R.render_block))
    check("高级层已安装（模块已加载）",
          any(k.endswith("cli.rich_advanced") for k in sys.modules),
          [k for k in sys.modules if "rich" in k][:5])

    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("渲染入口健壮性测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
