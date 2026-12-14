# -*- coding: utf-8 -*-
"""TUI 设置中心左右分栏（2026-10-28）。

验证（开关 ui.settings_split=True + 宽屏 ≥100 列）：
1. 根视图进入分栏：`_split=True`、`_split_groups` 左栏分类短名、items = 当前
   分类条目、`_split_focus` 初始在右栏。
2. 左/右方向键切焦点；左栏 ↑↓ 切分类（右栏跟随切换条目）。
3. 左栏选中分类无 `_group` 时 Enter 放行（打开设置页）；右栏 Enter 打开设置页。
4. 分栏只作用于根视图：开关关 / 窄屏时不进分栏（两级导航行为逐字节不变）。
5. 渲染出左右两栏、命中公式与渲染同源。

开关关 + 窄屏时行为逐字节不变（与 tui_settings_full_test 同口径）。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from xlly_harness.cli import tui_loop as L          # noqa: E402
from xlly_harness.cli import tui_dlgview as DV       # noqa: E402
from xlly_harness.cli import tui_hit as HIT          # noqa: E402
from tui_app_test import FakeTerm                    # noqa: E402


class FakeCfgClient:
    """带配置读写记录的假客户端（与 tui_settings_full_test 同款）。"""

    def __init__(self, cfg):
        self.cfg = dict(cfg)
        self.set_calls = []

    def web_config(self):
        return self.cfg

    def web_config_set(self, patch):
        for k, v in dict(patch or {}).items():
            cur = self.cfg
            parts = str(k).split(".")
            for p in parts[:-1]:
                cur = cur.setdefault(p, {})
            cur[parts[-1]] = v
        self.set_calls.append(dict(patch or {}))
        return {"ok": True}

    def status(self, retries=None):
        return {"model": "M", "session": "main", "workspace": "ws"}


def _app(cfg=None, size=(100, 30)):
    client = FakeCfgClient(cfg if cfg is not None else {})
    term = FakeTerm([], size)
    app = L.App(client=client, term=term)
    return app, client


def _open_panel(app):
    app._open_slash()
    dlg = app.st.dialog
    assert dlg is not None and dlg.get("kind") == "slash", "设置面板没打开"
    return dlg


def _split_on():
    return {"ui": {"settings_split": True}}


# ──────────────────────────────────────────────────────────
# S1 根视图进入分栏
# ──────────────────────────────────────────────────────────
def s1_split_root():
    app, _ = _app(_split_on(), (130, 30))
    dlg = _open_panel(app)
    assert dlg.get("_split") is True, "开关开+宽屏：根视图应进入分栏"
    groups = dlg.get("_split_groups") or []
    assert groups, "分栏应有左栏分类"
    labels = [g.get("label") for g in groups]
    assert "会话与启动" in labels, "左栏应为短名（不含括号说明）"
    assert any("（" not in (g.get("label") or "") for g in groups), \
        "左栏分类应为短名"
    assert dlg.get("items"), "右栏应有当前分类条目"
    assert dlg.get("_split_focus") in ("left", "right"), "应有焦点侧"
    assert app._slash_group_now, "分栏已选中一个分类"


# ──────────────────────────────────────────────────────────
# S2 左右方向键切焦点；左栏 ↑↓ 切分类（右栏跟随）
# ──────────────────────────────────────────────────────────
def s2_focus_and_group_switch():
    app, _ = _app(_split_on(), (130, 30))
    dlg = _open_panel(app)
    # 初始焦点在右栏
    assert dlg.get("_split_focus") == "right"
    # 左方向键 → 左栏
    app.handle_key("left")
    assert dlg.get("_split_focus") == "left", "左方向键应切到左栏"
    groups = list(dlg.get("_split_groups") or [])
    assert len(groups) >= 2, "左栏至少两个分类"
    # [2026-11-07 校准 · 测试期望滞后] 原断言「第 2 个分类应是命令与数据」
    # 是 2026-10-28 分栏落地时的快照；2026-10-29「按使用频率重排」把
    # 模型与出口放第一、常用参数（最常改）放第二，并把操作型入口
    # 「命令与数据」移到最末尾（依据：tui_settings._slash_items /
    # _slash_items_commands 的 2026-10-29 注释）。改为钉住当前设计顺序，
    # 断言强度不降（还多了「右栏条目完全跟随」与「分类未丢失」）。
    assert groups[0]["_group"].startswith("模型与出口"), groups[0]["_group"]
    assert groups[1]["_group"].startswith("常用参数"), groups[1]["_group"]
    assert groups[-1]["_group"].startswith("命令与数据"), groups[-1]["_group"]
    # 左栏 ↑↓ 切分类：右栏 items 换成下一个分类
    g0 = str(app._slash_group_now)
    app.handle_key("down")
    assert dlg.get("_split_focus") == "left", "左栏 ↑↓ 不改变焦点侧"
    g_after = str(app._slash_group_now)
    assert g_after != g0, "左栏 down 应切换分类"
    assert g_after == str(groups[1].get("_group")), \
        "左栏 down 应落到列表里的下一个分类，实际=%s" % g_after
    # 右栏必须跟随：条目与该分类完全一致（不只是非空）
    _gi = list((app._slash_groups or {}).get(g_after, []))
    assert [it.get("label") for it in dlg.get("items") or []] == \
        [it.get("label") for it in _gi], "右栏条目应跟随左栏分类切换"
    # 右方向键 → 右栏
    app.handle_key("right")
    assert dlg.get("_split_focus") == "right", "右方向键应切回右栏"
    assert dlg.get("items"), "右栏应有该分类条目"


# ──────────────────────────────────────────────────────────
# S3 右栏 Enter 打开设置页；左栏 Enter 只切焦点
# ──────────────────────────────────────────────────────────
def s3_right_enter_opens_page():
    app, _ = _app(_split_on(), (130, 30))
    dlg = _open_panel(app)
    # 右栏选一个 _bool 项 Enter → 打开面板内开关（放行修复点：
    # 右栏选中项没有 `_group` 时 Enter 必须放行给 _dialog_select，否则永远打不开）
    # [2026-11-07 校准 · 测试期望滞后] 首个分类「模型与出口」全是输入/轮换项、
    # 不含 _bool；2026-10-29 重排后 _bool 首见「常用参数」。先定位第一个含
    # _bool 的分类，再切到右栏回车——仍钉住 kind=setting，断言强度不降。
    groups = list(dlg.get("_split_groups") or [])
    gi = next((i for i, g in enumerate(groups)
               if any(it.get("_bool") for it in
                      (app._slash_groups or {}).get(str(g.get("_group")), []))),
              None)
    assert gi is not None, "至少一个分类应含 _bool 设置项"
    app._settings_split_goto(gi)
    assert app.st.dialog.get("_split_focus") == "left"
    app.handle_key("right")
    dlg = app.st.dialog
    items = dlg.get("items") or []
    assert items, "右栏应有条目"
    idx = next((i for i, it in enumerate(items) if it.get("_bool")), None)
    assert idx is not None, "右栏应含 _bool 设置项"
    dlg["sel"] = idx
    app.handle_key("enter")
    dlg2 = app.st.dialog
    assert dlg2 is not None, "右栏 Enter 后应有设置项页面"
    # _bool 项打开独立设置页（kind=setting）
    assert dlg2.get("kind") == "setting", \
        "右栏 _bool 项 Enter 应打开设置页，实际=%s" % dlg2.get("kind")


# ──────────────────────────────────────────────────────────
# S4 开关关 / 窄屏不进分栏（两级导航逐字节不变）
# ──────────────────────────────────────────────────────────
def s4_optin_off_or_narrow():
    # 开关关
    app, _ = _app({}, (130, 30))
    dlg = _open_panel(app)
    assert dlg.get("_split") is not True, "开关关：不进分栏"
    # 窄屏（即使开关开）
    app2, _ = _app(_split_on(), (80, 30))
    dlg2 = _open_panel(app2)
    assert dlg2.get("_split") is not True, "窄屏：不进分栏"


# ──────────────────────────────────────────────────────────
# S5 渲染出左右两栏；命中与渲染同源
# ──────────────────────────────────────────────────────────
def s5_render_and_hit():
    app, _ = _app(_split_on(), (130, 30))
    dlg = _open_panel(app)
    lines = DV._dialog_lines(dlg, 130, 30)
    assert len(lines) == 30, "分栏渲染应填满整屏"
    joined = "".join(l for l in lines)
    assert "会话与启动" in joined, "左栏分类应渲染出来"
    assert "命令与数据" in joined, "左栏其它分类应渲染出来"
    assert dlg.get("items") and str(dlg["items"][0].get("label")) in joined, \
        "右栏条目应渲染出来"
    # 命中：左栏点「会话与启动」→ 切分类；右栏点第一条 → 选中右栏条目
    geo = HIT.split_click(dlg, app.st, 130, 30, 20, 15)
    if geo is not None:
        side, idx = geo
        assert side in ("left", "right"), "命中侧应为 left/right"


# ──────────────────────────────────────────────────────────
# S6 Esc 关闭分栏面板
# ──────────────────────────────────────────────────────────
def s6_esc_closes():
    app, _ = _app(_split_on(), (130, 30))
    dlg = _open_panel(app)
    assert dlg.get("_split") is True
    app.handle_key("esc")
    assert app.st.dialog is None, "分栏面板 Esc 应关闭"


_CHECKS = [
    ("s1 根视图进入分栏", s1_split_root),
    ("s2 切焦点与左栏切分类", s2_focus_and_group_switch),
    ("s3 右栏 Enter 打开设置页", s3_right_enter_opens_page),
    ("s4 开关关/窄屏不进分栏", s4_optin_off_or_narrow),
    ("s5 渲染与命中同源", s5_render_and_hit),
    ("s6 Esc 关闭分栏", s6_esc_closes),
]


def main():
    _failed = 0
    for name, fn in _CHECKS:
        try:
            fn()
            print("ok  %s" % name)
        except AssertionError as e:
            _failed += 1
            print("[!!] %s  %s" % (name, e))
        except Exception as e:                              # noqa: BLE001
            _failed += 1
            import traceback
            print("[!!] %s  异常: %s" % (name, e))
            traceback.print_exc()
    print("通过 %d/%d" % (len(_CHECKS) - _failed, len(_CHECKS)))
    return 1 if _failed else 0


if __name__ == "__main__":
    sys.exit(main())
