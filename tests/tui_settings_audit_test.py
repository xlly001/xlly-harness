"""TUI 设置全量体检 + agentlang 探活/委派回归。

用户反馈：
  · 设置里很多项「点了没反应」
  · 点 agentlang 组里的「探活」「委派任务」毫无反应

根因（本测试守护）：
  1) _dialog_select 分发前把 st.dialog 置空、选择弹窗挂 st.popup；
     _agents_ask 里 `dlg = self.st.dialog` 为 None 直接 return
     -> 输入框根本没建起来（真·毫无反应）。
  2) _popup_select 在 _fn(...) 之后无条件 _open_slash(keep_pos=True)
     -> 把刚建好的 _editing 输入框冲掉。

修复：
  · _agents_ask：先关弹窗、重开 slash 层，再挂 _editing 输入框。
  · _popup_select：检测到 _editing 已挂上就不再重建面板。

测试内容：
  A. 静态审计：遍历 _slash_groups 每一组每一项，找出没有 SETTINGS_FLAGS 绑定的
     「死项」（这类项回车会落到「设置项未绑定动作」= 点了没反应）。
  B. 功能：真实驱动 App 走 agentlang 探活 / 委派全链路
     （选择弹窗 -> 内部输入框 -> 回调 -> notice 反馈）。

transport / registry 全部打桩，绝不联网、不写真实名册。
"""
import os
import sys

# [2026-10-26 挂入 run_quick] run_quick 以 `python tests/xxx.py` 启动，sys.path[0]
# 只有 tests/ 目录；不把仓库根加进来，`import xlly_harness` 会 ModuleNotFoundError。
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tui_app_test import _app  # noqa: E402
from xlly_harness.cli.tui_settings import SETTINGS_FLAGS  # noqa: E402
from xlly_harness.agents_lang import registry as R  # noqa: E402
from xlly_harness.agents_lang import transport as T  # noqa: E402


def check(name, cond, extra=""):
    if cond:
        print("  [ok] " + name)
    else:
        print("  [!!] " + name + ((" -> " + str(extra)) if extra else ""))
        check.fails += 1


check.fails = 0


# ── 打桩：固定一台在线设备，transport 立即返回，不走网络 ──────────────
_FAKE_PEER = {"name": "phone", "host": "127.0.0.1", "port": 1,
              "enabled": True}
_orig = {}


def _patch():
    _orig["list_peers"] = R.list_peers
    _orig["get"] = R.get
    _orig["hello"] = T.hello
    _orig["delegate"] = T.delegate
    R.list_peers = lambda *a, **k: [dict(_FAKE_PEER)]
    R.get = lambda name, *a, **k: (dict(_FAKE_PEER)
                                   if str(name) == "phone" else None)
    T.hello = lambda p, timeout=None: {
        "ok": True, "info": {"platform": "linux", "model": "test-model"}}
    T.delegate = lambda p, text, timeout=None, task_id="": {
        "ok": True, "reply": {"text": "已收到：" + str(text)}}


def _unpatch():
    for k in ("list_peers", "get"):
        if k in _orig:
            setattr(R, k, _orig[k])
    for k in ("hello", "delegate"):
        if k in _orig:
            setattr(T, k, _orig[k])


def _agentlang_header(app):
    for it in (getattr(app, "_slash_top", None) or []):
        if "agentlang" in str(it.get("label") or "").lower():
            return it
    return None


def _enter_agentlang_page(app):
    """走真实按键：设置 → agentlang 组 → 设备管理项（回车）→ 设备列表页。"""
    app._open_slash()
    hdr = _agentlang_header(app)
    if hdr is None:
        return False
    app._open_slash_group(hdr)
    items = app.st.dialog.get("items") or []
    idx = next((i for i, x in enumerate(items) if x.get("_agents")), None)
    if idx is None:
        return False
    app.st.dialog["sel"] = idx
    app.handle_key("enter")     # -> _settings_agents -> 设备列表页(kind=setting)
    return str((app.st.dialog or {}).get("kind") or "") == "setting"


def _page_items(app):
    return list((app.st.dialog or {}).get("items") or [])


def _page_labels(app):
    return "\n".join(str(x.get("label") or "") for x in _page_items(app))


def _select_item(app, pred):
    """把页面选中行移到第一个满足 pred 的条目（模拟用户上下移动）。"""
    items = _page_items(app)
    idx = next((i for i, x in enumerate(items) if pred(x)), None)
    if idx is None:
        return False
    app.st.dialog["sel"] = idx
    return True


def _notices_since(app, before):
    return [m for m in app.st.msgs[before:] if getattr(m, "kind", "") == "notice"]


