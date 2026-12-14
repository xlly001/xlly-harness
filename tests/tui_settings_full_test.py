# -*- coding: utf-8 -*-
"""TUI 设置中心补齐 CLI 全量设置（2026-10-24 用户要求）+ 两级导航 + 面板内输入。

验证四件事：
1. 设置中心两级导航：顶层 = 组列表（含手写组 + CLI schema 组），组头回车进组子页、
   「← 返回设置」回组列表；组集合覆盖 setup._ALL_SETTINGS 全部配置键
   （bool/_cycle/_edit 三种交互映射），且无重复 path。
2. `_edit` 自由输入交互走**面板内输入框**：字符进面板顶部输入缓冲（filter 复用），
   Enter 提交按类型转换（int/float）写配置且不回跳顶层（保持组子页）；Esc 只退出编辑。
3. secret 留空不改；无效 int 拦截不写配置。
4. 手写项保留（切换会话/主题/光标样式/权限级别/工作区）。
"""
import io
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# [2026-10-26 挂入 run_quick] 与 audit 套件同一口径：`python tests/xxx.py` 启动时
# sys.path[0] 是 tests/，直接 from tui_app_test 导入假终端；写成 `tests.xxx`
# 依赖命名空间包，在部分 Python/打包环境下会 ImportError。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from xlly_harness.cli import tui_loop as L          # noqa: E402
from xlly_harness.cli import setup as _setup        # noqa: E402
from tui_app_test import FakeTerm                    # noqa: E402


class FakeCfgClient:
    """带配置读写记录的假客户端：web_config 返回固定 config；set 记录并回写。"""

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


def _app(cfg=None):
    client = FakeCfgClient(cfg if cfg is not None else {})
    term = FakeTerm([], (100, 30))
    app = L.App(client=client, term=term)
    return app, client


def _all_keys_from_schema():
    """_ALL_SETTINGS 里全部 (section.key, type)。"""
    out = []
    for _gname, gitems in _setup._ALL_SETTINGS:
        for sec, key, _label, typ, _vals, _desc in gitems:
            path = ("%s.%s" % (sec, key)) if sec else str(key)
            out.append((path, typ))
    return out


def _open_panel(app):
    app._open_slash()
    dlg = app.st.dialog
    assert dlg is not None and dlg.get("kind") == "slash", "设置面板没打开"
    return dlg


def _group_paths(app):
    """收集所有设置页的 path 映射（展开「高级设置」子组，等价 TUI 原生控件）。"""
    _open_panel(app)
    groups = getattr(app, "_slash_groups", None) or {}
    assert groups, "设置面板未生成组缓存"
    from xlly_harness.cli.tui_settings import iter_group_leaves
    mapping, hand_labels, all_labels = {}, set(), set()
    for it in iter_group_leaves(groups):
        all_labels.add(str(it.get("label") or ""))
        for k in ("_bool", "_cycle", "_edit"):
            p = (it.get(k) or {}).get("path")
            if p:
                mapping[str(p)] = it
        for k in ("_toggle_local", "_toggle_term", "_cycle_term"):
            v = it.get(k)
            if v:
                mapping["ui.%s" % str(v)] = it
        if it.get("_cycle_theme"):
            mapping["ui.theme"] = it
        if (not it.get("_cycle")) and (not it.get("_bool")) and (not it.get("_edit")):
            hand_labels.add(str(it.get("label") or ""))
    return mapping, hand_labels, all_labels


def test_top_level_is_group_list():
    """两级导航第 1 级：顶层只列组（组头），不摊平 200 项。"""
    app, _client = _app()
    dlg = _open_panel(app)
    labels = [str(it.get("label") or "") for it in dlg.get("items") or []]
    assert all(it.get("_header") and it.get("_group")
               for it in dlg.get("items") or []), "顶层应是纯组头列表"
    # [2026-10-25 用户要求] schema 自动组不再各自铺顶层，统一收进「高级设置」一组
    assert any("高级设置（全部配置项）" in l for l in labels), "高级设置组没进顶层"
    adv = next(i for i, it in enumerate(dlg["items"])
               if "高级设置（全部配置项）" in str(it.get("label") or ""))
    dlg["sel"] = adv
    app.handle_key("enter")
    sub = (app.st.dialog or {}).get("items") or []
    labels2 = [str(x.get("label") or "") for x in sub]
    # 树第三层：先有子组入口
    # [2026-10-29 层级树重排] 19 个子组按语义合并成 7 个，「连接与模型」并入
    # 「模型与生成」；子组页里仍有原分组的不可选小节标题（「· 连接与模型」）。
    assert any(l.startswith("模型与生成") for l in labels2), "高级设置里没有子组入口：%s" % labels2[:6]
    sg = next(i for i, x in enumerate(sub) if str(x.get("label") or "").startswith("模型与生成"))
    app.st.dialog["sel"] = sg
    app.handle_key("enter")
    leaves = [str(x.get("label") or "") for x in (app.st.dialog or {}).get("items") or []]
    assert any(l == "厂商显示名" for l in leaves), "子组页里没有配置项：%s" % leaves[:6]
    assert any("会话与启动（切换·新建·续接）" in l for l in labels), "手写组没进顶层"
    assert len(labels) <= 30, "顶层组数异常：%d" % len(labels)


