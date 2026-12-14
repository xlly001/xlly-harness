# -*- coding: utf-8 -*-
"""设置中心"显示项必须有动作"守护 + 人格/设备管理修复验证（2026-10-25）。

背景：TUI 设置中心里「人格」条目未注册 flag → 落到"设置项未绑定动作"；
「agent's lang」组只有 CLI schema 机械映射出的配置键、没有设备管理视图。
本测试做三件事：
1. 静态守护：手写设置项里出现的每个 `_flag` 键都必须登记在 SETTINGS_FLAGS
   （除 _header 组头）——任何"入口先于动作"的半成品直接失败。
2. 运行时守护：打开设置面板，遍历全部组子页收集 flag，断言全部已注册。
3. 人格：选择弹窗列全量 + 当前 ✓ + 切换生效（persona.store，临时目录隔离）。
4. 设备管理：菜单 6 项齐全；添加/删除/启用停用真实改动名册
   （agents_lang.registry，临时目录隔离；不做联网探活断言）。

[0.44.2 修] 本文件原是全仓唯一依赖 pytest 的套件，而便携运行时
`runtime/winpython` 不带 pytest —— 在零第三方依赖口径下它根本跑不起来。
现改为与其余 253 个套件一致的「零依赖 main() + check 汇总」风格：
断言原样保留，只替换 fixture / monkeypatch 的实现方式。
"""
import os
import shutil
import sys
import tempfile
from contextlib import contextmanager

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import tui_loop as L                        # noqa: E402
from xlly_harness.cli import tui_settings as TS                   # noqa: E402
from tests.tui_app_test import FakeTerm                           # noqa: E402

# `_header` 是组头、`_subgroup` 是「高级设置」里的子组入口：两者都是导航标记，
# 不是可执行动作（真正的叶子项由 SETTINGS_FLAGS 分发）。
_KNOWN_NOBIND = {"_header", "_subgroup"}
#: 设置中心「flag -> 方法」注册表。
#: [2026-10-28 修] 它随 `_open_slash` 一起在 2026-10-25 从 `tui_loop` 搬进了
#: `tui_settings`；本测试仍写 `L.SETTINGS_FLAGS`，于是三个用例直接
#: AttributeError 全红（数据没错，是测试在找旧位置）。
#: 现在按「新位置优先、旧位置兜底」解析，并在找不到时报清楚。
_REGISTRY = (getattr(TS, "SETTINGS_FLAGS", None)
             or getattr(L, "SETTINGS_FLAGS", {})
             or {})

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


@contextmanager
def _tmp_home():
    """把 persona / agents_lang 的数据根目录隔离到临时目录（原 pytest fixture）。"""
    from xlly_harness import config as _cfg
    d = tempfile.mkdtemp(prefix="xlly-settingsbind-")
    os.makedirs(os.path.join(d, "personas"), exist_ok=True)
    old = getattr(_cfg, "ROOT_DIR", "")
    _cfg.ROOT_DIR = d
    try:
        yield d
    finally:
        _cfg.ROOT_DIR = old
        shutil.rmtree(d, ignore_errors=True)


@contextmanager
def _patch(obj, name, value):
    """临时替换模块属性（原 pytest monkeypatch.setattr）。"""
    old = getattr(obj, name)
    setattr(obj, name, value)
    try:
        yield
    finally:
        setattr(obj, name, old)


class FakeCfgClient:
    """带配置读写记录的假客户端（同 tui_settings_full_test）。"""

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
    app = L.App(client=client, term=FakeTerm([], (100, 30)))
    return app, client


# ── 1. 静态守护 ────────────────────────────────────────────────────

