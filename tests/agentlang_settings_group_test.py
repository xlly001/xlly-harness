"""agentlang 必须在 TUI 设置里可见且可配置（防止「搜 agentlang 找不到」回归）。

复现 _open_slash 的分组逻辑：cross_device_items()（设备管理入口）+ build_cli_settings_extra()
（CLI schema 自动注入）拼成 items，再按 _header 拆成组。断言：
  1. 存在一个名为「agentlang 跨设备互联」的组；
  2. 该组同时含「设备管理（名册）」操作入口与 `agents.*` 配置键（如「总开关」）；
  3. 不再有另一个名为「跨设备互联」的独立组（两者必须合并，否则用户会看漏）。
"""
import sys

sys.path.insert(0, ".")

from xlly_harness.cli import tui_settings as ts


def _build_groups():
    items = ts.cross_device_items()
    items = items + ts.build_cli_settings_extra(items, lambda p: None)
    groups, _top, _cur = {}, [], None
    for it in items:
        if it.get("_header"):
            _cur = str(it.get("label") or "")
            if _cur not in groups:
                _top.append(_cur)
            groups.setdefault(_cur, [])
        elif _cur:
            groups[_cur].append(it.get("label"))
    return _top, groups


def test_agentlang_group_visible_and_merged():
    top, groups = _build_groups()
    name = "agentlang 跨设备互联"
    assert name in groups, "agentlang 组应存在，实际顶层组：%s" % top
    labels = groups[name]
    assert "设备管理（名册）" in labels, "agentlang 组应含「设备管理」入口"
    assert "总开关" in labels, "agentlang 组应含 agents.* 配置键（如总开关）"
    assert "跨设备互联" not in groups, "不应再有独立的「跨设备互联」组，须与 agentlang 组合并"
    # 设备管理入口应带动作标记 _agents
    dev = [it for it in ts.cross_device_items() if it.get("label") == "设备管理（名册）"]
    assert dev and dev[0].get("_agents"), "设备管理入口必须绑定 _agents 动作"


if __name__ == "__main__":
    test_agentlang_group_visible_and_merged()
    print("agentlang 设置组可见性测试通过")
