# -*- coding: utf-8 -*-
"""TUI 工具刷屏回归：等待心跳原地刷新 + 长输出折叠。

[2026-11-15] 用户截图：同一件等待事实被追加 9 行（3 / 8.02 / 13 / 18 / 23 /
28.1 / 33.1 / 38.1 / 43.1 秒）。根因不是重复弹审批，而是
`agent/turn_budget._Watchdog`（STALL_REPORT_S=3.0 / STALL_REPORT_EVERY_S=5.0）
每 5 秒发一条**纯文本 note**，TUI 旧 note 分支逐条 append —— 9 次心跳 = 9 行。

本套件只加断言、不改既有用例，锁六件事：
  T1 9 拍 live 心跳 → 只占 1 张工具卡、卡内「等待」行数 = 1、秒数取最后一拍；
  T2 结果回填 → 同一张卡变结果行、等待字段清零、历史不残留中间态；
  T3 长输出折叠 → 3 行 + 「共 M 行」+「Ctrl+O 展开」，阈值来自配置项；
  T4 shell / 命令类走独立阈值（ui.tool_preview_lines_cmd，默认 10）；
  T5 7 个新 i18n key 在 10 个预设语种下均有译文、占位符已替换；
  T6 非 live 的普通 note 仍进对话（守卫不能被一刀切成「所有 note 都不显示」）。

运行：python tests/tui_tool_flood_test.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.cli import tui_app as V  # noqa: E402
from xlly_harness.cli import tui_loop as L  # noqa: E402
from xlly_harness.cli import ui_spec as U  # noqa: E402
from xlly_harness import i18n as I  # noqa: E402
from xlly_harness.client.api import XllyClient as _ApiClient  # noqa: E402

FAILS = []
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


class FakeClient(_ApiClient):
    """只实现本套件用得到的口子；不调父类构造（测试不需要真实 base_url）。"""

    def __init__(self):
        self.config_sets = {}

    def web_config_set(self, data):
        self.config_sets.update(data or {})
        return {"ok": True}

    def _req(self, method, path, payload=None, timeout=30):
        return {"ok": True}

    def status(self, retries=None):
        return {}


class FakeTerm:
    def __init__(self, size=(100, 40)):
        self._size = size

    def size(self):
        return self._size


def _app():
    return L.App(client=FakeClient(), term=FakeTerm())


def _card_lines(app, m, expanded=False, w=100):
    """工具卡渲染行（纯文本）。只渲染这一条消息，不受视口高度影响。"""
    return [U.plain(ln)
            for ln in V._tool_lines(m, w, expanded=expanded, st=app.st)]


#: 与用户截图一致的心跳时间点（首拍 3 秒，之后每 5 秒）
_SEEDS = (3.0, 8.02, 13.0, 18.0, 23.0, 28.1, 33.1, 38.1, 43.1)


def t1_t2_wait_then_result():
    print("\n[T1] 9 拍看门狗心跳只占 1 行（原地刷新）")
    app = _app()
    app.apply_event("tool_call", {"id": "c1", "name": "write_file",
                                  "args": {"path": "config.py"}})
    for secs in _SEEDS:
        app.apply_event("note", {
            "text": I.t("turn_budget.stall", tool="write_file", step=11,
                        seconds=secs),
            "live": "tool_wait", "tool": ["write_file"],
            "waited_s": secs, "step": 11})
    cards = [m for m in app.st.msgs if m.kind == "tool"]
    check("9 拍心跳只产生 1 张工具卡", len(cards) == 1, len(cards))
    check("历史消息总数 = 1（心跳不追加）", len(app.st.msgs) == 1,
          len(app.st.msgs))
    if cards:
        card = cards[0]
        check("秒数取最后一拍（43.1）", abs(float(card.wait_s) - 43.1) < 0.01,
              card.wait_s)
        check("步号取心跳上报（11）", int(card.wait_step) == 11, card.wait_step)
        shown = _card_lines(app, card)
        waits = [ln for ln in shown if "等待" in ln]
        check("卡内「等待」行数 = 1（旧实现为 9）", len(waits) == 1, waits)
        check("等待行带最后一拍秒数与步号",
              bool(waits) and "43" in waits[0] and "第 11 步" in waits[0],
              waits[:1])

    print("\n[T2] 结果回填：同一张卡变结果行，中间态不留历史")
    app.apply_event("tool_result", {"id": "c1", "name": "write_file",
                                    "ok": True, "preview": "a\nb\nc",
                                    "elapsed": 43.4})
    card = [m for m in app.st.msgs if m.kind == "tool"][0]
    check("pending 清零", card.pending is False, card.pending)
    check("等待字段全部清零",
          float(card.wait_s) == 0 and int(card.wait_step) == 0
          and not card.wait_text,
          (card.wait_s, card.wait_step, card.wait_text))
    check("结果不新增消息（仍 1 条）", len(app.st.msgs) == 1, len(app.st.msgs))
    shown = "\n".join(_card_lines(app, card))
    check("卡内不再出现「等待」", "等待" not in shown, shown)
    check("同一行转成结果行（· 3 行）", "3 行" in shown, shown)


def t3_long_preview_fold_and_expand():
    print("\n[T3] 长输出折叠：3 行 + 「共 30 行」，Ctrl+O 展开看全")
    app = _app()
    body = "\n".join("输出第%02d行" % i for i in range(1, 31))
    m = V.Msg("tool", name="read_file", args={"path": "big.log"},
              preview=body, ok=True, lines_n=30)
    app.st.msgs = [m]
    folded = _card_lines(app, m)
    visible = [ln for ln in folded if "输出第" in ln]
    check("折叠态只显示 3 行", len(visible) == 3, len(visible))
    check("折叠提示带总行数「共 30 行」",
          any("共 30 行" in ln for ln in folded), folded[-1:])
    check("折叠提示带「Ctrl+O 展开」",
          any("Ctrl+O 展开" in ln for ln in folded), folded[-1:])
    # 阈值来自配置项 ui.tool_preview_lines，不是写死的 3
    app.st.tool_preview_lines = 8
    n8 = [ln for ln in _card_lines(app, m) if "输出第" in ln]
    check("阈值可配：设 8 行就显示 8 行", len(n8) == 8, len(n8))
    app.st.tool_preview_lines = 3
    # Ctrl+O 走界面上已有的键路径（与 tui_app_test T98 同一条）
    app.handle_key("ctrl+o")
    check("Ctrl+O 打开了工具详情", app.st.show_tool_detail is True,
          app.st.show_tool_detail)
    full = [ln for ln in _card_lines(app, m,
                                     expanded=app.st.show_tool_detail)
            if "输出第" in ln]
    check("展开后 30 行全部可见", len(full) == 30, len(full))


def t4_cmd_preview_uses_own_cap():
    print("\n[T4] shell / 命令类走独立阈值（ui.tool_preview_lines_cmd）")
    app = _app()
    body = "\n".join("log line %02d" % i for i in range(1, 13))
    m = V.Msg("tool", name="run_shell", args={"command": "make test"},
              preview=body, ok=True, lines_n=12)
    app.st.msgs = [m]
    shown = [ln for ln in _card_lines(app, m) if "log line" in ln]
    check("命令类默认折叠 10 行", len(shown) == 10, len(shown))
    app.st.tool_preview_lines_cmd = 5
    n5 = [ln for ln in _card_lines(app, m) if "log line" in ln]
    check("命令类阈值可配：设 5 行就显示 5 行", len(n5) == 5, len(n5))


#: 本次新增的 7 个 key：(key, 占位符实参, 渲染结果里必须出现的数字)
_KEYS = (
    ("tui.tool.waiting", {"seconds": 8, "step": 11}, ("8", "11")),
    ("tui.tool.waiting_nostep", {"seconds": 8}, ("8",)),
    ("tui.tool.fold", {"rest": 27, "total": 30}, ("27", "30")),
    ("ui.tool_preview_lines.label", {}, ()),
    ("ui.tool_preview_lines.note", {"n": 3}, ("3",)),
    ("ui.tool_preview_lines_cmd.label", {}, ()),
    ("ui.tool_preview_lines_cmd.note", {"n": 10}, ("10",)),
)


def t5_i18n_all_languages():
    print("\n[T5] 7 个新 key × 10 语种：无缺译、无残留占位符")
    bad = []
    for code in I.LANGS:
        I.set_language(code, persist=False)
        for key, kw, nums in _KEYS:
            got = str(I.t(key, **kw))
            if (not got) or got == key or "{" in got or "}" in got \
                    or any(n not in got for n in nums):
                bad.append((code, key, got))
    check("10 语种 × 7 key 全部有译文且占位符已替换", not bad, bad[:3])
    I.set_language("zh", persist=False)
    zh = I.t("tui.tool.waiting", seconds=8, step=11)
    check("zh 等待文案可读", zh == "等待 8 秒（第 11 步）", zh)
    zhf = I.t("tui.tool.fold", rest=27, total=30)
    check("zh 折叠文案带总行数", "共 30 行" in zhf and "Ctrl+O" in zhf, zhf)


def t6_plain_note_still_goes_to_chat():
    print("\n[T6] 非 live 的普通 note 仍进对话（守卫不被一刀切）")
    app = _app()
    app.apply_event("note", {"text": "普通系统提示"})
    check("普通 note 进对话", len(app.st.msgs) == 1
          and app.st.msgs[0].kind == "notice", app.st.msgs)


def t7_expanded_uses_event_full_not_truncated_preview():
    print("\n[T7] Ctrl+O 展开用事件 full；旧事件缺 full 时回退 preview")
    app = _app()
    full = "\n".join("完整输出第%02d行" % i for i in range(1, 25))
    preview = "[截断预览] 只保留头部"
    app.apply_event("tool_call", {"id": "c-full", "name": "read_file",
                                  "args": {"path": "big.log"}})
    app.apply_event("tool_result", {
        "id": "c-full", "name": "read_file", "ok": True,
        "preview": preview, "full": full, "elapsed": 1.2})
    card = [m for m in app.st.msgs if m.kind == "tool"][0]

    folded = "\n".join(_card_lines(app, card))
    check("折叠态仍只显示 preview，不提前铺全文",
          "完整输出第24行" not in folded, folded[-300:])
    expanded = "\n".join(_card_lines(app, card, expanded=True))
    shown = [ln for ln in expanded.splitlines() if "完整输出第" in ln]
    check("展开态显示 full 的全部 24 行（旧实现只显示 preview）",
          len(shown) == 24 and "完整输出第24行" in expanded,
          "可见完整行数=%d" % len(shown))
    check("展开态不再把截断 preview 当成正文", preview not in expanded,
          preview)

    old = _app()
    old.apply_event("tool_call", {"id": "c-old", "name": "read_file",
                                  "args": {"path": "old.log"}})
    old.apply_event("tool_result", {
        "id": "c-old", "name": "read_file", "ok": True,
        "preview": "旧服务端只有 preview", "elapsed": 0.2})
    old_card = [m for m in old.st.msgs if m.kind == "tool"][0]
    old_expanded = "\n".join(_card_lines(old, old_card, expanded=True))
    check("旧事件没有 full 时仍展开 preview（向后兼容）",
          "旧服务端只有 preview" in old_expanded, old_expanded[-300:])


def t8_full_is_sanitized_and_cache_invalidates():
    print("\n[T8] full 同样清理控制序列；等长全文变化也必须使渲染缓存失效")
    app = _app()
    m = V.Msg("tool", name="read_file", args={"path": "cache.log"},
              preview="", ok=True)
    m.full = "FULL-A"
    app.st.msgs = [m]
    app.st.show_tool_detail = True
    first = U.plain("\n".join(V._msg_lines(m, app.st, 100)))
    check("消息级渲染使用 full", "FULL-A" in first, first[-300:])

    # 与 FULL-A 等长：只把 len(full) 放进缓存键不足以发现变化。
    m.full = "FULL-B"
    second = U.plain("\n".join(V._msg_lines(m, app.st, 100)))
    check("等长 full 更新后不命中旧缓存",
          "FULL-B" in second and "FULL-A" not in second, second[-300:])

    m.full = "\x1b[2J危险输出\r第二行"
    raw = "\n".join(V._msg_lines(m, app.st, 100))
    check("full 中的清屏 ESC 序列被清除（与 preview 同一入口）",
          "\x1b[2J" not in raw, repr(raw[-200:]))
    check("full 清理后正文仍保留", "危险输出" in U.plain(raw),
          U.plain(raw)[-200:])


def t9_history_replay_keeps_bounded_detail():
    print("\n[T9] 历史回放：preview 截 800，full 保留到 8000，不无限载入")
    app = _app()
    out = "\n".join("历史输出第%03d行" % i for i in range(1, 101))
    app._load_history({"messages": [
        {"role": "assistant", "content": "", "tool_calls": [{
            "id": "hc1", "function": {"name": "read_file",
                                      "arguments": {"path": "old.log"}}}]},
        {"role": "tool", "tool_call_id": "hc1", "content": out},
    ]})
    cards = [m for m in app.st.msgs if m.kind == "tool"]
    check("历史工具卡已还原", len(cards) == 1, len(cards))
    if not cards:
        return
    m = cards[0]
    check("历史 preview 仍限 800 字符", m.preview == out[:800], len(m.preview))
    check("历史 full 保存已有内容（当前缺失则 RED）",
          m.full == out[:8000], len(getattr(m, "full", "")))
    expanded = "\n".join(_card_lines(app, m, expanded=True))
    check("历史展开能看到 800 字符之后的内容",
          "历史输出第100行" in expanded, expanded[-300:])

    huge = "x" * 12000
    app2 = _app()
    app2._load_history({"messages": [
        {"role": "assistant", "content": "", "tool_calls": [{
            "id": "hc2", "function": {"name": "read_file", "arguments": {}}}]},
        {"role": "tool", "tool_call_id": "hc2", "content": huge},
    ]})
    m2 = [m for m in app2.st.msgs if m.kind == "tool"][0]
    check("超过 8000 的历史 full 被限量",
          len(getattr(m2, "full", "")) == 8000, len(getattr(m2, "full", "")))


def main():
    print("TUI 工具刷屏回归：等待心跳原地刷新 + 长输出折叠")
    I.set_language("zh", persist=False)
    t1_t2_wait_then_result()
    t3_long_preview_fold_and_expand()
    t4_cmd_preview_uses_own_cap()
    t5_i18n_all_languages()
    t6_plain_note_still_goes_to_chat()
    t7_expanded_uses_event_full_not_truncated_preview()
    t8_full_is_sanitized_and_cache_invalidates()
    t9_history_replay_keeps_bounded_detail()
    print("\n" + "-" * 46)
    if FAILS:
        print("[!!] 失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("[ok] 全部通过（%d 项断言）" % TOTAL[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