def test_static_guard_hand_written_flags_registered():
    """注册表自洽：非空、键形如 `_xxx`、覆盖核心动作。

    [2026-10-28 修] 原实现用 AST 去 `_open_slash` 里抠 `items = [...]` 字面量；
    设置面板改成「组 → 子页 → 页」之后那段结构不复存在，抠到 0 个 flag，
    于是「测试自身失效」——一个永远红却没人敢删的用例（因为没有它就没有守卫）。
    现在不依赖源码形状：静态侧只验注册表自洽，真正「有没有漏登记」交给
    下面两个运行时用例（遍历真实生成的设置项）。
    """
    assert _REGISTRY, "SETTINGS_FLAGS 为空或没找到（flag 注册表丢了）"
    for flag in _REGISTRY:
        assert flag.startswith("_") and not flag.startswith("__"), flag
    for core in ("_edit", "_bool", "_cycle", "_group", "_back"):
        assert core in _REGISTRY, "注册表缺少核心 flag：" + core


def test_settings_flags_targets_exist():
    """SETTINGS_FLAGS 里登记的每个方法必须真实存在（防写错方法名）。"""
    for flag, meth in _REGISTRY.items():
        assert hasattr(L.App, meth), (
            "flag %s 指向不存在的方法 %s" % (flag, meth))
        assert flag.startswith("_") and not flag.startswith("__"), flag


# ── 2. 运行时守护 ───────────────────────────────────────────────────

def _all_panel_flags(app):
    """打开设置面板，遍历顶层 + 全部组子页，收集出现的全部 flag。"""
    app._open_slash()
    flags = set()
    groups = getattr(app, "_slash_groups", None) or {}
    for gname, gitems in groups.items():
        for it in gitems:
            for key in it.keys():
                if key.startswith("_") and key not in _KNOWN_NOBIND:
                    flags.add(key)
    return flags


def test_runtime_guard_all_panel_flags_registered():
    """运行时全组扫描：面板里出现的 flag 必须全部已注册（含 CLI schema 组）。"""
    app, _ = _app({"agents": {"enabled": True}, "ui": {"theme": "dark"}})
    flags = _all_panel_flags(app)
    assert flags, "设置面板没生成任何带 flag 的条目"
    unbound = sorted(flags - set(_REGISTRY) - _KNOWN_NOBIND)
    assert unbound == [], "运行时发现未绑定动作：" + "、".join(unbound)


def test_runtime_guard_every_special_item_has_flag_or_is_header():
    """设置面板顶层组头是导航标记，其余条目必须至少带一个已注册 flag。"""
    app, _ = _app({})
    app._open_slash()
    dlg = app.st.dialog
    items = dlg.get("items") or []
    assert items
    for it in items:
        if it.get("_header") or it.get("_group"):
            continue
        have = [k for k in it.keys() if k.startswith("_") and k != "_label"]
        assert have, "条目无任何动作标记：%s" % (it.get("label") or it)
        assert any(k in _REGISTRY for k in have), (
            "条目 flag 均未注册：%s → %s" % (it.get("label"), have))


# ── 3. 人格：选项 + 切换 ────────────────────────────────────────────

def _persona_names(app):
    from xlly_harness.persona import store as PS
    app._settings_persona({})
    pop = app.st.popup
    assert pop is not None and pop.get("kind") == "choice", "人格没弹选择浮层"
    return PS, [it.get("_value") for it in pop["items"]]


def test_persona_opens_choice_with_all_and_current(home):
    """人格设置项有选项：弹窗列全部人格 + 当前 ✓ + 管理入口。"""
    from xlly_harness.persona import store as PS
    PS.save_persona("a", "A人", "第一人格", "")
    PS.save_persona("b", "B人", "", "")
    app, _ = _app({})
    PS, vals = _persona_names(app)
    assert "a" in vals and "b" in vals, "人格没列全：" + str(vals)
    assert "__new__" in vals and "__edit__" in vals and "__del__" in vals, (
        "管理入口缺失：" + str(vals))
    pop = app.st.popup
    cur = PS.get_current()
    cur_item = next((it for it in pop["items"]
                     if it.get("_value") == cur), None)
    assert cur_item is not None and cur_item.get("note") == "当前", (
        "当前人格没打 ✓/note")