# ══════════════════════════════════════════════════════
# A. 静态审计：找出没有动作绑定的死项
# ══════════════════════════════════════════════════════
def t_a_dead_items_audit():
    print("\n[A] 设置项动作绑定审计（找『点了没反应』的死项）")
    app, _c, _t = _app()
    app._open_slash()
    groups = getattr(app, "_slash_groups", None) or {}
    total = 0
    dead = []
    from xlly_harness.cli.tui_settings import iter_leaf_items
    for gname, items in groups.items():
        for it in iter_leaf_items(items):
            if it.get("_header") or it.get("_back"):
                continue
            total += 1
            if not any(it.get(f) for f in SETTINGS_FLAGS):
                dead.append("%s / %s" % (gname, it.get("label")))
    check("设置了至少 1 个组、1 个可操作项", bool(groups) and total > 0,
          "groups=%d total=%d" % (len(groups), total))
    print("     共 %d 组 / %d 个可操作项" % (len(groups), total))
    check("没有『未绑定动作』的死项", not dead,
          "; ".join(dead[:12]) + ("" if len(dead) <= 12
                                  else " …共 %d 个" % len(dead)))


# ══════════════════════════════════════════════════════
# B. 功能：探活全链路
# ══════════════════════════════════════════════════════
def t_b_ping_flow():
    print("\n[B] agentlang 探活：设备列表页 -> 选设备 -> 结果页 -> notice")
    _patch()
    try:
        app, _c, _t = _app()
        check("进入设备管理的设备列表页", _enter_agentlang_page(app))
        check("设备页列出探活入口",
              _select_item(app, lambda x: x.get("_act") == "ping"))
        app.handle_key("enter")
        check("打开选设备页", "探活" in str((app.st.dialog or {}).get("title") or ""),
              (app.st.dialog or {}).get("title"))
        check("选中设备", _select_item(app, lambda x: x.get("_pact") == "peer"))
        before = len(app.st.msgs)
        app.handle_key("enter")
        labels = _page_labels(app)
        check("探活结果页出现（kind=setting）",
              str((app.st.dialog or {}).get("kind") or "") == "setting")
        check("结果显示在线设备", "在线" in labels and "phone" in labels, labels)
        got = _notices_since(app, before)
        check("探活产生了反馈 notice", bool(got), got)
        check("反馈含在线/离线结果",
              bool(got) and ("在线" in got[-1].text or "离线" in got[-1].text),
              got[-1].text if got else "")
        app.handle_key("esc")
        check("Esc 结果页回设备列表",
              "设备管理" in str((app.st.dialog or {}).get("title") or ""),
              (app.st.dialog or {}).get("title"))
    finally:
        _unpatch()


# ══════════════════════════════════════════════════════
# B2. 功能：委派任务全流程（设备列表 → 设备 → 任务页 → 发送 → 回执）
# ══════════════════════════════════════════════════════
def t_b2_delegate_flow():
    print("\n[B2] agentlang 委派：设备页 -> 选设备 -> 任务页 -> 发送 -> 回执")
    _patch()
    try:
        app, _c, _t = _app()
        check("进入设备管理", _enter_agentlang_page(app))
        check("选中设备打开委托页",
              _select_item(app, lambda x: x.get("_pact") == "peer"))
        app.handle_key("enter")
        title = str((app.st.dialog or {}).get("title") or "")
        check("委托任务页面包屑正确",
              title == "设置 › agentlang 跨设备互联 › 设备管理 › 委托任务",
              title)
        for ch in "说句话":
            app.handle_key(("char", ch))
        before = len(app.st.msgs)
        app.handle_key("enter")         # 发送 -> _agents_act("delegate", ...)
        labels = _page_labels(app)
        check("发送结果同页显示", "发送结果" in labels, labels)
        check("回执出现在页面上", "它回了" in labels and "说句话" in labels,
              labels)
        got = _notices_since(app, before)
        check("委派产生了反馈 notice", bool(got), got)
        check("反馈含对方回执", bool(got) and "它回了" in got[-1].text,
              got[-1].text if got else "")
        app.handle_key("esc")
        check("Esc 回设备列表",
              "设备管理" in str((app.st.dialog or {}).get("title") or ""))
    finally:
        _unpatch()


# ══════════════════════════════════════════════════════
# C. 功能：看名册 / 添加（无地址）也必须有反应
# ══════════════════════════════════════════════════════
def t_c_roster_and_add():
    print("\n[C] 设备管理：设备列表页本身即名册 / 添加设备页可提交")
    _patch()
    try:
        app, _c, _t = _app()
        _enter_agentlang_page(app)
        labels = _page_labels(app)
        check("设备列表页列出名册设备", "phone" in labels, labels)
        check("添加设备入口存在",
              _select_item(app, lambda x: x.get("_act") == "add"), labels)
        app.handle_key("enter")
        title = str((app.st.dialog or {}).get("title") or "")
        check("打开添加设备输入页", title.endswith("添加设备"), title)
        check("输入页有提交行",
              any(x.get("_pact") == "submit" for x in _page_items(app)))
        app.handle_key("esc")
        check("Esc 逐级回设备列表",
              "设备管理" in str((app.st.dialog or {}).get("title") or ""))
        before = len(app.st.msgs)
        _select_item(app, lambda x: x.get("_act") == "ping_all")
        app.handle_key("enter")
        check("探活全部有反馈（结果页或 notice）",
              str((app.st.dialog or {}).get("kind") or "") == "setting"
              or bool(_notices_since(app, before)),
              (app.st.dialog or {}).get("title"))
    finally:
        _unpatch()