def test_group_navigation_roundtrip():
    """两级导航第 2 级：组头回车进子页（带返回项），返回项回组列表。"""
    app, _client = _app()
    dlg = _open_panel(app)
    labels = [str(it.get("label") or "") for it in dlg.get("items") or []]
    gi = next(i for i, l in enumerate(labels) if "会话与启动（切换·新建·续接）" in l)
    dlg["sel"] = gi
    app.handle_key("enter")
    dlg2 = app.st.dialog
    assert dlg2 is not None and dlg2.get("kind") == "slash", "进组后面板关闭了"
    assert "设置 · 会话与启动" in str(dlg2.get("title") or ""), "组子页标题不对：%s" % dlg2.get("title")
    inner = dlg2.get("items") or []
    assert inner and inner[0].get("_back"), "组子页缺返回项"
    assert any(str(it.get("label") or "") == "切换会话" for it in inner), "手写项没进组子页"
    # 返回顶层
    dlg2["sel"] = 0
    app.handle_key("enter")
    dlg3 = app.st.dialog
    assert dlg3 is not None and dlg3.get("title") == "设置", "返回后没回组列表"
    assert not any(it.get("_back") for it in dlg3.get("items") or []), "顶层不该有返回项"


def test_panel_covers_all_cli_keys():
    """_ALL_SETTINGS 每个键都出现在组集合（或由 TUI 手写等价交互覆盖）。"""
    app, _client = _app()
    mapping, hand_labels, _all = _group_paths(app)
    flat = [g for _n, g in _setup._ALL_SETTINGS]
    missing = []
    for path, _typ in _all_keys_from_schema():
        if path in mapping:
            continue
        lab = next((l for _s, _k, l, _ty, _v, _d
                    in sum(flat, [])
                    if (("%s.%s" % (_s, _k)) if _s else str(_k)) == path), None)
        if lab in hand_labels:
            continue
        missing.append(path)
    assert not missing, "CLI 设置键没进 TUI 面板：%s" % missing
    assert len(mapping) + len(hand_labels) >= len(_all_keys_from_schema())


def test_no_duplicate_paths():
    """组集合内无重复配置键（手写项与 CLI 追加去重生效）。"""
    app, _client = _app()
    mapping, _hand, _all = _group_paths(app)
    paths = [str(p) for p in mapping]
    assert len(paths) == len(set(paths)), "存在重复设置键：%s" % (
        [p for p in paths if paths.count(p) > 1][:5])


def test_handwritten_items_still_present():
    """TUI 手写交互项（命令跳转/主题/光标等）保留，不被 CLI 追加覆盖。"""
    app, _client = _app()
    _mapping, _hand, all_labels = _group_paths(app)
    for want in ("切换会话", "主题", "光标样式", "权限级别", "工作区"):
        assert want in all_labels, "手写设置项丢失：%s" % want


def _enter_edit(app, path, typ, label):
    """在设置树里找到某个 _edit 项，回车打开它的**独立设置页**。

    [2026-10-26 页面化] 原实现是面板底部挂输入行（dlg["_editing"]）；现在每项
    有独立页面（kind=setting，面包屑 + 当前值/默认值/范围 + 输入行）。
    """
    _open_panel(app)
    groups = getattr(app, "_slash_groups", None) or {}
    from xlly_harness.cli.tui_settings import iter_group_leaves, ADVANCED_GROUP
    hit = next((it for it in iter_group_leaves(groups)
                if str((it.get("_edit") or {}).get("path") or "") == path), None)
    assert hit is not None, "找不到 _edit 项：%s" % path
    dlg = app.st.dialog
    dlg["items"] = [{"label": "← 返回", "_back": True}, hit]
    dlg["all"] = list(dlg["items"])
    dlg["title"] = "设置 · 模型与出口"
    dlg["sel"] = 1
    # 提交后会走 keep_pos 回来源页：把所在组记上，才不会跳回顶层
    app._slash_group_now = ADVANCED_GROUP
    app.handle_key("enter")
    page = app.st.dialog or {}
    assert page.get("kind") == "setting", "编辑页没打开（%s）" % label
    return hit