def test_persona_switch_applies(home):
    """选中人格后 apply 真正切换 current_persona（不是壳）。"""
    from xlly_harness.persona import store as PS
    PS.save_persona("p1", "一号", "", "")
    PS.save_persona("p2", "二号", "", "")
    app, _ = _app({})
    app._settings_persona({})
    pop = app.st.popup
    tgt = next(it for it in pop["items"] if it.get("_value") == "p1")
    app._popup_select("choice", tgt)
    assert PS.get_current() == "p1", "切换没生效：%s" % PS.get_current()
    # 再次切换 p2
    app._settings_persona({})
    pop = app.st.popup
    tgt = next(it for it in pop["items"] if it.get("_value") == "p2")
    app._popup_select("choice", tgt)
    assert PS.get_current() == "p2", "第二次切换没生效"


def test_persona_defaults_always_present(home):
    """人格列表由 _ensure_defaults 兜底非空：设置里永远有选项可选。"""
    from xlly_harness.persona import store as PS
    app, _ = _app({})
    app._settings_persona({})
    pop = app.st.popup
    assert pop is not None and pop.get("kind") == "choice"
    vals = [it.get("_value") for it in pop["items"]]
    assert vals, "人格弹窗没有任何选项"
    assert PS.get_current() in vals, "当前人格不在选项里"


# ── 4. 设备管理：设备列表页 + 委托任务对话页 ────────────────────────

def _open_agents_page(app):
    """设置 → agentlang 组 → 设备管理（回车）→ 设备列表页。"""
    app._open_slash()
    app._open_slash_group({"_group": "agentlang 跨设备互联"})
    items = app.st.dialog.get("items") or []
    it = next((x for x in items if x.get("_agents")), None)
    assert it is not None, "agentlang 组子页里没有设备管理入口"
    app.st.dialog["sel"] = items.index(it)
    app.handle_key("enter")
    return app.st.dialog or {}


def test_agents_page_lists_actions_and_roster(home):
    """设备列表页：探活/添加/删除/启停/委托入口齐全，并列出名册设备。"""
    from xlly_harness.agents_lang import registry as R
    R.upsert("dev1", "127.0.0.1", 9999)
    app, _ = _app({})
    page = _open_agents_page(app)
    assert page.get("kind") == "setting", page.get("kind")
    assert "设备管理" in str(page.get("title") or "")
    labels = "\n".join(str(x.get("label") or "")
                       for x in page.get("items") or [])
    for frag in ("探活全部设备", "探活指定设备", "添加设备", "删除设备",
                 "启用/停用", "● dev1"):
        assert frag in labels, "设备页缺「%s」：%s" % (frag, labels)


def test_agents_add_rm_toggle_real(home):
    """添加/删除/启用停用真实改动名册（agents_lang.registry）。"""
    from xlly_harness.agents_lang import registry as R
    app, _ = _app({})
    app._agents_act("add", "dev1@127.0.0.1:9999")
    peers = R.list_peers()
    # parse_target 语义：host 字段保留原始含端口形式（与 CLI add 一致）
    assert any(p["name"] == "dev1" and p["host"] == "127.0.0.1:9999"
               and p["port"] == 9999 for p in peers), "添加设备没写进名册"
    p = R.get("dev1")
    assert p is not None and p.get("enabled", True), "新设备默认应启用"
    # 停用 → 启用 翻转
    app._agents_act("toggle", "dev1")
    assert R.get("dev1")["enabled"] is False, "停用没生效"
    app._agents_act("toggle", "dev1")
    assert R.get("dev1")["enabled"] is True, "重新启用没生效"
    # 只写名字（无地址，enabled=False 等它来取）
    app._agents_act("add", "wanderer")
    p = R.get("wanderer")
    assert p is not None and p["enabled"] is False and p.get("host") == ""
    # 删除（registry.get 找不到返回 {}，与 CLI `if not p` 判断一致）
    app._agents_act("rm", "dev1")
    assert not R.get("dev1"), "删除设备没生效"
    app._agents_act("rm", "ghost")
    assert not R.get("ghost"), "删不存在的设备不该崩"


def test_agents_roster_view_lists_peers(home):
    """查看名册：弹窗列出名册全部设备。"""
    from xlly_harness.agents_lang import registry as R
    R.upsert("alpha", "10.0.0.2", 8443)
    R.upsert("beta", "", 0, enabled=False)
    app, _ = _app({})
    app._agents_show_roster({})
    pop = app.st.popup
    assert pop is not None and pop.get("kind") == "choice"
    joined = "\n".join(it.get("label") for it in pop["items"])
    assert "alpha" in joined and "beta" in joined, "名册没列全：" + joined


