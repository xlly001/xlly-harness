# -*- coding: utf-8 -*-
"""TUI 复制簇：统一剪贴板入口、复制最后一条/指定消息、全文查看、消息菜单。

[2026-10-27 · 0.44.2 第二十五刀] 从 `cli/tui_loop.py` 整段迁出：
  `_copy_text` / `_copy_last` / `_open_copy_message` / `_copy_message_at` /
  `_open_text_view` / `_open_message_menu`。

这一簇是「把文本送进剪贴板」与「挑一条消息复制」的所有入口：
  · `_copy_text` —— 统一入口：优先 TerminalServices 的 clipboard，失败回退到
    `services/clipboard.write_clipboard`；返回是否成功（调用方据此提示）。
  · `_copy_last` / `_copy_message_at` —— 复制最后一条 / 第 N 条（`/copy N`）。
  · `_open_copy_message` —— 弹列表挑一条（支持筛选）。
  · `_open_text_view` —— 全文查看（复用 output 视图，Enter 复制全文）。
  · `_open_message_menu` —— 点消息：复制全文 / 编辑重发。

[2026-10-27 修·无限递归] 迁出时发现 `_copy_text` 的原实现里写了
`return bool(self._copy_text(str(text)))` —— 在自身内部调用自身，必然递归到
RecursionError 再被 `except Exception` 吞成 False（等于**永远复制失败**）。
按该分支的原始意图改回模块级 `write_clipboard(str(text))`（`tui_loop` 早期
就是导入它调用的，拆分时被误改）。这是本刀唯一的行为修正。

依赖说明：顶层 `V`（`_wrap_plain`）与 `write_clipboard`（终端剪贴板兜底）。
"""
from __future__ import annotations

from . import tui_app as V
from .tui.terminal.services.clipboard import write_clipboard, write_clipboard_ex
from .tui_i18n import t
from .tui_msgview import copy_body