# ══════════════════════════════════════════════════════
# D. 统一：从设置打开的二级页，Esc 必须回到设置（不再掉回对话）
# ══════════════════════════════════════════════════════
def t_d_secondary_page_returns_to_settings():
    print("\n[D] 设置 -> 全部命令：Esc 回设置面板（统一交互）")
    app, _c, _t = _app()
    app._open_slash()
    check("设置面板已打开",
          str((app.st.dialog or {}).get("kind") or "") == "slash",
          (app.st.dialog or {}).get("kind"))
    app._settings_open_commands({})
    dlg = app.st.dialog or {}
    check("命令表已打开", str(dlg.get("kind") or "") == "commands",
          dlg.get("kind"))
    check("命令表带 _from_slash 标记（记录来路）", bool(dlg.get("_from_slash")),
          dlg.get("_from_slash"))
    app.handle_key("esc")
    back = app.st.dialog or {}
    check("Esc 后回到设置面板（不是掉回对话）",
          str(back.get("kind") or "") == "slash", back.get("kind"))
    check("回落后设置项仍在", len(back.get("items") or []) > 0,
          len(back.get("items") or []))


# ══════════════════════════════════════════════════════
# E. 设置组子页：Esc 回一级列表（用户两次反馈的那条）
# ══════════════════════════════════════════════════════
def t_e_group_subpage_esc_returns_to_top():
    print("\n[E] 设置组子页：Esc 回一级列表并选中原组，再按 Esc 才关闭")
    app, _c, _t = _app()
    app._open_slash()
    groups = [x for x in (getattr(app, "_slash_top", None) or [])
              if x.get("_group")]
    check("一级页至少有一个可进入的组", bool(groups), len(groups))
    if not groups:
        return
    g = groups[0]
    gname = str(g.get("label") or "")
    app._open_slash_group(g)
    dlg = app.st.dialog or {}
    check("进入组子页（带 _group_path）", bool(dlg.get("_group_path")),
          dlg.get("title"))
    check("组子页首项是「← 返回设置」",
          bool((dlg.get("items") or [{}])[0].get("_back")))
    app.handle_key("esc")
    back = app.st.dialog or {}
    check("Esc 后仍停在设置面板（没掉回对话）",
          str(back.get("kind") or "") == "slash", back.get("kind"))
    check("已回到一级列表（不再带 _group_path）",
          not back.get("_group_path"), back.get("_group_path"))
    items = back.get("items") or []
    sel = int(back.get("sel") or 0)
    got = str((items[sel] if 0 <= sel < len(items) else {}).get("label") or "")
    check("选中项回到刚才那一组", got == gname, "%r != %r" % (got, gname))
    app.handle_key("esc")
    check("一级页再按 Esc 才真正关闭设置", app.st.dialog is None,
          app.st.dialog)


# ══════════════════════════════════════════════════════
# F. 配置=计划 时，启动必须补同步只读闸门（只补开、不补关）
# ══════════════════════════════════════════════════════
def t_f_plan_gate_synced_on_startup():
    print("\n[F] 计划模式重启：只读闸门补同步")
    app, c, _t = _app()
    app.st.connected = True
    app._cfg = {"ui": {"agent_mode": "plan"}}
    app.refresh_status()
    paths = [p for _m, p in c.reqs]
    check("启动补发了一次 set_readonly",
          paths.count("/v1/mode/readonly") == 1, paths)
    payloads = [pl for (p, pl) in c.req_payloads
                if p == "/v1/mode/readonly"]
    check("同步的是「开」", bool(payloads) and payloads[-1] == {"on": True},
          payloads)
    app.refresh_status()
    check("第二次刷新不重复发",
          [p for _m, p in c.reqs].count("/v1/mode/readonly") == 1, c.reqs)

    # 非计划模式绝不能自动「关」：那会清掉别的进程 /plan 留下的待批准计划
    app2, c2, _t2 = _app()
    app2.st.connected = True
    app2._cfg = {"ui": {"agent_mode": "chat"}}
    app2.refresh_status()
    check("非计划模式不发关闸请求",
          "/v1/mode/readonly" not in [p for _m, p in c2.reqs], c2.reqs)


if __name__ == "__main__":
    t_a_dead_items_audit()
    t_b_ping_flow()
    t_b2_delegate_flow()
    t_c_roster_and_add()
    t_d_secondary_page_returns_to_settings()
    t_e_group_subpage_esc_returns_to_top()
    t_f_plan_gate_synced_on_startup()
    print()
    if check.fails:
        print("失败 %d 项" % check.fails)
        sys.exit(1)
    print("TUI 设置体检 + agentlang 全链路测试全部通过")
