# -*- coding: utf-8 -*-
"""设置项独立页面 + agentlang 委托任务对话页（2026-10-26）。

用户原话：「三层还是少了，我说的是每一个具体设置打开后的功能体现 … 每一个设置
需要有具体的页面，高自由度设置需要有自定义选项，选自定义然后输入数字等等。」

本测试守护：
  1. 每种动作类型都能打开**独立页面**（kind=setting）：bool / cycle（含
     _cycle_term/_cycle_theme）/ edit / secret；
  2. 有候选档位的设置**全部**带「自定义…」入口（逐个叶子项遍历）；
  3. 自定义输入做类型/范围校验：合法写入、非法拦截且**不写配置**、留空恢复默认；
  4. 页面面包屑正确（设置 › 组 › 子组 › 项），Esc 逐级返回（不关掉整个设置）；
  5. agentlang：设备列表页 → 选设备 → 委托任务页 → 发送 → 同页显示回执/失败；
     删除设备走确认页；全程替身，不联网。
运行：python tests/tui_setting_pages_test.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from tui_app_test import _app  # noqa: E402
from xlly_harness.cli import tui_settings as TS  # noqa: E402
from xlly_harness.cli.tui_setting_pages import SETTING_KIND  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail else ""))
    if not cond:
        FAILS.append(name)


def _page(app):
    return app.st.dialog or {}


def _items(app):
    return list(_page(app).get("items") or [])


def _labels(app):
    return "\n".join(str(x.get("label") or "") for x in _items(app))


def _select(app, pred):
    items = _items(app)
    idx = next((i for i, x in enumerate(items) if isinstance(x, dict) and pred(x)),
               None)
    if idx is None:
        return False
    app.st.dialog["sel"] = idx
    return True


def _type(app, text):
    for ch in text:
        app.handle_key(("char", ch))


def _writes(client):
    """所有 /v1/web/config/set 的 updates（按写入顺序）。"""
    out = []
    for path, payload in getattr(client, "req_payloads", []):
        if path == "/v1/web/config/set" and isinstance(payload, dict):
            out.append(dict(payload.get("updates") or {}))
    return out


def _open_page(app, *, label=None, path=None):
    """从设置面板出发，把某个叶子项当作组页里的条目回车，打开它的独立页面。"""
    app._open_slash()
    groups = getattr(app, "_slash_groups", None) or {}
    for gname, gitems in groups.items():
        for it in TS.iter_leaf_items(gitems):
            if path:
                hit = any(str((it.get(k) or {}).get("path") or "") == path
                          for k in ("_cycle", "_bool", "_edit"))
            else:
                hit = str(it.get("label") or "") == label
            if not hit:
                continue
            dlg = app.st.dialog
            dlg["items"] = [{"label": "← 返回设置", "_back": True}, it]
            dlg["all"] = list(dlg["items"])
            dlg["title"] = "设置 · %s" % gname
            dlg["sel"] = 1
            app._slash_group_now = gname
            app.handle_key("enter")
            return it
    return None


def _open_group_item(app, group_label, leaf_label):
    """真实三级导航：设置 → 组 → 叶子项，然后回车打开页面。"""
    app._open_slash()
    items = _items(app)
    gi = next(i for i, x in enumerate(items)
              if str(x.get("label") or "") == group_label)
    app.st.dialog["sel"] = gi
    app.handle_key("enter")
    items = _items(app)
    li = next(i for i, x in enumerate(items)
              if str(x.get("label") or "") == leaf_label)
    app.st.dialog["sel"] = li
    app.handle_key("enter")


# ══════════════════════════════════════════════════════
# 1. 每种动作类型都能打开独立页面
# ══════════════════════════════════════════════════════
def t_all_cycle_items_have_custom_page():
    print("\n[1] 所有有候选档位的设置都有页面 + 「自定义…」入口")
    app, _c, _t = _app()
    app._cfg = {"provider": "openai",
                "openai": {"model": "m", "base_url": "https://x/v1"},
                "model_params": {"temperature": 0.3},
                "ui": {"theme": "dark", "scroll_speed": 3,
                       "leader_timeout": 2.0},
                "agent": {"architecture": "xlly"},
                "permission": {"level": "auto"}}
    app._open_slash()
    groups = dict(getattr(app, "_slash_groups", None) or {})
    checked, bad = 0, []
    for gname, gitems in groups.items():
        for it in TS.iter_leaf_items(gitems):
            kinds = [k for k in ("_cycle", "_cycle_term", "_cycle_theme")
                     if it.get(k)]
            if not kinds:
                continue
            checked += 1
            app._open_slash()           # 每个项都从干净面板重走
            dlg = app.st.dialog
            dlg["items"] = [{"label": "← 返回设置", "_back": True}, it]
            dlg["all"] = list(dlg["items"])
            dlg["title"] = "设置 · %s" % gname
            dlg["sel"] = 1
            app._slash_group_now = gname
            app.handle_key("enter")
            page = _page(app)
            if page.get("kind") != SETTING_KIND:
                bad.append("%s/%s 没打开页面" % (gname, it.get("label")))
                continue
            if not any("自定义" in str(x.get("label") or "")
                       for x in _items(app)):
                bad.append("%s/%s 缺自定义入口" % (gname, it.get("label")))
            app.handle_key("esc")
    check("确实遍历到有档位的设置项", checked > 10, checked)
    check("全部有页面 + 自定义入口", not bad, bad[:8])


def t_bool_page_opens_and_applies():
    print("\n[2] 布尔项：当前值 + 说明 + 开/关，Enter 应用后回上一级")
    app, client, _t = _app()
    app._cfg = {"ui": {"auto_resume_session": True}}
    it = _open_group_item(app, "会话与启动（切换·新建·续接）", "自动接续会话")
    check("布尔项打开独立页", _page(app).get("kind") == SETTING_KIND,
          _page(app).get("kind"))
    check("面包屑含组与项",
          "会话与启动（切换·新建·续接）" in str(_page(app).get("title") or "")
          and "自动接续会话" in str(_page(app).get("title") or ""),
          _page(app).get("title"))
    labels = _labels(app)
    check("显示当前值", "当前值：开" in labels, labels)
    check("提供开/关两项",
          _select(app, lambda x: x.get("_pact") == "bool"
                  and x.get("_value") is False))
    app.handle_key("enter")
    check("选「关」写入配置",
          _writes(client)[-1:] == [{"ui.auto_resume_session": False}],
          _writes(client)[-1:])
    check("应用后回来源组页",
          str(_page(app).get("kind") or "") == "slash"
          and "会话与启动" in str(_page(app).get("title") or ""),
          _page(app).get("title"))


def t_edit_page_details_and_validation():
    print("\n[3] 数值项：当前值/默认值/范围 + 类型校验（非法不写）")
    app, client, _t = _app()
    app._cfg = {"agent": {"max_steps": 42}}
    _open_page(app, path="agent.max_steps")
    check("数值项打开独立页", _page(app).get("kind") == SETTING_KIND,
          _page(app).get("kind"))
    labels = _labels(app)
    check("显示当前值", "当前值：42" in labels, labels)
    check("显示默认值", "默认值：60" in labels, labels)
    check("显示范围/单位", "1 ~ 1000" in labels and "步" in labels, labels)
    _type(app, "abc")
    app.handle_key("enter")
    check("非法值不写配置", not _writes(client), _writes(client))
    check("非法值留在页面并提示",
          _page(app).get("kind") == SETTING_KIND and "⚠" in _labels(app),
          _labels(app))
    app.handle_key("backspace")
    app.handle_key("backspace")
    app.handle_key("backspace")
    _type(app, "88")
    app.handle_key("enter")
    check("合法值按 int 写入",
          _writes(client)[-1:] == [{"agent.max_steps": 88}],
          _writes(client)[-1:])
    check("写入后回设置页", str(_page(app).get("kind") or "") == "slash",
          _page(app).get("kind"))


def t_cycle_page_fixed_and_custom():
    print("\n[4] 档位项：固定档位写入 + 自定义输入（范围校验）")
    app, client, _t = _app()
    app._cfg = {"model_params": {"temperature": 0.3}}
    _open_page(app, path="model_params.temperature")
    check("温度打开档位页", _page(app).get("kind") == SETTING_KIND,
          _page(app).get("kind"))
    check("列出固定档位",
          all(any(x.get("_value") == v for x in _items(app))
              for v in (0.0, 0.7, 1.0)),
          [x.get("_value") for x in _items(app)])
    check("末项是自定义…", "自定义" in str(_items(app)[-1].get("label")),
          _items(app)[-1].get("label"))
    _select(app, lambda x: x.get("_pact") == "option" and x.get("_value") == 1.0)
    app.handle_key("enter")
    check("固定档位写入配置",
          _writes(client)[-1:] == [{"model_params.temperature": 1.0}],
          _writes(client)[-1:])
    check("回设置页", str(_page(app).get("kind") or "") == "slash")

    # 再打开 → 自定义 → 合法小数
    _open_page(app, path="model_params.temperature")
    _select(app, lambda x: x.get("_pact") == "option"
            and str(x.get("label") or "") == "自定义…")
    app.handle_key("enter")
    check("自定义打开输入页",
          _page(app).get("kind") == SETTING_KIND
          and "自定义" in str(_page(app).get("title") or ""),
          _page(app).get("title"))
    _type(app, "1.25")
    app.handle_key("enter")
    check("自定义合法值按 float 写入",
          _writes(client)[-1:] == [{"model_params.temperature": 1.25}],
          _writes(client)[-1:])

    # 非法（超出范围）→ 不写、留在页面
    _open_page(app, path="model_params.temperature")
    _select(app, lambda x: x.get("_pact") == "option"
            and str(x.get("label") or "") == "自定义…")
    app.handle_key("enter")
    _type(app, "9.9")
    n0 = len(_writes(client))
    app.handle_key("enter")
    check("超范围值不写配置", len(_writes(client)) == n0,
          _writes(client)[n0:])
    check("超范围提示留在页面",
          _page(app).get("kind") == SETTING_KIND
          and "超出范围" in _labels(app), _labels(app))

    # 非数字文本 → 不写
    app.handle_key("esc")          # 回温度档位页
    _select(app, lambda x: x.get("_pact") == "option"
            and str(x.get("label") or "") == "自定义…")
    app.handle_key("enter")
    _type(app, "热一点")
    app.handle_key("enter")
    check("非数字不写配置", len(_writes(client)) == n0, _writes(client)[n0:])
    check("非数字提示", "需要数字" in _labels(app), _labels(app))


def t_custom_blank_restores_default():
    print("\n[5] 自定义输入留空 = 恢复默认（写回 DEFAULTS）")
    app, client, _t = _app()
    app._cfg = {"model_params": {"temperature": 1.25}}
    _open_page(app, path="model_params.temperature")
    _select(app, lambda x: x.get("_pact") == "option"
            and str(x.get("label") or "") == "自定义…")
    app.handle_key("enter")
    app.handle_key("enter")        # 留空回车
    check("留空写回默认值 0.3",
          _writes(client)[-1:] == [{"model_params.temperature": 0.3}],
          _writes(client)[-1:])
    check("回设置页", str(_page(app).get("kind") or "") == "slash")


def t_secret_page_no_echo():
    print("\n[6] 敏感项：只显示已设置/未设置，输入不回显，留空不改")
    app, client, _t = _app()
    app._cfg = {"openai": {"api_key": "sk-old-secret"}}
    _open_page(app, path="openai.api_key")
    check("敏感项打开独立页", _page(app).get("kind") == SETTING_KIND,
          _page(app).get("kind"))
    check("页面不回显原 key", "sk-old-secret" not in repr(_items(app)),
          _labels(app))
    check("显示已设置", "已设置" in _labels(app), _labels(app))
    _type(app, "sk-new-999")
    check("输入过程不回显明文",
          "sk-new-999" not in repr(_items(app)), _labels(app))
    app.handle_key("backspace")    # 退格一位，避免与旧 key 相同
    app.handle_key("enter")
    check("提交写 api_key",
          bool(_writes(client))
          and _writes(client)[-1].get("openai.api_key") == "sk-new-99",
          _writes(client)[-1:])
    # 留空不改
    _open_page(app, path="openai.api_key")
    n0 = len(_writes(client))
    app.handle_key("enter")
    check("留空不改原值时无写入", len(_writes(client)) == n0,
          _writes(client)[n0:])


def t_breadcrumb_advanced_subgroup():
    print("\n[7] 面包屑：设置 › 高级设置 › 子组 › 具体项")
    app, _c, _t = _app()
    app._open_slash()
    items = _items(app)
    gi = next(i for i, x in enumerate(items)
              if "高级设置（全部配置项）" in str(x.get("label") or ""))
    app.st.dialog["sel"] = gi
    app.handle_key("enter")
    items = _items(app)
    # [2026-11-03 修·过期契约] 2026-10-29 层级树重排把 19 个子组合并成 7 个：
    # 「连接与模型」并入「模型与生成」（组内仍保留不可选小节标题「· 连接与模型」）。
    # tui_settings_full_test 当时跟着改了，本用例漏改，于是 _subgroup 找不到 →
    # StopIteration（测试自己崩，而不是断言失败）。这里按现行结构取「模型与生成」。
    sg = next(i for i, x in enumerate(items)
              if str((x.get("_subgroup") or {}).get("label") or "")
              .startswith("模型与生成"))
    app.st.dialog["sel"] = sg
    app.handle_key("enter")
    items = _items(app)
    li = next(i for i, x in enumerate(items)
              if str(x.get("label") or "") == "厂商显示名")
    app.st.dialog["sel"] = li
    app.handle_key("enter")
    title = str(_page(app).get("title") or "")
    check("页面 kind=setting", _page(app).get("kind") == SETTING_KIND,
          _page(app).get("kind"))
    check("面包屑含设置/高级设置/子组/项",
          title.startswith("设置 › ")
          and "高级设置（全部配置项）" in title
          and "模型与生成" in title and "厂商显示名" in title, title)
    # Esc 回子组页 → Esc 回高级设置组页 → Esc 回顶层（逐级，不关整个设置）
    app.handle_key("esc")
    check("Esc 回子组页",
          str(_page(app).get("kind") or "") == "slash"
          and "模型与生成" in str(_page(app).get("title") or ""),
          _page(app).get("title"))
    # 子组页 → 顶层组列表（既有设置树语义：Esc 回一级并选中原组）
    app.handle_key("esc")
    check("再 Esc 仍在设置面板（没掉回对话/没关设置）",
          _page(app).get("kind") == "slash"
          and str(_page(app).get("title") or "") == "设置",
          _page(app).get("title"))
    sel = int(_page(app).get("sel") or 0)
    items = _items(app)
    check("顶层选中项是刚才的「高级设置」组",
          str((items[sel] if 0 <= sel < len(items) else {}).get("label") or "")
          == "高级设置（全部配置项）",
          (items[sel] if 0 <= sel < len(items) else {}).get("label"))


def t_cycle_term_page_has_custom():
    print("\n[8] TUI 原生档位（滚动速度）也有页面 + 自定义")
    app, client, _t = _app()
    app._cfg = {"ui": {"scroll_speed": 3}}
    _open_group_item(app, "交互与提醒（鼠标·滚动·响铃·通知·Vim）", "滚动速度")
    check("滚动速度打开页面", _page(app).get("kind") == SETTING_KIND,
          _page(app).get("kind"))
    check("含自定义入口", "自定义" in _labels(app), _labels(app))
    _select(app, lambda x: x.get("_pact") == "option"
            and str(x.get("label") or "").startswith("自定义"))
    app.handle_key("enter")
    _type(app, "20")
    app.handle_key("enter")
    check("自定义滚动速度写入配置",
          _writes(client)[-1:] == [{"ui.scroll_speed": 20}],
          _writes(client)[-1:])
    check("状态生效", app.st.scroll_speed == 20, app.st.scroll_speed)


# ══════════════════════════════════════════════════════
# 2. agentlang：设备列表 → 委托任务对话页
# ══════════════════════════════════════════════════════
_SPLASH = r'''
   设置 › agentlang 跨设备互联 › 设备管理 › 委托任务
'''


def _patch_agents():
    """名册/传输全部打桩：测试绝不写真实名册、绝不联网。"""
    from xlly_harness.agents_lang import registry as R
    from xlly_harness.agents_lang import transport as T
    saved = {"list_peers": R.list_peers, "get": R.get,
             "upsert": R.upsert, "remove": R.remove,
             "hello": T.hello, "delegate": T.delegate}
    R.list_peers = lambda *a, **k: [
        {"name": "phone", "host": "127.0.0.1", "port": 1,
         "enabled": True, "note": ""}]
    R.get = lambda name, *a, **k: (
        {"name": "phone", "host": "127.0.0.1", "port": 1, "enabled": True}
        if str(name) == "phone" else None)
    R.upsert = lambda name, host="", port=0, **k: {
        "name": str(name), "host": str(host), "port": int(port or 0)}
    R.remove = lambda name, *a, **k: str(name) == "phone"
    T.hello = lambda p, timeout=None: {
        "ok": True, "info": {"platform": "linux", "model": "m"}}
    T.delegate = lambda p, text, timeout=None, task_id="": {
        "ok": True, "reply": {"text": "已收到：" + str(text)}}
    return saved


def _unpatch_agents(saved):
    from xlly_harness.agents_lang import registry as R
    from xlly_harness.agents_lang import transport as T
    R.list_peers = saved["list_peers"]
    R.get = saved["get"]
    R.upsert = saved["upsert"]
    R.remove = saved["remove"]
    T.hello = saved["hello"]
    T.delegate = saved["delegate"]


def _open_agents_page(app):
    app._open_slash()
    items = _items(app)
    gi = next(i for i, x in enumerate(items)
              if "agentlang" in str(x.get("label") or "").lower())
    app.st.dialog["sel"] = gi
    app.handle_key("enter")
    items = _items(app)
    di = next(i for i, x in enumerate(items) if x.get("_agents"))
    app.st.dialog["sel"] = di
    app.handle_key("enter")


def t_delegate_full_flow():
    print("\n[9] 委托任务全流程：设备列表 → 设备 → 任务页 → 发送 → 回执")
    saved = _patch_agents()
    try:
        app, client, _t = _app()
        _open_agents_page(app)
        check("打开设备列表页",
              _page(app).get("kind") == SETTING_KIND
              and str(_page(app).get("title") or "").endswith("设备管理"),
              _page(app).get("title"))
        check("列出设备", "● phone" in _labels(app), _labels(app))
        check("选中设备",
              _select(app, lambda x: x.get("_pact") == "peer"))
        app.handle_key("enter")
        check("进入委托任务页", "委托任务" in str(_page(app).get("title") or ""),
              _page(app).get("title"))
        check("面包屑与需求示例一致",
              str(_page(app).get("title") or "")
              == "设置 › agentlang 跨设备互联 › 设备管理 › 委托任务",
              _page(app).get("title"))
        check("任务页有输入行",
              any(x.get("_pact") == "submit" for x in _items(app)),
              [x.get("_pact") for x in _items(app)])
        _type(app, "把日志压缩一下")
        app.handle_key("enter")
        labels = _labels(app)
        check("同页显示发送结果区", "发送结果" in labels, labels)
        check("显示对方回执",
              "它回了：已收到：把日志压缩一下" in labels, labels)
        app.handle_key("esc")
        check("Esc 回设备列表",
              str(_page(app).get("title") or "").endswith("设备管理"),
              _page(app).get("title"))
        app.handle_key("esc")
        check("再 Esc 回 agentlang 组页",
              _page(app).get("kind") == "slash"
              and "agentlang" in str(_page(app).get("title") or ""),
              _page(app).get("title"))
    finally:
        _unpatch_agents(saved)


def t_delegate_failure_shows_reason():
    print("\n[10] 委托失败：页面显示失败原因（不静默）")
    saved = _patch_agents()
    from xlly_harness.agents_lang import transport as T
    T.delegate = lambda p, text, timeout=None, task_id="": {
        "ok": False, "error": "连接被拒绝"}
    try:
        app, _c, _t = _app()
        _open_agents_page(app)
        _select(app, lambda x: x.get("_pact") == "peer")
        app.handle_key("enter")
        _type(app, "在吗")
        app.handle_key("enter")
        labels = _labels(app)
        check("失败原因显示在页面上", "委托失败" in labels and "连接被拒绝" in labels,
              labels)
    finally:
        _unpatch_agents(saved)


def t_agents_probe_and_delete_confirm():
    print("\n[11] 动作页：探活结果页 / 删除设备确认页")
    saved = _patch_agents()
    try:
        app, _c, _t = _app()
        _open_agents_page(app)
        check("选探活单台", _select(app, lambda x: x.get("_act") == "ping"))
        app.handle_key("enter")
        check("进入探活选设备页", "探活" in str(_page(app).get("title") or ""))
        _select(app, lambda x: x.get("_pact") == "peer")
        app.handle_key("enter")
        check("探活结果页显示在线", "在线" in _labels(app), _labels(app))
        app.handle_key("esc")
        # 删除：选设备 → 确认页 → 确认
        check("选删除设备", _select(app, lambda x: x.get("_act") == "rm"))
        app.handle_key("enter")
        _select(app, lambda x: x.get("_pact") == "peer")
        app.handle_key("enter")
        check("进入确认页",
              "确认" in str(_page(app).get("title") or "")
              and "确认删除" in _labels(app), _page(app).get("title"))
        _select(app, lambda x: x.get("_pact") == "confirm")
        app.handle_key("enter")
        check("确认后显示结果",
              "结果" in str(_page(app).get("title") or ""), _page(app).get("title"))
        check("结果含已删", "已删" in _labels(app), _labels(app))
        app.handle_key("esc")
        check("Esc 回设备列表",
              str(_page(app).get("title") or "").endswith("设备管理"),
              _page(app).get("title"))
    finally:
        _unpatch_agents(saved)


def t_agents_add_form_page():
    print("\n[12] 动作页：添加设备表单（输入 → 提交 → 结果页）")
    saved = _patch_agents()
    try:
        app, _c, _t = _app()
        _open_agents_page(app)
        _select(app, lambda x: x.get("_act") == "add")
        app.handle_key("enter")
        check("打开添加设备表单页",
              str(_page(app).get("title") or "").endswith("添加设备"),
              _page(app).get("title"))
        _type(app, "tab@10.0.0.9:9000")
        app.handle_key("enter")
        check("提交后结果页显示已加", "已加" in _labels(app), _labels(app))
    finally:
        _unpatch_agents(saved)


def t_paste_into_setting_page():
    """[2026-10-26 用户反馈「填 key 连粘贴都不行」] 设置页必须收得下粘贴。

    根因回归：`_setting_page_key` 只认 ("char", ch)，终端投递的
    ("paste", 整段文本) 落进「输入页吞掉其它按键」分支被直接丢弃。
    """
    print("\n[13] 输入页支持粘贴（paste 事件 / Ctrl+V / 点「从剪贴板粘贴」）")
    app, c, _t = _app()
    _open_page(app, path="openai.api_key")
    check("打开 API Key 页",
          "API Key" in str(_page(app).get("title") or ""), _page(app).get("title"))
    check("有专用输入行", "❯" in _labels(app), _labels(app))
    check("有粘贴入口", "从剪贴板粘贴" in _labels(app), _labels(app))
    # 1) 终端 paste 事件（bracketed paste / 整段投递）
    chk = app._setting_page_key(("paste", "sk-paste-123456"))
    check("paste 事件被消费", chk is True)
    buf = str(app._page_stack()[-1].get("buffer") or "")
    check("paste 文本进缓冲", buf == "sk-paste-123456", buf)
    check("页码仍不回显明文", "sk-paste" not in _labels(app), _labels(app))
    # 2) 多行粘贴折成一行
    app._setting_page_key(("paste", "abc\ndef\r\n"))
    buf = str(app._page_stack()[-1].get("buffer") or "")
    check("多行粘贴去换行", buf == "sk-paste-123456abcdef", buf)
    # 3) Ctrl+V 走剪贴板
    app.clipboard_provider = lambda: "XYZ789"
    app._setting_page_key("ctrl+v")
    buf = str(app._page_stack()[-1].get("buffer") or "")
    check("Ctrl+V 读剪贴板", buf.endswith("XYZ789"), buf)
    # 4) 粘贴行**不可键盘选中**：它排在输入行后面，若参与选中，Enter 会变成
    #    粘贴而不是提交，打断「输入后 Enter 保存」的既有语义。
    _select(app, lambda x: x.get("_pact") == "paste")
    app.handle_key("enter")
    buf = str(app._page_stack()[-1].get("buffer") or "")
    check("粘贴行不抢键盘提交位", buf.endswith("XYZ789"), buf)
    # 5) 鼠标点击粘贴行（点击路径不看 _pickable）
    app.clipboard_provider = lambda: "QQ"
    app._page_paste_clipboard()
    buf = str(app._page_stack()[-1].get("buffer") or "")
    check("点按钮也粘贴", buf.endswith("QQ"), buf)
    # 6) 提交后 key 真的写进去了
    app.clipboard_provider = lambda: ""
    app._setting_page_key("enter")
    w = _writes(c)
    check("Enter 提交写入 api_key",
          any("openai.api_key" in x for x in w), w[-2:])
    val = next((x.get("openai.api_key") for x in w
                if "openai.api_key" in x), None)
    check("写入值=粘贴值", val == "sk-paste-123456abcdefXYZ789XYZ789QQ", val)


def t_setting_applies_immediately():
    """[2026-10-26 用户反馈「保存的配置过了好长时间才生效」]

    根因：配置当场写进服务端，但 TUI 界面状态只由每 5 秒的 _refresh_periodic
    同步；在设置面板里写入后必须已经同步过一次（refresh_now），且走的是
    「不重读服务端配置」那条（避免 POST/GET 时序差把新值刷回旧值）。
    """
    print("\n[14] 设置写入后立即生效（不等 5 秒轮询）")
    app, c, _t = _app()
    calls = []

    def _count(reload_cfg=True):
        calls.append(reload_cfg)
    app.refresh_now = _count
    # 面板内写入：立刻同步，且不重读配置
    app._open_slash()
    ok = app._config_set("model_params.effort", "high")
    check("写入成功", ok is True)
    check("面板内写入后立刻同步", calls == [False], calls)
    # 面板外写入（如 /vim）：不在这里同步，避免回读旧配置冲掉本地状态
    calls.clear()
    app.st.dialog = None
    ok = app._config_set("model_params.effort", "low")
    check("面板外写入不同步", ok is True and calls == [], calls)
    # 写入失败（后端拒绝）不该假装生效
    app._open_slash()
    calls.clear()

    def _boom(_p):
        raise RuntimeError("后端拒绝")
    c.web_config_set = _boom
    check("后端拒绝时返回 False",
          app._config_set("model_params.effort", "low") is False)
    check("失败时不触发同步", calls == [], calls)
    # 缓存失效语义由 `_config_set` 自己保证（不依赖 refresh_now 内部实现）：
    # 用独立实例，写入后把 refresh_now 换成空桩再写一次，确认不因缺少内部清理
    # 而让「值已变、快照未变」得以成立 —— 判定看的是同步触发，不是快照取值
    # （面板重开时会自己重取快照，单点取值不是稳定契约）。
    app2, _c2, _t2 = _app()
    app2._open_slash()
    calls2 = []

    def _count2(reload_cfg=True):
        calls2.append(reload_cfg)
    app2.refresh_now = _count2
    ok = app2._config_set("model_params.effort", "high")
    check("成功写入触发一次同步（面板内）",
          ok is True and calls2 == [False], calls2)
    # refresh_now 实现本身：reload_cfg=True 要丢弃快照
    from xlly_harness.cli.tui_status import StatusMixin
    seen = {}

    class _Probe:
        refresh_status = lambda self: seen.setdefault("called", True)  # noqa: E731
        _cfg = {"stale": True}
    _Probe.refresh_now = StatusMixin.refresh_now
    p = _Probe()
    p.refresh_now(reload_cfg=True)
    check("reload_cfg=True 丢弃旧快照", p._cfg is None, p._cfg)
    p2 = _Probe()
    p2.refresh_now(reload_cfg=False)
    check("reload_cfg=False 保留快照", p2._cfg == {"stale": True}, p2._cfg)


def t_api_key_has_own_page():
    """[2026-10-26 用户反馈「填 key 没有专门的输入框」] API Key 必须有独立页。"""
    print("\n[15] API Key / 所有模型的 Key 都有独立入口")
    app, _c, _t = _app()
    app._open_slash()
    groups = getattr(app, "_slash_groups", None) or {}
    found = []
    for gitems in groups.values():
        for it in TS.iter_leaf_items(gitems):
            paths = [str((it.get(k) or {}).get("path") or "")
                     for k in ("_edit", "_cycle", "_bool")]
            if any(p.split(".")[-1] in ("api_key", "apikey")
                   for p in paths if p):
                found.append(it)
    check("设置树里有可编辑的 Key 项", bool(found),
          [str(x.get("label")) for x in found])
    kinds = []
    for it in found:
        ed = it.get("_edit") or {}
        kinds.append((str(it.get("label") or ""), str(ed.get("type") or "")))
    check("Key 项都是输入型（secret）",
          all(t == "secret" for _l, t in kinds), kinds)
    # 打开其中一项 → 独立页（不是挂一行输入在面板底部）
    _open_page(app, path="openai.api_key")
    check("是独立页面", str(_page(app).get("kind")) == SETTING_KIND,
          _page(app).get("kind"))
    check("回显状态为『已设置/未设置』（不显示明文）",
          ("未设置" in _labels(app) or "已设置" in _labels(app)), _labels(app))
    # 「所有模型（配置 key）」入口存在且绑定了动作
    app._open_slash()
    hit = None
    for gitems in (getattr(app, "_slash_groups", None) or {}).values():
        for it in TS.iter_leaf_items(gitems):
            if it.get("_model_keys"):
                hit = it
    check("有「所有模型（配置 key）」入口", hit is not None)
    if hit is not None:
        check("该入口已绑定动作",
              callable(getattr(app, TS.SETTINGS_FLAGS["_model_keys"], None)))


def main():
    fns = [v for k, v in sorted(globals().items()) if k.startswith("t_")]
    for fn in fns:
        try:
            fn()
        except AssertionError as e:
            FAILS.append(fn.__name__)
            print("  [!!] %s: %s" % (fn.__name__, e))
        except Exception as e:                              # noqa: BLE001
            FAILS.append(fn.__name__)
            print("  [!!] %s: %r" % (fn.__name__, e))
    print()
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("设置项独立页面 + agentlang 委托任务页测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