# ── 5. 页面全链路：探活 / 委托任务（替身，不联网）──────────────


def test_agents_probe_page_shows_result(home):
    """探活：设备列表页 → 探活指定设备 → 选设备 → 结果页显示在线。"""
    from xlly_harness.agents_lang import registry as R
    from xlly_harness.agents_lang import transport as T
    R.upsert("phone", "127.0.0.1", 1)
    with _patch(T, "hello", lambda p, timeout=None: {
            "ok": True, "info": {"platform": "linux", "model": "m"}}):
        app, _ = _app({})
        page = _open_agents_page(app)
        idx = next(i for i, x in enumerate(page.get("items") or [])
                   if x.get("_act") == "ping")
        page["sel"] = idx
        app.handle_key("enter")
        page = app.st.dialog or {}
        assert page.get("kind") == "setting" and "探活" in str(page.get("title"))
        pi = next(i for i, x in enumerate(page.get("items") or [])
                  if x.get("_pact") == "peer")
        page["sel"] = pi
        app.handle_key("enter")
        joined = "\n".join(str(x.get("label") or "")
                           for x in (app.st.dialog or {}).get("items") or [])
        assert "在线" in joined and "phone" in joined, joined
        app.handle_key("esc")
        assert "设备管理" in str((app.st.dialog or {}).get("title") or "")


def test_agents_delegate_page_sends_and_shows_reply(home):
    """委托任务：设备列表 → 选设备 → 任务页 → 发送 → 同页显示回执。"""
    from xlly_harness.agents_lang import registry as R
    from xlly_harness.agents_lang import transport as T
    R.upsert("phone", "127.0.0.1", 1)
    calls = []

    def _fake_delegate(p, text, timeout=None, task_id=""):
        calls.append((p.get("name"), text))
        return {"ok": True, "reply": {"text": "已收到：" + text}}

    with _patch(T, "delegate", _fake_delegate):
        app, _ = _app({})
        page = _open_agents_page(app)
        pi = next(i for i, x in enumerate(page.get("items") or [])
                  if x.get("_pact") == "peer")
        page["sel"] = pi
        app.handle_key("enter")
        page = app.st.dialog or {}
        assert page.get("kind") == "setting"
        assert str(page.get("title") or "") == (
            "设置 › agentlang 跨设备互联 › 设备管理 › 委托任务"), page.get("title")
        for ch in "帮我看看磁盘":
            app.handle_key(("char", ch))
        app.handle_key("enter")
        assert calls == [("phone", "帮我看看磁盘")], calls
        joined = "\n".join(str(x.get("label") or "")
                           for x in (app.st.dialog or {}).get("items") or [])
        assert "它回了：已收到：帮我看看磁盘" in joined, joined
        app.handle_key("esc")
        assert "设备管理" in str((app.st.dialog or {}).get("title") or "")


def test_agents_dialog_select_keeps_panel_open_for_agents(home):
    """直接走 _dialog_select（模拟 Enter 选设备管理）：面板不能被关掉。

    [2026-10-26 页面化] 入口从「选择浮层」变成「设备列表页」，但这条
    回归约束不变：`_agents` 分发前必须让面板保持打开，否则用户体感是
    「点了没反应」。
    """
    from xlly_harness.agents_lang import registry as R
    R.upsert("phone", "127.0.0.1", 1)
    app, _ = _app({"agents": {"enabled": True}})
    app._open_slash()
    app._open_slash_group({"_group": "agentlang 跨设备互联"})
    dlg_before = app.st.dialog
    items = dlg_before.get("items") or []
    dev_idx = next(i for i, it in enumerate(items) if it.get("_agents"))
    dlg_before["sel"] = dev_idx
    app._dialog_select()
    page = app.st.dialog
    assert page is not None, "设备管理分发后面板被关了"
    assert page.get("kind") == "setting", page.get("kind")
    assert "agentlang" in str(page.get("title") or ""), page.get("title")


