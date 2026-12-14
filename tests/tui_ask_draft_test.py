# -*- coding: utf-8 -*-
"""ask 面板与输入框草稿的隔离回归。

[2026-10-31 用户实测]
  「输入框内有文字、又有需要用户决定的按钮时，按下 enter 会把输入框
   文本也发送出去。那段文本是之前想说的，不是给问题的回复。」

根因：`_open_ask` 不动输入框，Enter 分支直接把 `st.composer` 当成
「对这道题的文字回答」提交。
修法：面板弹出时把草稿暂存到 `app._ask_draft` 并清空输入框；作答或
跳过后还原。本测试锁四件事：
  1. 弹出面板 -> 输入框清空、草稿进 `_ask_draft`；
  2. 此时 Enter -> 提交的是选中按钮标签，草稿一个字都没发出去；
  3. 作答后草稿自动回到输入框（不丢用户之前打的字）；
  4. 空输入框的原有行为不变（Enter = 提交选中按钮）。

运行：python tests/tui_ask_draft_test.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

os.environ["XLLY_FORCE_COLOR"] = "1"

from tui_app_test import _app  # noqa: E402
from xlly_harness.cli import tui_i18n as I  # noqa: E402
from xlly_harness.cli import tui_panelview as PV  # noqa: E402
from xlly_harness.cli import ui_spec as U  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + str(name)
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


DRAFT = "这是我之前想说的话，还没发出去"


def _open(app, options=("确认执行", "取消"), allow_input=True):
    app._open_ask({"question": "要我执行吗？",
                   "options": list(options),
                   "allow_input": allow_input})


# 1) 草稿暂存 + 输入框清空
app, client, term = _app()
app.st.composer = DRAFT
app.st.cur = 4
_open(app)
check("弹出面板后输入框已清空", app.st.composer == "", repr(app.st.composer))
check("草稿被暂存", getattr(app, "_ask_draft", None) is not None)
check("暂存内容与原文一致", (app._ask_draft or ("", 0))[0] == DRAFT)
check("光标位置也记下了", (app._ask_draft or ("", 0))[1] == 4)

# 2) 此时 Enter 只能提交选中按钮，绝不能把草稿发出去
app.handle_key("enter")
_sent = client.answers[-1][1] if client.answers else None
check("已经提交了一条回答", bool(client.answers), client.answers)
check("提交的是按钮标签", _sent == "确认执行", repr(_sent))
check("草稿没有被当成回答发出去", _sent != DRAFT, repr(_sent))

# 3) 作答后草稿自动还原
check("作答后草稿回到输入框", app.st.composer == DRAFT, repr(app.st.composer))
check("暂存槽已清空", getattr(app, "_ask_draft", None) is None)

# 4) 空输入框的人原有行为不变：Enter = 选中按钮
app2, client2, _t2 = _app()
_open(app2)
check("无草稿时不动暂存槽", getattr(app2, "_ask_draft", None) is None)
app2.handle_key("enter")
check("无草稿时 Enter 仍提交选中按钮",
      (client2.answers[-1][1] if client2.answers else None) == "确认执行",
      client2.answers)

# 5) allow_input=False（只能选按钮）时，草稿同样不会被误发
app3, client3, _t3 = _app()
app3.st.composer = DRAFT
_open(app3, allow_input=False)
check("只能选按钮时草稿也已暂存",
      (getattr(app3, "_ask_draft", None) or ("", 0))[0] == DRAFT)
app3.handle_key("enter")
check("只能选按钮时提交的是标签",
      (client3.answers[-1][1] if client3.answers else None) == "确认执行",
      client3.answers)
check("只能选按钮时草稿未被发出",
      all(t != DRAFT for _i, t in client3.answers), client3.answers)

# 6) Esc 跳过也要还原草稿
app4, client4, _t4 = _app()
app4.st.composer = DRAFT
_open(app4)
app4.handle_key("esc")
check("Esc 跳过后草稿同样还原", app4.st.composer == DRAFT, repr(app4.st.composer))

# 7) 面板没作答、回合就被收尾（中断/出错）也要还原，别把用户打的字吞了
app5, client5, _t5 = _app()
app5.st.composer = DRAFT
_open(app5)
check("中断前草稿已暂存",
      (getattr(app5, "_ask_draft", None) or ("", 0))[0] == DRAFT)
app5.apply_event("end", {"status": "interrupted"})
check("中断收尾后草稿也还原", app5.st.composer == DRAFT, repr(app5.st.composer))

# ── [A-03] 提交失败不得丢待审批状态 ─────────────────────────────────
# 旧实现在提交前就 `_clear_ask()`：失败后 `_ask` / `st.ask` 全没了，
# 只剩一条会消失的 toast，用户既不知道提交结果，也再找不到待审批项。
# 现在失败必须保留面板与 turn_id，并常驻错误行（可重试），不依赖 toast。


def _script(app, exc=None, ret=None):
    """把 client.answer 换成一次性脚本（仍照常记录提交内容）。"""
    cli = app.client

    def _ans(tid, text):
        cli.answers.append((tid, text))
        if exc is not None:
            raise exc
        return ret

    cli.answer = _ans
    return cli


def _panel_text(app):
    rows, _spans, _idx = PV.ask_panel(app.st, 80)
    return " | ".join(U.plain(r) for r in rows)


def _retry_ok(app):
    cli = app.client
    cli.answer = lambda tid, txt: (cli.answers.append((tid, txt))
                                   or {"ok": True, "answer": txt})


def _failure_case(name, exc=None, ret=None, typed=None):
    a, c, _term = _app()
    _open(a)
    _script(a, exc=exc, ret=ret)
    if typed is None:
        a.handle_key("enter")            # 按钮提交
        sent = "确认执行"
    else:
        a.st.composer, a.st.cur = typed, len(typed)
        a.submit(typed)                  # 自由输入提交
        sent = typed
    check(name + "：面板与 _ask 都保留",
          a.st.ask is not None and a._ask is not None,
          (a.st.ask, a._ask))
    check(name + "：失败原因常驻面板",
          bool((a.st.ask or {}).get("error")), (a.st.ask or {}).get("error"))
    txt = _panel_text(a)
    check(name + "：面板渲染出重试入口",
          ("重试" in txt) or ("retry" in txt.lower()), txt)
    # 模拟那条 8 秒 toast 早已消失，再确认重试入口还在
    a.st.toast, a.st.toast_until = "", 0
    check(name + "：toast 消失后待审批仍在",
          a.st.ask is not None and ("重试" in _panel_text(a)), _panel_text(a))
    _retry_ok(a)
    a.handle_key("enter")
    check(name + "：重试成功提交同一条回答",
          (c.answers[-1][1] if c.answers else None) == sent, c.answers)
    check(name + "：重试成功后状态已清理",
          a.st.ask is None and a._ask is None)
    return a, c


_failure_case("连接失败", exc=ConnectionError("connection refused"))
_failure_case("HTTP 非 2xx", ret={"error": "HTTP 500 internal error"})
_failure_case("超时", exc=TimeoutError("timed out"))
_failure_case("字段缺失(仅 ok)", ret={"ok": True})
_failure_case("字段缺失(空对象)", ret={})
_failure_case("非 dict 响应", ret="<html>500</html>")
_failure_case("自由输入失败可重试", ret={"error": "HTTP 502"}, typed="自定义补充")

# 后半段交给服务端：后端未连接也要保留状态
app6, client6, _t6 = _app()
_open(app6)
app6.client = None
app6.handle_key("enter")
check("后端未连接：待审批保留", app6.st.ask is not None and app6._ask is not None)
check("后端未连接：错误行常驻", "重试" in _panel_text(app6), _panel_text(app6))
app6.client = client6
app6.handle_key("enter")
check("后端恢复后可直接重试",
      app6.st.ask is None and (client6.answers[-1][1] == "确认执行"),
      client6.answers)

# 按钮选中项在失败后不能丢：失败前选第 2 项，重试仍提交第 2 项
app7, client7, _t7 = _app()
_open(app7)
app7.st.ask["sel"] = 1
_script(app7, ret={"error": "HTTP 500"})
app7.handle_key("enter")
check("失败后选中项保留", (app7.st.ask or {}).get("sel") == 1, app7.st.ask)
check("按钮失败不把标签灌进输入框", app7.st.composer == "", repr(app7.st.composer))
_retry_ok(app7)
app7.handle_key("enter")
check("重试提交的仍是第 2 项",
      (client7.answers[-1][1] if client7.answers else None) == "取消",
      client7.answers)

# 自由输入失败后：输入框还原本次回答；重试成功后清掉它并还原原草稿
app8, client8, _t8 = _app()
app8.st.composer = DRAFT
_open(app8)
_script(app8, ret={"error": "HTTP 500"})
app8.st.composer = "本次回答"
app8.submit("本次回答")
check("失败后输入框还原本次回答", app8.st.composer == "本次回答",
      repr(app8.st.composer))
_retry_ok(app8)
app8.handle_key("enter")
check("重试成功后清掉重试内容并还原原草稿", app8.st.composer == DRAFT,
      repr(app8.st.composer))

# 新增文案必须走 i18n：英文界面下失败提示为英文
_old_lang = I.current()
I.set_language("en", persist=False)
try:
    app9, client9, _t9 = _app()
    _open(app9)
    _script(app9, ret={"error": "HTTP 500"})
    app9.handle_key("enter")
    _en = _panel_text(app9)
    check("英文界面失败提示已本地化",
          "Pending request kept" in _en and "Enter to retry" in _en, _en)
    check("英文界面待审批仍保留", app9.st.ask is not None)
finally:
    I.set_language(_old_lang, persist=False)


print()
if FAILS:
    print("失败 %d 项：" % len(FAILS))
    for f in FAILS:
        print("  - " + f)
    sys.exit(1)
print("ask 面板草稿隔离回归全部通过")
