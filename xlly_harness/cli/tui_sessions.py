# -*- coding: utf-8 -*-
"""会话列表对话框的快捷键与操作（新建 / 重命名 / 删除 / 分叉）。

[2026-10-22 用户反馈「会话菜单页面缺少新建会话功能，删除、重命名等等」]
实测结论：删除、重命名、分叉其实早就做了，只是：
  · 会话对话框里**没有新建入口**，用户必须退出去敲 /new；
  · 提示行没把 Ctrl+F 分叉写出来，功能等于藏起来了。
这里把会话相关的热键集中成一处，顺手给 tui_loop 腾出行数
（那个文件卡在 5421 行棘轮上限，加不动了）。
"""


class SessionMixin:
    """会话对话框的热键处理。方法跑在 tui_loop.App 上。"""

    def _session_item_name(self, items, dlg):
        """当前选中项对应的会话名。"""
        it = items[int(dlg.get("sel") or 0) % len(items)]
        return str(it.get("_name") or it.get("label") or "")

    def _run_session_chip(self, act):
        """会话对话框标题行 chip 的点击处理（2026-10-22 新增）。

        用户反馈「会话界面不能按钮管理」——之前只有 Ctrl+N/R/F、Del 这些热键，
        界面上一个可点的东西都没有。这里把点击转成与热键**同一套**动作，
        不另写一份逻辑，避免两种入口行为分叉。
        """
        dlg = self.st.dialog or {}
        items = list(dlg.get("items") or [])
        if act == "sess_new":
            self.st.dialog = None
            self._new_session()
            return
        # 其余三个都要「当前选中的会话」
        if not items:
            self._notice("没有可操作的会话")
            return
        try:
            name = self._session_item_name(items, dlg)
        except Exception:                                # noqa: BLE001
            name = ""
        if not name:
            self._notice("没选中会话")
            return
        if act == "sess_rename":
            self._rename_start(name)
        elif act == "sess_fork":
            self._fork_start(name)
        elif act == "sess_del":
            if name == str(self.st.session or ""):
                self._notice("不能删除当前会话，先切到别的会话")
                return
            ci = [{"label": "删除 %s" % name, "note": "不可恢复", "_del": name},
                  {"label": "取消", "note": "Esc", "_del": ""}]
            self.st.dialog = {"kind": "confirm_delete", "title": "删除会话",
                              "items": ci, "all": list(ci), "sel": 0,
                              "filter": "",
                              "hint": "↑↓ 选择 · Enter 确认 · Esc 取消"}
            self.dirty = True
        else:
            self._notice("未识别的操作：%s" % act)

    def _sessions_hotkey(self, k, items, dlg):
        """处理会话列表快捷键；返回 True 表示这次按键已被消费。"""
        # 新建：不要求列表非空（空列表时更应该能新建）
        if k == "ctrl+n":
            self.st.dialog = None
            self._new_session()
            return True
        if not items:
            return False
        if k == "ctrl+f":
            self._fork_start(self._session_item_name(items, dlg))
            return True
        if k == "ctrl+r":
            self._rename_start(self._session_item_name(items, dlg))
            return True
        if k != "del":
            return False
        name = self._session_item_name(items, dlg)
        if not name:
            return True
        if name == str(self.st.session or ""):
            self._notice("不能删除当前会话，先切到别的会话")
            return True
        ci = [{"label": "删除 %s" % name, "note": "不可恢复", "_del": name},
              {"label": "取消", "note": "Esc", "_del": ""}]
        self.st.dialog = {"kind": "confirm_delete", "title": "删除会话",
                          "items": ci, "all": list(ci), "sel": 0,
                          "filter": "",
                          "hint": "↑↓ 选择 · Enter 确认 · Esc 取消"}
        self.dirty = True
        return True