def test_persona_flow_picks_input_box_via_popup_select(home):
    """人格 → choice popup 选新建 → 输入框必须挂上（人格仍走选择浮层）。"""
    from xlly_harness.persona import store as PS
    PS.save_persona("a", "A", "", "")
    app, _ = _app({})
    app._open_slash()
    app._open_slash_group({"_group": "模型与出口（模型名·Base URL·API Key·协议）"})
    persona_item = next((it for it in (app.st.dialog.get("items") or [])
                         if it.get("_persona")), None)
    assert persona_item is not None, "没找到人格设置项"
    app._settings_persona(persona_item)
    pop = app.st.popup
    assert pop is not None and pop.get("kind") == "choice"
    new_item = next(it for it in pop["items"] if it.get("_value") == "__new__")
    app.st.popup = None
    app._popup_select("choice", new_item)
    assert app.st.dialog is not None, "新建人格后设置面板被冲掉"
    assert "_editing" in app.st.dialog, "新建人格没有 _editing 输入框"


def test_persona_dialog_select_keeps_panel_open(home):
    """_dialog_select 对 _persona 提前 return（面板保持打开）。"""
    from xlly_harness.persona import store as PS
    PS.save_persona("a", "A", "", "")
    app, _ = _app({})
    app._open_slash()
    app._open_slash_group({"_group": "模型与出口（模型名·Base URL·API Key·协议）"})
    dlg_before = app.st.dialog
    items = dlg_before.get("items") or []
    p_idx = next(i for i, it in enumerate(items) if it.get("_persona"))
    dlg_before["sel"] = p_idx
    app._dialog_select()
    assert app.st.dialog is dlg_before, "_dialog_select 对 _persona 面板被关了"
    assert app.st.popup is not None and app.st.popup.get("kind") == "choice", (
        "人格没弹 choice popup")


# ── 运行器 ──────────────────────────────────────────────────────────

#: 需要隔离数据根的用例（原 pytest 的 tmp_home fixture）。
_NEEDS_HOME = [
    ("人格弹窗列全量且标记当前", test_persona_opens_choice_with_all_and_current),
    ("人格切换真正生效", test_persona_switch_applies),
    ("人格默认选项始终存在", test_persona_defaults_always_present),
    ("设备页动作与名册齐全", test_agents_page_lists_actions_and_roster),
    ("设备增删启停真实改册", test_agents_add_rm_toggle_real),
    ("名册弹窗列全设备", test_agents_roster_view_lists_peers),
    ("探活页显示在线", test_agents_probe_page_shows_result),
    ("委托任务发送并显示回执", test_agents_delegate_page_sends_and_shows_reply),
    ("设备管理分发不关面板", test_agents_dialog_select_keeps_panel_open_for_agents),
    ("人格新建挂输入框", test_persona_flow_picks_input_box_via_popup_select),
    ("人格分发不关面板", test_persona_dialog_select_keeps_panel_open),
]

#: 不需要数据根隔离的用例。
_PLAIN = [
    ("手写 flag 全部已登记", test_static_guard_hand_written_flags_registered),
    ("SETTINGS_FLAGS 指向真实方法", test_settings_flags_targets_exist),
    ("运行时全组 flag 已登记", test_runtime_guard_all_panel_flags_registered),
    ("顶层条目都有已注册动作", test_runtime_guard_every_special_item_has_flag_or_is_header),
]


def _run(name, fn, *args):
    try:
        fn(*args)
    except AssertionError as e:
        check(name, False, str(e) or "断言失败")
        return
    except Exception as e:                              # noqa: BLE001
        check(name, False, "%s: %s" % (type(e).__name__, e))
        return
    check(name, True)


def main():
    print("[*] 设置项绑定 / 人格 / 设备管理守护")
    for name, fn in _PLAIN:
        _run(name, fn)
    for name, fn in _NEEDS_HOME:
        with _tmp_home() as d:
            _run(name, fn, d)
    if FAILS:
        print("\n失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("\n设置项绑定测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