class CopyMixin:
    """剪贴板入口、复制最后一条/指定消息、全文查看、消息操作菜单。"""

    def _copy_text_ex(self, text):
        """统一剪贴板入口，返回 ``"ok"`` / ``"sent"`` / ``"failed"``。

        [2026-11-08 ③] 三态是必须的：OSC 52 兜底只能把序列发给终端，
        **无法回读确认**。把它折叠成 True 就会弹出「已复制」而剪贴板是空的
        ——比失败更坏。调用方据此选择文案（见 `_copy_toast`）。
        """
        try:
            if self.services is not None and self.services.clipboard is not None:
                cl = self.services.clipboard
                fn = getattr(cl, "copy_ex", None)
                if fn is not None:
                    status = str(fn(str(text)) or "failed")
                    return status if status in ("ok", "sent") else "failed"
                return "ok" if bool(cl.copy(str(text))) else "failed"
        except Exception:                                    # noqa: BLE001
            pass
        try:
            return str(write_clipboard_ex(str(text)) or "failed")
        except Exception:                                    # noqa: BLE001
            return "failed"

    def _copy_text(self, text):
        """统一剪贴板入口（布尔版）：只有**已回读确认**才算成功。"""
        return self._copy_text_ex(text) == "ok"

    def _copy_toast(self, status, ok_text, fail_text, sent_text=None):
        """按三态给出如实提示：``sent`` 永远不许说成「已复制」。"""
        if status == "ok":
            self._toast(ok_text)
        elif status == "sent":
            self._toast(sent_text or t("msg.copy_unverified"))
        else:
            self._toast(fail_text)

    def _copy_last(self):
        """复制最后一条助手消息（没有则复制最后一条非工具消息）。"""
        st = self.st
        target = ""
        for m in reversed(st.msgs):
            if m.kind in ("assistant",) and str(m.text or "").strip():
                target = str(m.text)
                break
            if m.kind in ("user", "notice", "shell") and not target:
                target = str(m.text)
        if not target:
            self._toast("没有可复制的消息")
            return
        status = self._copy_text_ex(target)
        self._copy_toast(
            status,
            "已复制最后一条消息（%d 字 / %d 行）"
            % (len(target), target.count("\n") + 1),
            "剪贴板不可用，复制失败")
        self.dirty = True

    def _copy_body_of(self, m):
        """复制某条消息的**纯正文**（消息右下角胶囊按钮走这里）。

        [2026-11-07 用户反馈「你给我的我怎么复制啊，前面还有不是命令的
        东西」] 拖选复制拿的是渲染行，会把 `▌` 竖轨、`12:34 ` 时间戳、
        `$ ` 提示符、代码块行号一起带进去。胶囊按钮不经过渲染行，
        直接取消息原文，并按类型剥掉历史遗留的行首装饰。
        """
        text = copy_body(m)
        if not str(text or "").strip():
            self._toast(t("msg.copy_empty"))
            self.dirty = True
            return False
        status = self._copy_text_ex(text)
        self._copy_toast(
            status,
            t("msg.copied", chars=len(text), lines=text.count("\n") + 1),
            t("msg.copy_failed"))
        self.dirty = True
        return status == "ok"

    def _open_copy_message(self):
        """复制指定消息：列出本会话所有有内容的消息，挑一条复制全文。

        对标 opencode 的 messages_copy / opencode-copy-message 插件：不再只复制
        最后一条，而是弹个列表挑任意一条（支持输入筛选），Enter 即复制全文。
        """
        st = self.st
        role = {"user": "你", "assistant": "助手", "thinking": "思考",
                "tool": "工具", "notice": "提示", "warn": "警告",
                "error": "错误", "shell": "shell"}
        items = []
        for i, m in enumerate(st.msgs or []):
            txt = str(getattr(m, "text", "") or getattr(m, "preview", "")
                      or "").strip()
            if not txt:
                continue
            one = " ".join(txt.split())[:42]
            items.append({
                "label": "#%d %s：%s" % (i, role.get(m.kind, m.kind), one),
                "note": "%d 字" % len(txt),
                "_copy": txt,
                "_role": m.kind,
            })
        if not items:
            self._toast("没有可复制的消息")
            self.dirty = True
            return
        self.st.dialog = {
            "kind": "copy_message", "title": "复制消息（挑一条）",
            "items": list(items), "all": list(items),
            "sel": len(items) - 1, "filter": "",
            "hint": "↑↓ 选 · 输入筛选 · Enter 复制并关闭 · Esc 取消",
        }
        self.dirty = True

    def _copy_message_at(self, idx):
        """按序号复制某条消息（/copy N 用）；idx 从 1 开始。"""
        st = self.st
        msgs = [m for m in (st.msgs or [])
                if str(getattr(m, "text", "") or getattr(m, "preview", "")
                       or "").strip()]
        if not msgs:
            self._toast("没有可复制的消息")
            self.dirty = True
            return
        n = int(idx) if str(idx).isdigit() else 0
        if n < 1 or n > len(msgs):
            self._toast("没有第 %d 条消息（共 %d 条）" % (n, len(msgs)))
            self.dirty = True
            return
        target = str(getattr(msgs[n - 1], "text", "")
                     or getattr(msgs[n - 1], "preview", ""))
        status = self._copy_text_ex(target)
        self._copy_toast(
            status,
            "已复制第 %d 条消息（%d 字 / %d 行）"
            % (n, len(target), target.count("\n") + 1),
            "剪贴板不可用，复制失败")
        self.dirty = True

    def _open_text_view(self, title, text, copy_label="复制全文",
                        copy_note=None):
        """全文查看对话框（复用 output 视图）：滚动查看，Enter 复制全文。"""
        try:
            cols, _rows = self._size()
        except Exception:                                # noqa: BLE001
            cols = 100
        text = str(text or "").rstrip("\n")
        if not text:
            return
        bw = min(max(44, 28), max(30, cols - 6))
        body_w = max(20, bw - 6)
        if copy_note is None:
            copy_note = "%d 字" % len(text)
        items = [{"label": copy_label, "note": copy_note,
                  "_copy_all": text}]
        for ln in text.split("\n"):
            for sub in V._wrap_plain(ln, body_w):
                items.append({"label": sub, "note": ""})
        self.st.dialog = {"kind": "output",
                          "title": title,
                          "items": items, "all": list(items), "sel": 0,
                          "filter": "",
                          "hint": "↑↓/PgUp/PgDn 滚动 · Enter 复制全文 · Esc 关闭"}
        self.dirty = True

    def _open_message_menu(self, m):
        """点消息：复制全文 / 编辑重发。

        [2026-10-21 用户反馈「无法复制多行消息」] 之前这里只剩「编辑并重发」，
        复制被收窄成只能长按拖选（多行消息很难拖准）。现在恢复「复制全文」，
        长按拖选仍可只复制选中的一段文字。
        """
        text = str(getattr(m, "text", "") or "")
        nlines = text.count("\n") + 1
        items = [
            {"label": "复制全文", "note": "%d 行 · %d 字" % (nlines, len(text)),
             "_act": "copy"},
            {"label": "编辑并重发", "note": "放回输入框", "_act": "edit"},
            {"label": "取消", "note": "Esc", "_act": "cancel"},
        ]
        self.st.dialog = {"kind": "message", "title": "消息操作",
                          "items": items, "all": list(items), "sel": 0,
                          "filter": "", "_text": text,
                          "hint": t("msg.copy.hint") + " · "
                                  + t("msg.menu.hint")}
        self.dirty = True

    def _edit_message_text(self, text):
        """「编辑并重发」的唯一动作实现（审计 A-09）。

        鼠标消息菜单的「编辑并重发」与键盘 leader E 都调这里：一处改状态、
        一处写文案，避免两条路径各写一套（行为漂移的常见来源）。
        """
        text = str(text or "")
        # [P2-12] 提问面板占着时 Enter 优先被 ask 分支接管：编辑重发后按回车，
        # 正文会被当成「对提问的回答」提交，等于把用户消息喂给了另一个问题。
        # 「编辑并重发」是明确离开提问面板的动作：先按空回答（跳过）结掉它，
        # 关掉面板后 Enter 才会正常走提交正文。
        if (getattr(self, "_ask", None) is not None
                or getattr(self.st, "ask", None) is not None):
            try:
                self._answer_ask("")
            except Exception:                     # noqa: BLE001
                pass
            if (getattr(self, "_ask", None) is not None
                    or getattr(self.st, "ask", None) is not None):
                # 提交失败也不能让面板继续截获 Enter：本地关掉，
                # 服务端那条提问会随回合结束作废。
                try:
                    self._clear_ask()
                except Exception:                 # noqa: BLE001
                    pass
        # [P2-11] 覆盖输入框前记一步撤销：正在写的草稿不能被「编辑并重发」吃掉。
        before = (self.st.composer, self.st.cur)
        if before[0] != text:
            self._composer_undo.append(before)
            if len(self._composer_undo) > 100:
                self._composer_undo = self._composer_undo[-100:]
            self._composer_redo = []
        self.st.composer = text
        self.st.cur = len(text)
        self._notice(t("msg.edit_ready"))
        self.dirty = True
        return True

    def _edit_last_user(self):
        """leader E：把上一条用户消息放回输入框（键盘版「点消息 → 编辑重发」）。"""
        for m in reversed(self.st.msgs or []):
            if (getattr(m, "kind", "") == "user"
                    and str(getattr(m, "text", "") or "").strip()):
                return self._edit_message_text(m.text)
        self._toast(t("msg.edit_empty"))
        self.dirty = True
        return False