def test_edit_int_converts_and_writes():
    """_edit 页面输入 int：输 8 + Enter 后按 int 写配置，回来源组页。"""
    app, client = _app({"agent": {"max_steps": 3}})
    _enter_edit(app, "agent.max_steps", "int", "最大步数")
    assert app.st.composer == "", "设置页输入不应碰主输入框：%r" % app.st.composer
    app.handle_key(("char", "8"))
    app.handle_key("enter")
    assert client.cfg["agent"]["max_steps"] == 8, "int 值没按数字写入：%r" % client.cfg
    assert client.set_calls and client.set_calls[-1] == {"agent.max_steps": 8}
    dlg = app.st.dialog
    assert dlg is not None and "设置 · " in str(dlg.get("title") or ""), "提交后应回来源组页"
    assert str(dlg.get("kind") or "") == "slash", "提交后应回设置面板"


def test_edit_page_shows_current_default_range():
    """_edit 页面必须展示当前值/默认值/类型范围（用户要求「看到这一项是什么」）。"""
    app, _client = _app({"agent": {"max_steps": 42}})
    _enter_edit(app, "agent.max_steps", "int", "最大步数")
    page = app.st.dialog or {}
    blob = "\n".join(str(it.get("label") or "") for it in page.get("items") or [])
    assert "当前值：42" in blob, blob
    assert "默认值：60" in blob, blob
    assert "范围 1 ~ 1000" in blob, blob


def test_edit_float_converts():
    app, client = _app({})
    _enter_edit(app, "model_params.top_p", "float", "Top P")
    for ch in "0.9":
        app.handle_key(("char", ch))
    app.handle_key("enter")
    assert client.cfg.get("model_params", {}).get("top_p") == 0.9


def test_edit_secret_blank_keeps_old():
    """secret 项留空 = 不改（保持原值），且页面不回显。"""
    app, client = _app({"openai": {"api_key": "sk-old"}})
    _enter_edit(app, "openai.api_key", "secret", "API Key")
    page = app.st.dialog or {}
    blob = repr([(it.get("label"), it.get("note"))
                 for it in page.get("items") or []])
    assert "sk-old" not in blob, "敏感页回显了原值：%s" % blob
    app.handle_key("enter")          # 空缓冲直接 Enter
    assert client.cfg["openai"]["api_key"] == "sk-old", "留空不应覆盖原 key"
    assert not client.set_calls, "留空不应发起写请求"


def test_edit_invalid_int_blocked():
    """int 项输入非数字：拦截，不写配置，页面留在原地并给提示。"""
    app, client = _app({})
    _enter_edit(app, "agent.max_steps", "int", "最大步数")
    for ch in ("a", "b", "c"):
        app.handle_key(("char", ch))
    app.handle_key("enter")
    assert not client.set_calls, "无效 int 不应写入"
    assert client.cfg.get("agent") is None or "max_steps" not in client.cfg["agent"]
    page = app.st.dialog or {}
    assert str(page.get("kind") or "") == "setting", "输入无效后应留在设置页"
    blob = "\n".join(str(it.get("label") or "") for it in page.get("items") or [])
    assert "⚠" in blob and "整数" in blob, blob


def test_edit_esc_cancels():
    """Esc 返回上一级：不做任何写入，回到设置面板。"""
    app, client = _app({})
    _enter_edit(app, "openai.model", "str", "模型名")
    app.handle_key(("char", "x"))
    app.handle_key("esc")
    assert app.st.dialog is not None, "Esc 取消编辑不应关面板"
    assert str(app.st.dialog.get("kind") or "") == "slash", "Esc 应回来源设置页"
    assert not client.set_calls


def test_choice_mapping_for_cli():
    """CLI choice 键映射为 _cycle（可弹窗选择）。"""
    app, _client = _app()
    mapping, _hand, _all = _group_paths(app)
    it = mapping.get("provider")
    assert it is not None and it.get("_cycle"), "provider 应是 _cycle"
    assert list(it["_cycle"].get("values") or []) == ["openai", "ollama"]


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    fails = []
    for fn in fns:
        try:
            fn()
            print("ok  %s" % fn.__name__)
        except AssertionError as e:
            fails.append((fn.__name__, str(e)))
            print("FAIL %s: %s" % (fn.__name__, e))
        except Exception as e:                                # noqa: BLE001
            fails.append((fn.__name__, repr(e)))
            print("ERR  %s: %r" % (fn.__name__, e))
    print("通过 %d/%d" % (len(fns) - len(fails), len(fns)))
    sys.exit(1 if fails else 0)
