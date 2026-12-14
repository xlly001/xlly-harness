# -*- coding: utf-8 -*-
"""TUI 回退/回滚时间线（G3：统一 checkpoint/rewind）。

[2026-10-27 补齐 P0] 原来 `/rewind` 只能回退对话、`/undo` 只能回滚**最近一轮**
文件，两者不在同一个界面里。本模块把「历史用户消息 + 该轮文件快照」合成一个
时间线：

  · 每条用户消息旁标注该轮是否有文件快照、可回滚几个文件；
  · 选中后三选一：只回退对话 / 只回滚文件 / 两者都做；
  · 回滚前用 `restore_turn(dry_run=True)` 预览「将恢复 N / 删除 M」。

不新增后端编排：对话回退走既有 `client.rewind_session()`，文件回滚走既有
`agent.turn_snapshot.restore_turn()`。

依赖约定：方法跑在 `tui_loop.App` 上（`st / client / _reload_history /
_notice / dirty`）。
"""
from __future__ import annotations

import time

from . import tui_app as V


def _snap_epoch(snap):
    """快照轮次的时间戳（秒）。tui_loop 生成的 turn 形如 `<session>-<epoch>`。"""
    try:
        return float(str(snap.get("turn") or "").rsplit("-", 1)[-1])
    except (TypeError, ValueError):
        pass
    try:
        return time.mktime(time.strptime(str(snap.get("time") or ""),
                                         "%Y-%m-%d %H:%M:%S"))
    except (TypeError, ValueError, OverflowError):
        return 0.0


def _restore_text(fr):
    """把 restore_turn 的结果压成一行可读文案（失败也如实列出）。"""
    fr = fr or {}
    bits = "恢复 %s 个，删除 %s 个" % (fr.get("restored", 0),
                                      fr.get("deleted", 0))
    if fr.get("missing"):
        bits += " · 缺备份 %d" % len(fr["missing"])
    if fr.get("errors"):
        bits += " · 错误 %d" % len(fr["errors"])
    return bits


