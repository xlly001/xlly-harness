# -*- coding: utf-8 -*-
"""全量对话框契约：每种 filter kind 都能渲染/关闭，不吐控制字符。"""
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


def main():
    kinds = list(V.FILTER_KINDS)
    for kind in kinds:
        app, _c, _t = _app()
        app.st.connected = True
        _items = [{"label": "选项一", "_v": "1"},
                  {"label": "选项二", "_v": "2"}]
        app.st.dialog = {
            "kind": kind, "title": "契约测试", "sel": 0, "filter": "",
            "items": list(_items), "all": list(_items),
        }
        try:
            frame = V.render_frame(app.st, 100, 30)
            text = "\n".join(frame)
            ok = "\x00" not in text
            check("%s 可渲染" % kind, ok, "NUL" if not ok else "")
        except Exception as e:  # noqa: BLE001
            check("%s 可渲染" % kind, False, repr(e))
            continue
        if kind not in ("palette", "commands"):  # 这两类用输入框内联候选，无独立筛选行
            try:
                fr = V.dialog_filter_row(app.st.dialog, app.st, 100, 30)
                check("%s 有筛选行" % kind, fr is not None, fr)
                if fr is not None:
                    cx = (fr[0] + fr[2]) // 2
                    cy = (fr[1] + fr[3]) // 2
                    app.handle_key(("mouse_click", cx, cy))
                    check("%s 点筛选行聚焦搜索" % kind,
                          bool(app.st.dialog.get("_filter_focus")),
                          app.st.dialog)
            except Exception as e:  # noqa: BLE001
                check("%s 筛选行点击" % kind, False, repr(e))
        try:
            # 条目点击对齐：渲染出来的每一行文字，按行号/列号点击要命中对应条目
            frame = V.render_frame(app.st, 100, 30)
            plain = [V.U.plain(x) for x in frame]
            hit_one = None
            hit_two = None
            for yi, line in enumerate(plain, 1):
                if "选项一" in line and hit_one is None:
                    xi = line.index("选项一") + 1
                    hit_one = V.dialog_click_index(
                        app.st.dialog, app.st, 100, 30, xi, yi)
                if "选项二" in line and hit_two is None:
                    xi = line.index("选项二") + 1
                    hit_two = V.dialog_click_index(
                        app.st.dialog, app.st, 100, 30, xi, yi)
            if hit_one is not None or hit_two is not None:
                check("%s 条目点击对齐" % kind,
                      hit_one == 0 and hit_two == 1,
                      (hit_one, hit_two))
        except Exception as e:  # noqa: BLE001
            check("%s 条目点击对齐" % kind, False, repr(e))
        try:
            _fr2 = V.dialog_filter_row(app.st.dialog, app.st, 100, 30)
            if _fr2:
                app.handle_key(("mouse_click", (_fr2[0] + _fr2[2]) // 2,
                                (_fr2[1] + _fr2[3]) // 2))
            for ch in "选项二":
                app.handle_key(("char", ch))
            items = (app.st.dialog or {}).get("items") or []
            labels = [str(it.get("label") or "") for it in items
                      if isinstance(it, dict)]
            check("%s 搜索过滤" % kind,
                  any("选项二" in x for x in labels)
                  and not any("选项一" in x for x in labels), labels)
        except Exception as e:  # noqa: BLE001
            check("%s 搜索过滤" % kind, False, repr(e))
        try:
            app.handle_key("esc")
            check("%s Esc 关闭" % kind, app.st.dialog is None, app.st.dialog)
        except Exception as e:  # noqa: BLE001
            check("%s Esc 关闭" % kind, False, repr(e))
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("对话框契约测试全部通过（%d kinds）" % len(kinds))
    return 0


if __name__ == "__main__":
    sys.exit(main())
