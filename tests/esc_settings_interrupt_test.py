"""Bug A 回归：设置页（slash dialog）按 Esc 不得穿透到对话中断。

复现路径：handle_key("esc") -> _close_top_modal -> _dialog_key("esc")。
旧代码 _dialog_key 在关闭 slash/ask/confirm_delete 弹层时直接 `return`
（返回 None），_close_top_modal 用 bool(...) 判为「未消费」，于是 esc
落到 handle_key 末段全局逻辑 `if self.running: self.interrupt()`，
正在跑的对话被误中断。

修复后 _dialog_key 关闭弹层必须 return True（已消费）。本测试验证：
  1) 设置页打开 + 对话 running 时按 Esc：弹层关闭、interrupt 不被调用；
  2) 无弹层 + 对话 running 时按 Esc：interrupt 仍照常触发（行为保留）。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from tui_app_test import _app  # noqa: E402


def check(name, cond, extra=""):
    if cond:
        print("  [ok] " + name)
    else:
        print("  [!!] " + name + ((" -> " + str(extra)) if extra else ""))
        check.fails += 1


check.fails = 0


def t_esc_in_settings_no_interrupt():
    print("\n[BugA] 设置页按 Esc 不误中断对话")
    app, _client, _term = _app()
    # 模拟 / 菜单（设置页）已打开：一个 slash dialog 弹层
    app.st.dialog = {"kind": "slash", "items": [], "sel": 0}
    app.running = True
    calls = []
    orig = app.interrupt
    app.interrupt = (lambda: calls.append(1))  # 间谍：记录是否被调用
    try:
        app.handle_key("esc")
    finally:
        app.interrupt = orig
    check("设置弹层被关闭", app.st.dialog is None, app.st.dialog)
    check("interrupt 未被调用", calls == [], calls)
    check("running 保持 True（未被 interrupt 清掉）", app.running is True)


def t_esc_no_dialog_still_interrupts():
    print("\n[BugA-regress] 无弹层时 Esc 仍触发中断（行为保留）")
    app, _client, _term = _app()
    app.running = True
    calls = []
    orig = app.interrupt
    app.interrupt = (lambda: calls.append(1))
    try:
        app.handle_key("esc")
    finally:
        app.interrupt = orig
    check("无弹层时 interrupt 被调用（对话仍可手动中断）", calls == [1], calls)


def t_dialog_key_tristate():
    """`_dialog_key` 三态：消费 / 未消费 / 异常，None 与 False 都=未消费。"""
    print("\n[三态] 对话框不再静默吞键")
    from xlly_harness.cli import tui_focus as F

    def fresh(**extra):
        app, _client, _term = _app()
        dlg = {"kind": "slash", "items": [], "sel": 0, "filter": ""}
        dlg.update(extra)
        app.st.dialog = dlg
        return app

    app = fresh()
    check("Esc 显式消费", app._dialog_key("esc") is F.KEY_CONSUMED)
    check("Esc 仍然关闭面板", app.st.dialog is None, app.st.dialog)

    app = fresh()
    check("非编辑态 ctrl+v 明确不消费", app._dialog_key("ctrl+v") is F.KEY_UNCONSUMED)
    check("覆盖层对 ctrl+v 放行（不再 return True）",
          app._key_overlays("ctrl+v") is False)

    app = fresh(_editing=True)
    check("编辑态 ctrl+v 被面板消费",
          app._dialog_key("ctrl+v") is F.KEY_CONSUMED)

    app = fresh()
    check("Ctrl+C 明确不消费（可退出）",
          app._dialog_key("ctrl+c") is F.KEY_UNCONSUMED)
    check("F2 明确不消费", app._dialog_key("f2") is F.KEY_UNCONSUMED)
    check("Tab 属模态捕获（有意消费）", app._dialog_key("tab") is F.KEY_CONSUMED)
    check("字符输入进筛选（有意消费）",
          app._dialog_key(("char", "a")) is F.KEY_CONSUMED)

    def _boom(_k):
        raise RuntimeError("kaboom")

    state, err = F.invoke_key(_boom, "x")
    check("处理器异常归 KEY_ERROR 而非已消费",
          state is F.KEY_ERROR and "kaboom" in err, (state, err))


if __name__ == "__main__":
    t_esc_in_settings_no_interrupt()
    t_esc_no_dialog_still_interrupts()
    t_dialog_key_tristate()
    print()
    if check.fails:
        print("失败 %d 项" % check.fails)
        sys.exit(1)
    print("Esc/设置页 中断回归测试全部通过")
