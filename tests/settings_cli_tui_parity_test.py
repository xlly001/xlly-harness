"""设置统一回归：CLI 设置面有的配置键，TUI 设置面必须也都有（反之亦然）。

用户硬性要求：cli 有的 tui 要有，tui 有的 cli 也要有 —— 两个只是不同界面，
后端配置同一份。本测试把两端「能改到的配置键集合」枚举出来做对称差，
任何一端独有都算失败（防止日后有人只给 CLI 或只给 TUI 加设置导致两端漂移）。

数据源：CLI 与 TUI 都从 cli/setup.py 的 _ALL_SETTINGS 唯一 schema 派生
（CLI `xlly setup` → e 全部设置遍历它；TUI build_cli_settings_extra 也遍历它）。
"""
import sys

sys.path.insert(0, ".")

from xlly_harness.cli import setup as S
from xlly_harness.cli import tui_settings as ts


def _paths_from_all_settings():
    out = set()
    for _gname, gitems in S._ALL_SETTINGS:
        for sec, key, *_ in gitems:
            out.add(("%s.%s" % (sec, key)) if sec else str(key))
    return out


def _paths_from_tui(items):
    out = set()
    for it in items:
        p = (it.get("_bool", {}) or {}).get("path") \
            or (it.get("_cycle", {}) or {}).get("path") \
            or (it.get("_edit", {}) or {}).get("path")
        if p:
            out.add(p)
    return out


def test_cli_tui_settings_parity():
    cli = _paths_from_all_settings()
    # TUI 注入时传入空 items，确保不跳过任何键（拿到 _ALL_SETTINGS 全集）
    tui = _paths_from_tui(ts.build_cli_settings_extra([], lambda p: None))

    assert cli, "_ALL_SETTINGS 不应为空"
    only_cli = sorted(cli - tui)
    only_tui = sorted(tui - cli)
    assert not only_cli, "CLI 有但 TUI 没有的配置键（必须补齐）:\n  " + "\n  ".join(only_cli)
    assert not only_tui, "TUI 有但 CLI 没有的配置键（需确认 CLI 也暴露）:\n  " + "\n  ".join(only_tui)


if __name__ == "__main__":
    test_cli_tui_settings_parity()
    print("设置 CLI/TUI 统一（对称差为空）测试通过")
