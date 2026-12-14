# -*- coding: utf-8 -*-
"""界面交互修复回归：历史 meta / 弹窗滚轮 / 点外部关闭。

[2026-10-24 用户反馈]
  1. 历史对话最后一行「Build · 模型」会消失；
  2. 命令面板滚轮滚不动；
  3. 非全屏弹窗点面板外应直接关闭；
  4. 打开命令面板偶发卡顿（后台预排版分片/弹窗期间不抢线程）。

运行：python tests/tui_ui_fixes_test.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

os.environ["XLLY_FORCE_COLOR"] = "1"
os.environ.setdefault("COLORTERM", "truecolor")

from _testpath import ROOT as _R  # noqa: E402,F401
from xlly_harness.cli import tui_app as V   # noqa: E402
from xlly_harness.cli import tui_hit as HIT  # noqa: E402
from xlly_harness.cli import ui_spec as U   # noqa: E402
from tui_app_test import _app               # noqa: E402

FAILS = []
HIST = {"messages": [
    {"role": "user", "content": "上一轮的活"},
    {"role": "assistant", "content": "已经修好了"},
]}


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def main():
    print("\n[T1] 历史回放补回 Build · 模型 meta")
    app, client, _t = _app()
    app.events.put(("_connected", {"client": client, "alive": True,
                                   "history": HIST, "auto_session": ""}))
    app.pump()
    ast = [m for m in app.st.msgs if m.kind == "assistant"]
    check("回放出助手消息", bool(ast), len(ast))
    check("助手消息带 meta", bool(ast and ast[-1].meta), ast and ast[-1].meta)
    check("meta 含 Build/模型",
          bool(ast and "Build" in str(ast[-1].meta)), ast and ast[-1].meta)
    frame = "\n".join(U.plain(x) for x in V.render_frame(app.st, 100, 30))
    check("画面上有 Build meta 行", "Build" in frame)

    print("\n[T2] 命令面板滚轮可翻")
    app2, _c2, _t2 = _app()
    app2.st.msgs = [V.Msg("user", "hi")]
    app2._open_all_commands()
    before = int(app2.st.dialog.get("_view_start") or 0)
    for _ in range(3):
        app2.handle_key(("wheel_down", 10, 10))
    after = int(app2.st.dialog.get("_view_start") or 0)
    check("滚轮改变面板视口", after > before, (before, after))
    check("滚轮不会滚动背后对话", app2.st.view_top == 0, app2.st.view_top)

    print("\n[T3] 非全屏弹窗点外部关闭")
    app3, _c3, _t3 = _app()
    app3.st.msgs = [V.Msg("user", "hi")]
    app3._open_all_commands()
    rect = V.dialog_outer_rect(app3.st.dialog, app3.st, 100, 30)
    check("算得出面板矩形", rect is not None, rect)
    if rect:
        check("面板上方点是外部", rect[1] > 1, rect)
        app3.handle_key(("mouse_click", 10, 1))
        check("点外部后面板关闭", app3.st.dialog is None, app3.st.dialog)

    print("\n[T4] 全屏设置面板不因点外部被关掉")
    app4, _c4, _t4 = _app()
    app4.st.msgs = [V.Msg("user", "hi")]
    app4.handle_key("ctrl+p")
    dlg = app4.st.dialog
    rect4 = V.dialog_outer_rect(dlg, app4.st, 100, 30) if dlg else None
    check("设置面板仍是打开状态", bool(dlg) and dlg.get("kind") == "slash",
          dlg and dlg.get("kind"))
    check("设置面板无外部矩形（全屏/不猜）", rect4 is None, rect4)

    print("\n[T5] 设置项点击/回车后不跳回第一个（页面化后：应用/返回仍停在原项）")
    app5, _c5, _t5 = _app()
    app5.st.msgs = [V.Msg("user", "hi")]
    app5.handle_key("ctrl+p")
    dlg5 = app5.st.dialog
    # [2026-10-25 两级导航] 先进「会话与启动」组再操作
    _gi5 = next(i for i, it in enumerate(dlg5["items"])
                if str(it.get("label") or "") == "会话与启动（切换·新建·续接）")
    dlg5["sel"] = _gi5
    app5.handle_key("enter")
    dlg5 = app5.st.dialog
    labels5 = [it.get("label") for it in dlg5["items"]]
    idx5 = labels5.index("自动接续会话")
    dlg5["sel"] = idx5
    app5.handle_key("enter")
    # [2026-10-26 设置页化] 回车先打开该项独立页面
    page5 = app5.st.dialog or {}
    check("回车打开该项设置页",
          page5.get("kind") == "setting"
          and "自动接续会话" in str(page5.get("title") or ""),
          page5.get("title"))
    _off5 = next(i for i, x in enumerate(page5.get("items") or [])
                 if x.get("_pact") == "bool" and x.get("_value") is False)
    page5["sel"] = _off5
    app5.handle_key("enter")
    dlg6 = app5.st.dialog
    kept = (dlg6 and dlg6.get("kind") == "slash"
            and dlg6["items"][dlg6["sel"]].get("label") == "自动接续会话")
    check("应用后返回仍停在原项", bool(kept),
          (dlg6 or {}).get("items", [{}])[(dlg6 or {}).get("sel", 0):][:1])

    # 鼠标点击同一项：打开该项页面，Esc 返回后仍停在原项
    app6, _c6, _t6 = _app()
    app6.st.msgs = [V.Msg("user", "hi")]
    app6.handle_key("ctrl+p")
    # [2026-10-25 两级导航] 先进「会话与启动」组
    _gi6 = next(i for i, it in enumerate(app6.st.dialog["items"])
                if str(it.get("label") or "") == "会话与启动（切换·新建·续接）")
    app6.st.dialog["sel"] = _gi6
    app6.handle_key("enter")
    # [2026-11-10 病因，勿随手改回去] 这里原先写死 `("mouse_click", 4, row)`：
    # 先按渲染文本找到行，再拿 x=4 硬点。设置中心是**全屏单栏**面板（`_split`
    # 为 None，不是左右分栏），正文左侧还有外边距，x=4 落在对话框之外 ——
    # `dialog_click_index` 对该列返回 None，点击什么都没发生，于是「鼠标点击
    # 打开该项设置页」红。测试不许再用像素坐标猜落点：落点必须由命中函数
    # 自己认定。先在命中口径里断言「这一点归属该条目」，再取该条目的实际
    # 可点坐标；在测试里重算几何 = 与生产逻辑各抄一份，迟早一起漂。
    _dlg6 = app6.st.dialog
    _idx6 = [it.get("label") for it in _dlg6["items"]].index("自动接续会话")
    _pt6 = HIT.dialog_item_point(_dlg6, app6.st, 100, 30, _idx6)
    check("条目落点可查且归属 = 该下标",
          _pt6 is not None
          and HIT.dialog_click_index(_dlg6, app6.st, 100, 30,
                                     _pt6[0], _pt6[1]) == _idx6,
          _pt6)
    if _pt6:
        app6.handle_key(("mouse_click", _pt6[0], _pt6[1]))
    dlg7 = app6.st.dialog
    check("鼠标点击打开该项设置页",
          bool(dlg7) and dlg7.get("kind") == "setting"
          and "自动接续会话" in str(dlg7.get("title") or ""),
          dlg7 and dlg7.get("title"))
    app6.handle_key("esc")
    dlg7 = app6.st.dialog
    check("Esc 返回后仍停在原项",
          bool(dlg7 and dlg7.get("kind") == "slash"
               and dlg7["items"][dlg7["sel"]].get("label") == "自动接续会话"),
          dlg7 and dlg7["items"][dlg7["sel"]].get("label"))

    print("\n[T6] 档位设置页：面包屑 + 全部档位 + 当前值 + 选完回设置原项")
    app7, _c7, _t7 = _app()
    app7.st.msgs = [V.Msg("user", "hi")]
    app7.handle_key("ctrl+p")
    dlg7 = app7.st.dialog
    # [2026-10-25 两级导航] 先进「模型与生成」组
    _gi7 = next(i for i, it in enumerate(dlg7["items"])
                if str(it.get("label") or "") == "模型与出口（模型名·Base URL·API Key·协议）")
    dlg7["sel"] = _gi7
    app7.handle_key("enter")
    dlg7 = app7.st.dialog
    labels7 = [it.get("label") for it in dlg7["items"]]
    dlg7["sel"] = labels7.index("思考档位")
    app7.handle_key("enter")
    ch = app7.st.dialog
    check("打开档位设置页", bool(ch) and ch.get("kind") == "setting",
          ch and ch.get("kind"))
    check("面包屑含设置与项",
          bool(ch) and str(ch.get("title") or "").startswith("设置 › ")
          and "思考档位" in str(ch.get("title") or ""),
          ch and ch.get("title"))
    check("设置页首行是返回上一级",
          bool(ch) and bool((ch.get("items") or [{}])[0].get("_pact") == "back"))
    _opts = [x for x in (ch.get("items") or [])
             if x.get("_pact") == "option"]
    check("页面列出全部档位 + 自定义",
          len(_opts) == 6 and str(_opts[-1].get("label")) == "自定义…",
          [x.get("label") for x in _opts])
    check("当前值被标出",
          any(str(it.get("label")).startswith("✓") for it in _opts),
          [it.get("label") for it in _opts])
    _hi = next(i for i, x in enumerate(ch["items"])
               if str(x.get("label") or "").endswith("最高"))
    ch["sel"] = _hi
    app7.handle_key("enter")
    check("选完回设置页面且停在原项",
          bool(app7.st.dialog) and app7.st.dialog.get("kind") == "slash"
          and app7.st.dialog["items"][app7.st.dialog["sel"]].get("label") == "思考档位",
          app7.st.dialog and app7.st.dialog["items"][app7.st.dialog["sel"]].get("label"))
    app7.handle_key("enter")
    check("再次打开设置页", (app7.st.dialog or {}).get("kind") == "setting")
    app7.handle_key("esc")
    check("Esc 只关设置页、设置面板还在",
          bool(app7.st.dialog) and app7.st.dialog.get("kind") == "slash")

    print("\n[T7] 免费模型池下线 + 模型切换失败不误报")
    from xlly_harness import models_catalog as MC
    check("目录已移除 OpenCode 免费池", "opencode" not in MC.BUILTIN,
          [k for k in MC.BUILTIN if "opencode" in k])
    check("免费模型查不到", MC.get_model("deepseek-v4.1-flash-free") is None,
          MC.get_model("deepseek-v4.1-flash-free"))

    import xlly_harness.cli.slash_commands as SC
    app8, _c8, _t8 = _app()
    app8.st.model = "DeepSeek-V4.1-Flash"
    app8._show_models({"providers": [{"key": "deepseek", "label": "DeepSeek 官方",
                                      "models": [{"name": "DeepSeek-V4.1-Flash"}]}]})
    _it = (app8.st.dialog.get("items") or [{}])[0]
    check("选择器标出当前模型", str(_it.get("label")).startswith("✓"),
          _it.get("label"))
    check("当前模型注记", "当前" in str(_it.get("note") or ""), _it.get("note"))

    app8.st.model = "DeepSeek V4.1 Flash（免费）"
    app8._show_models({"providers": [{"key": "deepseek", "label": "DeepSeek 官方",
                                      "models": [{"name": "DeepSeek-V4.1-Flash"}]}]})
    _it2 = (app8.st.dialog.get("items") or [{}])[0]
    check("旧免费模型不在目录时明确提示",
          "不在目录" in str(_it2.get("label")), _it2.get("label"))

    app9, _c9, _t9 = _app()
    app9.st.model = "DeepSeek-V4.1-Flash"
    _orig = SC.run_command_capture

    def _fail(*a, **k):
        return "目录里没找到 nope"

    SC.run_command_capture = _fail
    try:
        app9._apply_model("nope")
    finally:
        SC.run_command_capture = _orig
    check("切换失败不改 st.model", app9.st.model == "DeepSeek-V4.1-Flash",
          app9.st.model)

    print("\n[T8] 大屏侧栏默认 + 设置新增选项")
    app10, _c10, _t10 = _app()
    app10.st.msgs = [V.Msg("user", "hi")]
    app10.handle_key("ctrl+p")
    # [2026-10-25 两级导航] 顶层是组列表：收集全部组子页 label
    _all_labels = {str(it.get("label") or "")
                   for _gn, _gi in (app10._slash_groups or {}).items()
                   for it in _gi}
    for want in ("保留最近消息", "重试次数", "工具超时",
                 "侧栏大屏自动展开", "侧栏自动展开阈值", "换行宽度",
                 "确认超时"):
        check("设置包含：%s" % want, want in _all_labels)
    app10.st.dialog = None

    app11, _c11, term11 = _app(size=(180, 40))
    # [2026-10-22] 侧栏改为有内容才展开
    app11.st.sidebar_data = {"plan": {"goal": "测试"}}
    term11._size = (180, 40)
    app11._auto_sidebar()
    check("大屏默认展开侧栏", app11.st.sidebar is True)
    _orig_cfg = app11._cfg_get

    def _off_cfg():
        c = dict(_orig_cfg() or {})
        ui = dict(c.get("ui") or {})
        ui["sidebar_auto_wide"] = False
        c["ui"] = ui
        return c

    app11._cfg_get = _off_cfg
    app11.st.sidebar = False
    app11._auto_sidebar()
    check("关闭自动展开后大屏也不开", app11.st.sidebar is False)
    app11._cfg_get = _orig_cfg

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("界面交互修复测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
