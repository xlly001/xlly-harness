# -*- coding: utf-8 -*-
"""TUI 改动审查（G1）：`/diff` 列出改动、逐文件看 diff、逐文件拒绝。

[2026-10-27 补齐 P0] 之前 TUI 只能从工具卡上看到「某一次写工具」的逐行 diff，
没有「这轮一共改了哪些文件」的汇总，也没有「这个文件我不要」的入口。

本模块只做三件事：

  · `/diff` 列出 `git status` 的改动（路径 / 状态 / +N -M）；
  · 选中文件看 unified diff（超长先截断，可展开）；
  · `r` 拒绝 = **二次确认**后从该文件的最近一轮快照恢复；
    `a` 接受 = 保留当前工作区（纯提示，不做任何写操作）。

边界（与 Spec AC1.3/1.6 对齐）：

  · 服务端只有**只读** `/v1/git/diff`，这里绝不发 commit/checkout 请求；
  · 没有快照就**明确拒绝**恢复，不退化成 `git checkout -- <file>`；
  · 恢复失败如实列出原因，不谎报成功。

依赖约定：方法跑在 `tui_loop.App` 上（`st / client / _notice / _toast /
_copy_text / _size / dirty`）。
"""
from __future__ import annotations

import os

from . import tui_app as V
from .tui_rewind import _restore_text

#: 单文件 diff 第一次显示的行数；超出给「展开全部」一行。
MAX_SHOW_LINES = 400


def _diff_note(f):
    """一行摘要：`+3 -1` / 二进制 / 新文件 / 改名来源。"""
    if f.get("binary"):
        bits = "二进制"
    else:
        bits = "+%s -%s" % (f.get("adds") or 0, f.get("dels") or 0)
    if f.get("untracked"):
        bits += " · 新文件"
    orig = str(f.get("orig") or "")
    if orig:
        bits += " · 由 %s 改名" % V.U.trunc(orig, 40)
    return bits


