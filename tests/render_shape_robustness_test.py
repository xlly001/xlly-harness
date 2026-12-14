# -*- coding: utf-8 -*-
"""输出链路健壮性：坏形状的块不许崩，提示词列的类型必须渲染器认识。

背景（2026-10-18 输出链路专项审查）：
  · 提示词在 49 个块类型里推荐模型用块，但**只写了名字、没写形状**；
    模型给错形状（columns 收到 int、compare 收到 str）时渲染器直接抛
    TypeError/AttributeError —— 而分发层没有隔离，**一个坏块会打断整段输出**。
  · 修法：分发层单块异常隔离（降级成一行可见错误）+ columns/compare 形状容错。
本用例钉住：
  1. 所有块类型 × 一批坏形状：render_block 不许抛，必须返回字符串；
  2. columns/compare 的常见错形状要"能渲染"（而不是只能报错）；
  3. 提示词【块类型】里推荐的类型必须全部在 KNOWN_TYPES 里（否则模型照写就未知块）。
"""
import atexit
import io
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_render_shape_")
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


BAD_DICTS = (
    {"text": 0}, {"text": [1, 2]}, {"items": 0}, {"items": "x"},
    {"cols": 0}, {"cols": "x"}, {"columns": 1}, {"left": "x"}, {"right": 1},
    {"rows": "x"}, {"headers": 0}, {"lines": 0}, {"data": "x"},
    {"panels": 0}, {"tasks": 0}, {"value": "x", "max": "y"},
    {"tree": "x"}, {"children": 0}, {"badges": 0}, {"label": 0},
)


def _prompt_types():
    """提示词【输出渲染】里推荐的 render 工具类型（斜杠组拆开）。

    [2026-11-03 修·守卫退化成空] 提示词早已从「styled_output 块类型清单」
    改成「render 工具类型示例」：旧解析锚点（【块类型】…【图形化）已不存在，
    返回空集后 `空集 ⊆ KNOWN_TYPES` 恒真 —— 守卫变成空转。现在解析
    【输出渲染】段里的 `type="..."`，把 `h1/h2/h3`、`ok/warn/err/info`
    这类斜杠组拆成单类型。
    """
    src = io.open(os.path.join(ROOT, "xlly_harness", "agent", "prompt.py"),
                  encoding="utf-8").read()
    m = re.search(r"【输出渲染】([\s\S]*?)(?=\n【|\Z)", src)
    if not m:
        return set()
    names = set()
    for grp in re.findall(r'type="([^"]+)"', m.group(1)):
        for tok in grp.split("/"):
            tok = tok.strip().lower()
            if re.fullmatch(r"[a-z][a-z0-9_]{1,20}", tok):
                names.add(tok)
    return names


def main():
    from xlly_harness.cli import rich as R
    known = set(R.KNOWN_TYPES)

    print("=" * 62)
    print("输出链路健壮性（%d 个块类型 × %d 种坏形状）" % (len(known), len(BAD_DICTS)))
    print("=" * 62)

    print()
    print("1. 坏形状不许抛异常（单块失败只降级，不打断整段）")
    bad = []
    for t in sorted(known):
        for extra in BAD_DICTS:
            blk = {"type": t}
            blk.update(extra)
            try:
                out = R.render_block(blk)
            except Exception as e:                               # noqa: BLE001
                bad.append((t, extra, "%s: %s" % (type(e).__name__, e)))
                continue
            if not isinstance(out, str):
                bad.append((t, extra, "返回值不是字符串：%r" % (out,)))
        # 非 dict 也不能抛
        for weird in (None, 0, "x", [], True):
            try:
                out = R.render_block(weird)
                if not isinstance(out, str):
                    bad.append((t, weird, "非 dict 返回非字符串"))
            except Exception as e:                               # noqa: BLE001
                bad.append((t, weird, "%s: %s" % (type(e).__name__, e)))
    check("没有抛异常/返回非字符串", not bad, bad[:6])

    print()
    print("2. columns / compare 常见错形状要能渲染（不是只能报错）")
    cases = (
        ("columns", {"cols": 2}, ("空",)),
        ("columns", {"cols": [["a", "b"], ["c", "d"]]}, ("a", "c")),
        ("columns", {"cols": "单列文本"}, ("单列文本",)),
        ("compare", {"left": "左值", "right": "右值"}, ("左值", "右值")),
        ("compare", {"left": {"title": "A", "items": ["x"]},
                     "right": {"title": "B", "items": ["y"]}}, ("A", "B")),
    )
    for t, extra, expects in cases:
        blk = {"type": t}
        blk.update(extra)
        try:
            out = R.render_block(blk)
            ok, err = True, ""
        except Exception as e:                                   # noqa: BLE001
            ok, out, err = False, "", "%s: %s" % (type(e).__name__, e)
        check("%s %r 不崩且能渲染" % (t, list(extra)),
              ok and all(x in str(out) for x in expects),
              (err, str(out)[:120]))

    print()
    print("3. 提示词推荐的 render 类型：覆盖工具全部类型（防解析退化成空）")
    from xlly_harness.tools.render_tool import RENDER_TYPES
    pt = _prompt_types()
    check("提示词解析到多个类型（防止退化成空）", len(pt) >= 15, len(pt))
    missing = sorted(set(RENDER_TYPES) - pt)
    check("提示词覆盖 render 工具全部类型", not missing, missing)
    stray = sorted(pt - set(RENDER_TYPES) - set(R.KNOWN_TYPES))
    check("提示词没有推荐不存在的类型", not stray, stray)

    print()
    print("4. styled_output 工具对未知类型仍然拦截（并给出可读提示）")
    from xlly_harness.tools import ensure_loaded
    ensure_loaded()
    from xlly_harness.tools import registry as REG
    fn = REG.TOOL_MAP.get("styled_output")
    if fn is None:
        check("styled_output 已注册", False, "TOOL_MAP 里没有")
    else:
        msg = fn([{"type": "no_such_block_xyz"}])
        check("未知类型被拦下", "非法块类型" in str(msg), str(msg)[:120])
        msg2 = fn([{"type": "title", "text": "正常"}, {"type": "columns", "cols": 2}])
        check("合法类型通过校验", "已渲染" in str(msg2), str(msg2)[:120])

    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("输出链路健壮性测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
