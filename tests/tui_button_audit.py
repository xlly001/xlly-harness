# -*- coding: utf-8 -*-
"""可点击按钮审计：composer 左右按钮 / footer 工作区按钮点下去要有反应。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from xlly_harness.cli import tui_app as V  # noqa: E402
from tui_app_test import _app  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def snap(app):
    st = app.st
    return (str((st.dialog or {}).get("kind") or ""),
            str((st.popup or {}).get("kind") or ""),
            str(st.composer or ""), str(getattr(st, "hint", "") or ""),
            str(getattr(st, "mode", "") or ""),
            str(getattr(st, "agent_mode", "") or ""),
            str(getattr(st, "effort", "") or ""),
            str(getattr(st, "preset", "") or ""),
            str(getattr(st, "permission", "") or ""),
            # [2026-10-31] 「侧栏」按钮的副作用是 sidebar 开关，必须进快照；
            # 窄屏点它会给出 notice（也是有效反馈），所以 msgs 条数也算变化。
            str(bool(getattr(st, "sidebar", False))),
            str(len(getattr(st, "msgs", []) or [])))


def click_xy(app, x, y):
    app.handle_key(("mouse_click", int(x), int(y)))


def _buttons_from_geom(st, cols, rows):
    """按 composer_geom 的命中几何取点击点（多排时每项自带行号）。"""
    geo = V.composer_geom(st, cols, rows)
    out = []
    for action, x0, x1, yy in geo["quick"]:
        out.append(("quick:" + action, (x0 + x1) // 2, int(yy)))
    for action, x0, x1, yy in geo["meta"]:
        out.append(("meta:" + action, (x0 + x1) // 2, int(yy)))
    return out


def _normal_buttons(st, cols, rows):
    return _buttons_from_geom(st, cols, rows)


def _home_buttons(st, cols, rows):
    return _buttons_from_geom(st, cols, rows)


def main():
    cols, rows = 100, 30
    # 有消息状态（主界面）
    app0, _c, _t = _app()
    app0.st.connected = True
    app0.st.msgs = [V.Msg("assistant", "hi")]
    for name, x, y in _normal_buttons(app0.st, cols, rows):
        app, _c, _t = _app()
        _c.web_presets = lambda: {"presets": [{"name": "high", "label": "高档"}]}
        _c.web_presets_apply = lambda name: {"ok": True}
        app.st.connected = True
        app.st.msgs = [V.Msg("assistant", "hi")]
        before = snap(app)
        try:
            click_xy(app, x, y)
            after = snap(app)
            check(name, after != before, (before, after))
        except Exception as e:  # noqa: BLE001
            check(name, False, repr(e))
    # 首页空态
    app0.st.msgs = []
    for name, x, y in _home_buttons(app0.st, cols, rows):
        app, _c, _t = _app()
        _c.web_presets = lambda: {"presets": [{"name": "high", "label": "高档"}]}
        _c.web_presets_apply = lambda name: {"ok": True}
        app.st.connected = True
        before = snap(app)
        try:
            click_xy(app, x, y)
            after = snap(app)
            check("home:" + name, after != before, (before, after))
        except Exception as e:  # noqa: BLE001
            check("home:" + name, False, repr(e))
    # footer 工作区按钮（文件夹路径）—— footer 里唯一可点区域
    app, _c, _t = _app()
    app.st.connected = True
    x0, x1 = V.footer_workspace_span(app.st, cols)
    before = snap(app)
    click_xy(app, (x0 + x1) // 2, rows)
    check("footer:workspace", snap(app) != before, (before, snap(app)))
    # 右侧上下文区是只读信息：点它不该有任何反应
    app2, _c2, _t2 = _app()
    app2.st.connected = True
    _before = snap(app2)
    click_xy(app2, cols - 3, rows)
    check("footer:ctx 只读", snap(app2) == _before, (_before, snap(app2)))
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("按钮审计通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