class DiffMixin:
    # ── 文件清单 ──────────────────────────────────────────────
    def _open_diff(self):
        """`/diff`：改动文件清单（只读）。"""
        # 打开/刷新都以一次干净的结果为准：失败时也给提示，不把旧面板留在屏幕上
        self.st.dialog = None
        if self.client is None:
            self._notice("后端未连接，看不了改动")
            return
        try:
            r = self.client.git_diff() or {}
        except Exception as e:                               # noqa: BLE001
            self._notice("读取改动失败：%s" % e)
            return
        if isinstance(r, dict) and r.get("error"):
            self._notice("读取改动失败：%s" % r.get("error"))
            return
        if not r.get("git"):
            self._notice(str(r.get("note") or "当前目录不是 git 仓库，没有 diff 可看"))
            return
        files = [f for f in (r.get("files") or []) if isinstance(f, dict)]
        if not files:
            self._notice(str(r.get("note") or "工作区没有未提交改动"))
            return
        repo = str(r.get("repo") or "")
        items = []
        for f in files:
            path = str(f.get("path") or "")
            if not path:
                continue
            items.append({
                "label": "%s %s" % (str(f.get("status") or "?"),
                                    V.U.trunc(path, 70)),
                "note": _diff_note(f), "_diff": path, "_status": str(f.get("status") or ""),
                "_abs": (os.path.abspath(os.path.join(repo, path))
                         if repo else ""),
            })
        items.append({"label": "刷新", "note": "重新读取 git 状态",
                      "_refresh": "diff"})
        self.st.dialog = {"kind": "diff", "title": "改动（只读 git 状态）",
                          "items": items, "all": list(items), "sel": 0,
                          "filter": "", "_repo": repo,
                          "hint": "Enter 看 diff · a 接受（保留）· r 拒绝并恢复 · Esc 关闭"}
        self.dirty = True

    # ── 单文件 diff ───────────────────────────────────────────
    def _open_diff_file(self, path):
        """查看单个文件的 unified diff（失败/无改动都如实提示）。"""
        rel = str(path or "").strip()
        if not rel:
            self._notice("用法：/diff <仓库内相对路径>")
            return
        if self.client is None:
            self._notice("后端未连接，看不了改动")
            return
        try:
            r = self.client.git_diff(rel) or {}
        except Exception as e:                               # noqa: BLE001
            self._notice("读取 %s 的 diff 失败：%s" % (rel, e))
            return
        if isinstance(r, dict) and r.get("error"):
            self._notice("读取 %s 的 diff 失败：%s" % (rel, r.get("error")))
            return
        if not r.get("git"):
            self._notice(str(r.get("note") or "当前目录不是 git 仓库"))
            return
        text = str(r.get("diff") or "")
        note = str(r.get("note") or "")
        if not text.strip():
            self._notice(note or "该文件没有可显示的 diff")
            return
        repo = str(r.get("repo") or "")
        abs_path = os.path.abspath(os.path.join(repo, rel)) if repo else ""
        self._diff_view(rel, text, note, full=False, abs_path=abs_path)

    def _diff_view(self, path, text, note="", full=False, abs_path=""):
        """把 diff 文本铺进对话框；超长先显示前 N 行 + 「展开全部」。"""
        try:
            cols, _rows = self._size()
        except Exception:                                    # noqa: BLE001
            cols = 100
        text = str(text or "").rstrip("\n")
        lines = text.split("\n") if text else []
        shown = lines if full else lines[:MAX_SHOW_LINES]
        # [2026-10-29 用户「所有输出块都要利用空间」] 原来这里 min(140, cols-8)：
        # 260 列的窗口里 diff 只折到 140 列，右边 45% 是空的。对话框自身宽度
        # 已由 dialog_panel_width 收过一次，这里不该再压一道固定上限。
        body_w = max(24, cols - 8)
        items = [{"label": "复制全部 diff",
                  "note": "%d 行 · %d 字" % (len(lines), len(text)),
                  "_copy_all": text}]
        if note:
            items.append({"label": "注意：%s" % note, "note": "", "_info": True})
        if len(lines) > len(shown):
            items.append({"label": "展开全部（共 %d 行）" % len(lines),
                          "note": "剩余 %d 行" % (len(lines) - len(shown)),
                          "_expand": True})
        for ln in shown:
            for sub in V._wrap_plain(ln, body_w):
                items.append({"label": sub, "note": ""})
        self.st.dialog = {
            "kind": "diff_file", "title": "diff · %s" % V.U.trunc(path, 60),
            "items": items, "all": list(items), "sel": 0, "filter": "",
            "_path": path, "_text": text, "_note": note,
            "_full": bool(full), "_abs": abs_path,
            "hint": "↑↓ 滚动 · e 展开 · r 拒绝并恢复 · Enter 复制全文 · Esc 关闭",
        }
        self.dirty = True

    # ── 拒绝（恢复单文件）────────────────────────────────────
    def _open_diff_reject(self, path, abs_path=""):
        """拒绝前先确认。没有该文件的快照就**明确拒绝**（不做 git checkout）。"""
        rel = str(path or "").strip()
        if not rel:
            return
        abs_path = str(abs_path or "")
        turn = ""
        note = "没有该文件的轮次快照：不会做任何修改（本功能不执行 git checkout）"
        try:
            from ..agent import turn_snapshot as _TS
            if not abs_path:
                # 从清单直接拒绝时带着 abs；直接从 /diff <file> 进来时按仓根补算
                dlg = self.st.dialog if isinstance(self.st.dialog, dict) else {}
                repo = str(dlg.get("_repo") or "")
                if repo:
                    abs_path = os.path.abspath(os.path.join(repo, rel))
            if abs_path:
                turn = _TS.latest_with_file(abs_path)
            if turn:
                prev = _TS.restore_file(turn, abs_path, dry_run=True) or {}
                if prev.get("errors"):
                    note = "快照不可用：%s（不会做任何修改）" % prev["errors"][0]
                    turn = ""
                else:
                    note = "将从快照 %s 恢复：%s" % (turn, _restore_text(prev))
        except Exception as e:                               # noqa: BLE001
            note = "快照检查失败：%s（不会做任何修改）" % e
            turn = ""
        if not turn:
            self._notice("%s：%s" % (rel, note))
            return
        items = [{"label": "恢复 %s" % V.U.trunc(rel, 60), "note": note,
                  "_reject_yes": rel, "_abs": abs_path, "_turn": turn},
                 {"label": "取消", "note": "Esc", "_reject_yes": ""}]
        self.st.dialog = {"kind": "confirm_diff_reject",
                          "title": "拒绝改动并恢复文件",
                          "items": items, "all": list(items), "sel": 0,
                          "filter": "", "hint": "Enter 确认 · Esc 取消"}
        self.dirty = True

    def _do_diff_reject(self, path, abs_path="", turn=""):
        """执行单文件恢复：成功/失败都按 `restore_file` 的真实返回说。"""
        self.st.dialog = None
        self.dirty = True
        if not turn:
            self._notice("没有快照可恢复：%s（未做任何修改）" % path)
            return
        try:
            from ..agent import turn_snapshot as _TS
            fr = _TS.restore_file(turn, abs_path or path) or {}
        except Exception as e:                               # noqa: BLE001
            self._notice("恢复失败：%s" % e)
            self._open_diff()
            return
        bad = list(fr.get("errors") or [])
        if fr.get("missing"):
            bad.append("缺备份：%s" % "；".join(str(x) for x in fr["missing"][:3]))
        if bad and not (fr.get("restored") or fr.get("deleted")):
            self._notice("恢复失败：%s（%s）"
                         % ("；".join(str(x) for x in bad[:3]), path))
        elif bad:
            self._notice("部分恢复 %s：%s"
                         % (path, "；".join(str(x) for x in bad[:3])))
        else:
            self._notice("已从快照 %s 恢复 %s：%s"
                         % (turn, path, _restore_text(fr)))
        self._open_diff()

    # ── 面板分发 ─────────────────────────────────────────────
    def _diff_select(self, it):
        """Enter / 鼠标点击：清单 / diff 页 / 确认框三处分发。返回 True=已处理。"""
        dlg = self.st.dialog if isinstance(self.st.dialog, dict) else {}
        kind = dlg.get("kind")
        it = it if isinstance(it, dict) else {}
        if kind == "diff":
            if it.get("_refresh"):
                self._open_diff()
                return True
            path = str(it.get("_diff") or "")
            if path:
                self._open_diff_file(path)
            return True
        if kind == "diff_file":
            txt = it.get("_copy_all")
            if txt is not None:
                if self._copy_text(str(txt)):
                    self._toast("已复制 diff（%d 字）" % len(str(txt)))
                else:
                    self._toast("复制失败：系统剪贴板不可用")
                # 复制后保留视图，方便继续滚动
                self.st.dialog = dlg
                self.dirty = True
                return True
            if it.get("_expand"):
                self._diff_view(dlg.get("_path"), dlg.get("_text"),
                                dlg.get("_note"), full=True,
                                abs_path=str(dlg.get("_abs") or ""))
                return True
            return True
        if kind == "confirm_diff_reject":
            yes = str(it.get("_reject_yes") or "")
            if yes:
                self._do_diff_reject(yes, str(it.get("_abs") or ""),
                                     str(it.get("_turn") or ""))
            else:
                self.st.dialog = None
                self.dirty = True
            return True
        return True

    def _diff_hotkey(self, k, items, dlg):
        """清单 diff 页的 a/r/e/Del。返回 True=已消费（其余键交回通用逻辑）。"""
        kind = dlg.get("kind")
        it = {}
        if items:
            it = items[int(dlg.get("sel") or 0) % len(items)] or {}
        if not isinstance(it, dict):
            it = {}
        ch = k[1] if isinstance(k, tuple) and k and k[0] == "char" else k
        if ch in ("a", "A") and kind == "diff":
            if it.get("_diff"):
                self._notice("已保留 %s 的改动（接受不改工作区）"
                             % it.get("_diff"))
            return True
        if ch in ("r", "R", "del") and kind in ("diff", "diff_file"):
            path = (it.get("_diff") if kind == "diff"
                    else dlg.get("_path"))
            if path:
                abs_path = (it.get("_abs") if kind == "diff"
                            else dlg.get("_abs"))
                self._open_diff_reject(str(path), str(abs_path or ""))
            return True
        if ch in ("e", "E") and kind == "diff_file" and not dlg.get("_full"):
            self._diff_view(dlg.get("_path"), dlg.get("_text"),
                            dlg.get("_note"), full=True,
                            abs_path=str(dlg.get("_abs") or ""))
            return True
        return False

    def _diff_command(self, text):
        """消费 `/diff` 与 `/diff <相对路径>`；返回 True = 已处理。"""
        t = str(text or "").strip()
        if t == "/diff":
            self._open_diff()
            return True
        if t.startswith("/diff "):
            arg = t[len("/diff"):].strip()
            if arg and not arg.startswith("-"):
                self._open_diff_file(arg)
            else:
                self._notice("用法：/diff ｜ /diff <仓库内相对路径>")
            return True
        return False
