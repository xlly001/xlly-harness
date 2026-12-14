"""Z4 回归：大屏零事件态必须可辨识，且注入事件后必须消失。

守的是什么：`/monitor` 的总线当前**没有任何发布者**，所以空帧是常态。
把「没人发布」画成「暂无事件」会让用户以为 agent 没在跑；但只加文案不验
「事件来了就消失」，会做成一个永远显示「无数据源」的假实现。两个方向都测：

  · 空状态（source_connected=False）→ 含 `monitor.no_source` 与来源说明；
  · 注入一条事件 → 两条文案都必须消失；
  · 置 source_connected=True 后再空 → 不再说「没有发布者」，回到「暂无会话」。
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import tui_monitor as M                      # noqa: E402
from xlly_harness.i18n import LANGS, _MESSAGES, t, load_all_languages  # noqa: E402

_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def check(name, cond, extra=""):
    if cond:
        print("  [ok] " + name)
    else:
        print("  [!!] " + name + ((" -> " + str(extra)) if extra else ""))
        check.fails += 1


check.fails = 0


def _frame(state, now=1300.0):
    return _ANSI.sub("", "\n".join(M.render_monitor(state, 100, 30, now=now)))


def t_i18n():
    print("\n[1] 多语言：空态两条文案 10 语齐全")
    load_all_languages()
    for key in ("monitor.no_source", "monitor.no_source.hint"):
        item = _MESSAGES.get(key) or {}
        missing = [lang for lang in LANGS if not item.get(lang)]
        check("%s 10 语种无缺项" % key, not missing, missing)
        check("t(%r) 能渲染" % key, t(key) != key, t(key))


def t_empty_shows_source():
    print("\n[2] 零事件 + 未接线 → 明确标注无发布者")
    st = M.MonitorState(started_at=1000.0)
    txt = _frame(st)
    check("含 monitor.no_source", t("monitor.no_source") in txt, txt)
    check("含数据源说明", t("monitor.no_source.hint") in txt, txt)
    check("不再误报「暂无会话」", t("monitor.focus.empty") not in txt, txt)


def t_event_clears_notice():
    print("\n[3] 注入一条事件后，空态文案必须消失（防「永远显示」）")
    st = M.MonitorState(started_at=1000.0)
    M.apply_event(st, M.Event(kind="token", session_id="s1", seq=1,
                              ts=1000.0, payload={"total_tokens": 12}),
                  now=1000.0)
    txt = _frame(st)
    check("monitor.no_source 已消失", t("monitor.no_source") not in txt, txt)
    check("数据源说明已消失", t("monitor.no_source.hint") not in txt, txt)
    check("会话 id 已出现在帧里", "s1" in txt, txt)


def t_connected_empty():
    print("\n[4] 已接线（source_connected=True）后空态 → 回到「暂无会话」")
    st = M.MonitorState(started_at=1000.0)
    st.source_connected = True
    txt = _frame(st)
    check("不再说「没有发布者」", t("monitor.no_source") not in txt, txt)
    check("改用 monitor.focus.empty", t("monitor.focus.empty") in txt, txt)


if __name__ == "__main__":
    t_i18n()
    t_empty_shows_source()
    t_event_clears_notice()
    t_connected_empty()
    print()
    if check.fails:
        print("失败 %d 项" % check.fails)
        sys.exit(1)
    print("大屏空态可辨识双向回归全部通过")
