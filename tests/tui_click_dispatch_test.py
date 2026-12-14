# -*- coding: utf-8 -*-
"""鼠标单击分发回归：一次物理点击只能产生一次动作。

[2026-10-28 用户反馈]
  · 点「命令」按钮：命令面板闪一下就没了；
  · 进设置中心点一个选项：直接退回对话页。
根因：SGR 终端一次点击发两个事件 —— 按下 `mouse_click` + 抬起
`mouse_release`。按下已经在 `_key_overlays` 里分发了 `_click`，抬起走到
`_mouse_up` 的「没有 press 就按纯点击分发」兜底，又分发一次，等于同一
坐标连点两下：弹窗刚开就被第二下判成「点面板外」关掉；设置项被第二下
重复选中/返回。

本测试锁三件事：
  1. 按下 + 抬起 = 只动作一次（弹窗仍开着）；
  2. 只发抬起的终端（没有 mouse_click）仍能打开弹窗（兼容兜底）；
  3. 设置中心点组 → 点项 → 进设置页 的整条点击链每步只前进一步。

运行：python tests/tui_click_dispatch_test.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

os.environ["XLLY_FORCE_COLOR"] = "1"

from xlly_harness.cli import tui_app as V  # noqa: E402
from xlly_harness.cli import tui_footer_view as F  # noqa: E402
from xlly_harness.cli.tui_hit import sidebar_rail_geometry  # noqa: E402
from tui_app_test import _app  # noqa: E402

FAILS = []


def _safe(s):
    """控制台可能是 GBK：把 '›' 之类不可编码字符替换掉再打印。"""
    try:
        return str(s).encode("gbk", "replace").decode("gbk")
    except Exception:                                    # noqa: BLE001
        return str(s).encode("ascii", "replace").decode("ascii")


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + _safe(name)
          + ("  " + _safe(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def _mk(size=(120, 40)):
    app, client, _term = _app(size=size)
    hist = {"messages": [{"role": "user", "content": "你好"},
                         {"role": "assistant", "content": "在的"}]}
    app.events.put(("_connected", {"client": client, "alive": True,
                                   "history": hist, "auto_session": ""}))
    app.pump()
    return app


def _kind(app):
    return str((app.st.dialog or {}).get("kind") or "")


def _title(app):
    return str((app.st.dialog or {}).get("title") or "")


def _quick_pos(app, action):
    cols, rows = app._size()
    geo = V.composer_geom(app.st, cols, rows)
    for act, x0, x1, yy in geo["quick"]:
        if act == action:
            return (x0 + x1) // 2, int(yy)
    raise AssertionError("找不到 quick 按钮 %r" % action)


def _row_pos(app, want_idx):
    cols, rows = app._size()
    for y in range(1, rows + 1):
        for x in range(3, cols - 2):
            try:
                idx = V.dialog_click_index(app.st.dialog, app.st,
                                           cols, rows, x, y)
            except Exception:                            # noqa: BLE001
                idx = None
            if idx == want_idx:
                return x, y
    return None


def _click(app, pos):
    """模拟真实终端的一次点击：按下 + 抬起。"""
    app.handle_key(("mouse_click", pos[0], pos[1]))
    app.handle_key(("mouse_release", pos[0], pos[1]))


def _conv_region(app, idx=0):
    """对话命中图里属于消息 idx 的第一块区域。"""
    cols, rows = app._size()
    hm = V.conversation_hit_map(app.st, cols, rows)
    for r in hm.regions:
        if r.kind == "conversation" and r.action == str(idx):
            return r
    return None


def _first_sidebar_region(app):
    cols, rows = app._size()
    hm = V.sidebar_hit_map(app.st, cols, rows)
    return hm.regions[0] if hm.regions else None


def main():
    print("\n[T1] 命令按钮：按下 + 抬起后弹窗仍在（不再闪一下就没）")
    app = _mk()
    pos = _quick_pos(app, "commands")
    _click(app, pos)
    check("打开命令面板", _kind(app) == "commands", _kind(app))
    check("抬起后仍开着", _kind(app) == "commands", _kind(app))

    print("\n[T2] 设置按钮：按下 + 抬起后设置中心仍在")
    app = _mk()
    pos = _quick_pos(app, "settings")
    _click(app, pos)
    check("打开设置中心", _kind(app) == "slash", _kind(app))
    check("抬起后仍开着", _kind(app) == "slash", _kind(app))
    check("标题仍是设置", _title(app).startswith("设置"), _title(app))

    print("\n[T3] 只发抬起的终端仍可点开（兼容兜底不丢）")
    app = _mk()
    pos = _quick_pos(app, "commands")
    app.handle_key(("mouse_release", pos[0], pos[1]))
    check("仅抬起也能开弹窗", _kind(app) == "commands", _kind(app))

    print("\n[T4] 设置链：点组 → 点项 → 进设置页，每步只前进一步")
    app = _mk()
    app.handle_key("ctrl+p")
    grp = _row_pos(app, 3)          # 界面与显示
    check("找到组行", grp is not None)
    if grp:
        _click(app, grp)
        check("进组后仍是设置树", _kind(app) == "slash", _kind(app))
        check("进的是界面与显示组", "界面与显示" in _title(app), _title(app))
    item = _row_pos(app, 1)         # 主题
    check("找到设置项行", item is not None)
    if item:
        _click(app, item)
        check("点项后进设置页", _kind(app) == "setting", _kind(app))
        check("页面标题是主题", _title(app).endswith("主题"), _title(app))
    if _kind(app) == "setting":
        # 点「当前值」不该把页面关掉（旧实现第二下会吃掉一次点击）
        val = _row_pos(app, 1)
        if val:
            _click(app, val)
        check("点当前值后页面仍在", _kind(app) == "setting", _kind(app))
        # 点「返回上一级」应回到组列表，而不是一路退回对话
        back = _row_pos(app, 0)
        if back:
            _click(app, back)
        check("返回上一级回到组列表",
              _kind(app) == "slash" and "界面与显示" in _title(app),
              "%s/%s" % (_kind(app), _title(app)))

    print("\n[T5] 对话区按下仍记录 press（拖选/长按路径不受影响）")
    app = _mk()
    cols, rows = app._size()
    g = app._conversation_geom()
    app.handle_key(("mouse_click", g["m"] + 2, 2))
    check("按下记录 press", getattr(app, "_press", None) is not None)
    app.handle_key(("mouse_release", g["m"] + 2, 2))
    check("抬起清掉 press", getattr(app, "_press", None) is None)

    print("\n[T6] A-04 分隔带 `›` 手柄：点它收起侧栏，分隔带空白不再落到条目")
    app = _mk()
    app.st.sidebar = True
    app.st.sidebar_data = {"tasks": ["\u4efb\u52a1A"]}
    cols, rows = app._size()
    _rail = sidebar_rail_geometry(app.st, cols, rows)
    check("侧栏展开且有内容", V._use_side(app.st, cols))
    check("手柄落在中段行", bool(_rail["handle_rows"]),
          sorted(_rail["handle_rows"]))
    item = _first_sidebar_region(app)
    check("侧栏条目命中区存在", item is not None)
    if item is not None:
        app.st.dialog = None
        _click(app, (_rail["item_x0"] - 1, item.y0))   # 分隔带最后一列
        check("点分隔带空白不打开条目", app.st.dialog is None, str(app.st.dialog))
        check("点分隔带空白也不收起侧栏", app.st.sidebar is True)
        _click(app, (item.x0, item.y0))                # 对照：条目仍可点
        check("点侧栏条目仍打开详情", app.st.dialog is not None,
              str(app.st.dialog))
    app.st.dialog = None
    _hy = sorted(_rail["handle_rows"])[0]
    _click(app, (_rail["handle_x"], _hy))
    check("点 `›` 手柄收起侧栏", app.st.sidebar is False, app.st.sidebar)
    check("点手柄不打开侧栏条目", app.st.dialog is None, str(app.st.dialog))

    print("\n[T7] A-06 对话命中区只覆盖正文列：点右侧沟槽不再弹消息菜单")
    # 120 列时正文本来就铺满（content_width 窄屏用满），沟槽只在宽屏出现，
    # 所以这里用 220 列复现「右边一片空白」的场景。
    app = _mk(size=(220, 40))
    cols, rows = app._size()
    reg = _conv_region(app, 0)
    check("找到用户消息命中区", reg is not None)
    if reg is not None:
        check("命中区不再横向铺满整行", reg.x1 < cols, (reg.x0, reg.x1, cols))
        app.st.dialog = None
        _click(app, (reg.x1 + 1, reg.y0))              # 正文右侧沟槽
        check("点右侧沟槽不弹消息菜单", app.st.dialog is None,
              str(app.st.dialog))
        _click(app, ((reg.x0 + reg.x1) // 2, reg.y0))  # 对照：正文内仍可点
        check("点正文内仍弹消息菜单", _kind(app) != "", _kind(app))

    print("\n[T8] A-07 自定义 statusline 顶替 ctx 条：点文字不再弹上下文明细")
    app = _mk()
    app.st.ctx_chars = 120000
    app.st.ctx_budget = 492000
    cols, rows = app._size()
    V.footer_line(app.st, cols)          # 先渲染一次，复现旧代码的宽度缓存
    _ctx = V.footer_ctx_span(app.st, cols)
    check("ctx 条有热区（基线）", _ctx[0] > 0 and _ctx[1] >= _ctx[0], _ctx)
    app.st.dialog = None
    _click(app, ((_ctx[0] + _ctx[1]) // 2, rows))
    check("点 ctx 条弹出上下文明细", _kind(app) != "", _kind(app))

    app.st.statusline = "\u4e13\u6ce8\u6a21\u5f0f"
    V.footer_line(app.st, cols)          # 自定义文字生效后再渲染一次（旧代码会写错缓存）
    _geo = F.footer_geometry(app.st, cols)
    _custom = _geo["custom"]
    check("自定义 statusline 有列范围", _custom[0] > 0, _custom)
    check("ctx 热区已归零（不再按旧进度条宽度算）",
          V.footer_ctx_span(app.st, cols) == (0, 0),
          V.footer_ctx_span(app.st, cols))
    app.st.dialog = None
    _click(app, ((_custom[0] + _custom[1]) // 2, rows))
    check("点自定义文字不弹上下文明细", app.st.dialog is None,
          str(app.st.dialog))

    print("\n" + "=" * 60)
    if FAILS:
        print("鼠标点击分发回归：%d 项失败" % len(FAILS))
        for f in FAILS:
            print("  - " + f)
        return 1
    print("鼠标点击分发回归全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