class RewindMixin:
    @staticmethod
    def _snap_by_user(users, snaps):
        """用户消息序号 → 该轮快照。

        快照在工具执行前生成，时间戳一定晚于触发它的用户消息；取「时间 <= 快照」
        的最后一条用户消息作为归属。历史消息没有 ts 时不做猜测（宁可不挂）。
        """
        out = {}
        for s in snaps or []:
            t = _snap_epoch(s)
            if t <= 0:
                continue
            idx = 0
            for i, m in enumerate(users, 1):
                try:
                    ts = float(m.get("ts") or 0)
                except (TypeError, ValueError):
                    ts = 0.0
                if ts and ts <= t:
                    idx = i
            if idx and idx not in out:
                out[idx] = s
        return out

    def _open_rewind(self):
        """回退时间线：历史用户消息 + 该轮文件快照（统一入口）。"""
        if self.client is None:
            self._notice("后端未连接，没法回退")
            return
        try:
            # [2026-11-08 task-7] 会话级调用必须显式带本界面正在看的会话名：
            # 不带名时客户端才去问服务端全局 current，多客户端共用一个后端
            # 时会把别人正在看的会话当成自己的（P2-15 同类）。
            h = self.client.history(self.st.session or None) or {}
        except Exception as e:                               # noqa: BLE001
            self._notice("读取历史失败：%s" % e)
            return
        raw = h.get("messages") if isinstance(h, dict) else []
        users = [m for m in (raw or [])
                 if isinstance(m, dict) and m.get("role") == "user"]
        if not users:
            self._notice("还没有用户消息可回退")
            return
        snaps = []
        try:
            from ..agent import turn_snapshot as _TS
            snaps = _TS.list_snapshots()
        except Exception:                                    # noqa: BLE001
            snaps = []
        # 快照 id 形如 `<session>-<epoch>`：只认当前会话，避免把别的会话的
        # 文件回滚点挂到这条消息上（同一数据根下多会话共用快照目录）。
        _sess = str(getattr(self.st, "session", "") or "")
        if _sess:
            snaps = [s for s in snaps
                     if str(s.get("turn") or "").startswith(_sess + "-")]
        by_user = self._snap_by_user(users, snaps)
        items = []
        for i, m in enumerate(users, 1):
            txt = " ".join(str(m.get("content") or "").split())
            it = {"label": "#%d %s" % (i, V.U.trunc(txt, 52)),
                  "note": "仅对话（无文件快照）", "_nu": i}
            s = by_user.get(i)
            if s:
                it["note"] = "可回滚 %s 个文件 · %s" % (
                    s.get("n") or 0, s.get("time") or "")
                it["_turn"] = str(s.get("turn") or "")
                it["_files"] = int(s.get("n") or 0)
            items.append(it)
        self.st.dialog = {"kind": "rewind", "title": "回退与文件回滚",
                          "items": items, "all": list(items),
                          "sel": len(items) - 1, "filter": "",
                          "hint": "Enter 选择 · 有快照的轮次可同时回滚文件 · Esc 关闭"}
        self.dirty = True

    def _open_rewind_action(self, it):
        """有文件快照的轮次：三选一（对话/文件/两者）。先做一次 dry-run 预览。"""
        turn = str(it.get("_turn") or "")
        n = int(it.get("_nu") or 0)
        prev = {}
        try:
            from ..agent import turn_snapshot as _TS
            prev = _TS.restore_turn(turn, dry_run=True) or {}
        except Exception as e:                               # noqa: BLE001
            prev = {"errors": [str(e)]}
        note = _restore_text(prev)
        items = [
            {"label": "回退对话 + 回滚文件", "note": note, "_rw": "both",
             "_nu": n, "_turn": turn},
            {"label": "只回退对话", "note": "文件保持现状", "_rw": "chat",
             "_nu": n, "_turn": turn},
            {"label": "只回滚文件", "note": note, "_rw": "files",
             "_nu": n, "_turn": turn},
        ]
        self.st.dialog = {"kind": "rewind_action",
                          "title": "回退 #%d" % n if n else "回滚该轮文件",
                          "items": items, "all": list(items), "sel": 0,
                          "filter": "", "hint": "Enter 执行 · Esc 取消",
                          "_nu": n, "_turn": turn}
        self.dirty = True

    def _do_rewind_action(self, act, n=None, turn=None):
        """执行三选一。act: both / chat / files / ""（取消）。

        [2026-10-27 实跑修复] `_dialog_select` 在分发前会把 `st.dialog` 置空，
        这里不能再从 `self.st.dialog` 取 `_nu/_turn`；改由调用方从条目携带，
        缺省才回退读对话框（保持兼容）。
        """
        dlg = self.st.dialog if isinstance(self.st.dialog, dict) else {}
        if n is None:
            n = int(dlg.get("_nu") or 0)
        if turn is None:
            turn = str(dlg.get("_turn") or "")
        n = int(n or 0)
        turn = str(turn or "")
        self.st.dialog = None
        self.dirty = True
        if not act:
            return
        if act in ("files", "both"):
            try:
                from ..agent import turn_snapshot as _TS
                fr = _TS.restore_turn(turn, dry_run=False) or {}
                self._notice("文件回滚：%s" % _restore_text(fr))
            except Exception as e:                           # noqa: BLE001
                self._notice("文件回滚失败：%s" % e)
        if act in ("chat", "both") and n:
            self._do_rewind(n)

    def _do_rewind(self, n):
        """只回退对话到第 n 条用户消息之前（文件不动）。"""
        try:
            n = int(n)
            if self.client is None:
                raise RuntimeError("后端未连接")
            # [2026-11-08 task-7] 回退也必须点名会话：服务端 rewind 路由按
            # payload.session 取历史（缺省落全局 current），传空则回退别人的会话。
            r = self.client.rewind_session(n, session=(self.st.session or None))
            if isinstance(r, dict) and r.get("error"):
                raise RuntimeError(str(r.get("error")))
            if isinstance(r, dict) and r.get("ok"):
                self._reload_history()
                self._notice("已回退到第 %d 条用户消息之前（撤掉 %s 条；文件未回滚）"
                             % (n, r.get("removed", "?")))
            else:
                self._notice("回退失败：%s" % (r,))
        except Exception as e:                               # noqa: BLE001
            self._notice("回退失败：%s" % e)
        self.dirty = True
