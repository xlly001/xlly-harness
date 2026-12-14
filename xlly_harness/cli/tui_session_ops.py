# -*- coding: utf-8 -*-
"""TUI 会话操作簇：压缩、导出、重命名/复制、撤回/重做、历史重载、/init。

[2026-10-27 · 0.44.2 第二十四刀] 从 `cli/tui_loop.py` 整段迁出，行为逐字不变：
  `_open_confirm_compact` / `_export_markdown` / `_do_compact` / `_rename_start` /
  `_fork_start` / `_do_fork` / `_open_confirm_undo` / `_do_undo` / `_do_redo` /
  `_reload_history` / `_init_agents_md`。

这一簇是「对当前会话本身做动作」：压缩旧区段、导出 Markdown、改名、复制成新
会话、撤回/重做（可连带回滚最近一轮文件快照）、撤完从后端重载历史、以及在
当前目录生成 `AGENTS.md`（`/init`）。它们不参与按键路由、不渲染，只经
`self.client` 调 `/v1` 封装并把结果转成 `_notice` / 对话框。

依赖说明：顶层只需 `os`（导出路径、AGENTS.md 路径）与 `time`（文件名时间戳、
消息时间）。`..agent.turn_snapshot` 仍在 `_do_undo` 方法体内延迟导入（仅回滚
文件时才需要，避免平时拉起快照模块）。
"""
from __future__ import annotations

import os
import time


class SessionOpsMixin:
    """压缩/导出/改名/复制/撤回/重做/重载历史/初始化 AGENTS.md。"""

    def _open_confirm_compact(self):
        items = [
            {"label": "压缩（调用模型摘要，可能花少量 token）", "note": "Enter",
             "_compact": True},
            {"label": "取消", "note": "Esc", "_compact": False},
        ]
        self.st.dialog = {"kind": "confirm_compact", "title": "压缩上下文",
                          "items": items, "all": list(items), "sel": 0,
                          "filter": "",
                          "hint": "把旧区段摘要成要点；最近一条用户消息之后保留"}
        self.dirty = True

    def _export_markdown(self):
        """把当前对话导出成 Markdown（放 <cwd>/exports/，返回路径）。"""
        st = self.st
        if not st.msgs:
            self._notice("还没有对话可导出")
            return
        try:
            base = os.path.join(st.cwd or ".", "exports")
            os.makedirs(base, exist_ok=True)
            safe = "".join(c if (c.isalnum() or c in "-_.")
                           else "_" for c in str(st.session or "session"))[:40]
            path = os.path.join(base, "xlly-%s-%s.md"
                                % (safe, time.strftime("%Y%m%d-%H%M%S")))
            out = ["# XLLY 会话导出", "",
                   "- 会话：%s" % (st.session or "?"),
                   "- 工作目录：%s" % (st.cwd or "?"),
                   "- 模型：%s" % (st.model or "?"),
                   "- 版本：%s" % (st.version or "?"),
                   "- 导出时间：%s" % time.strftime("%Y-%m-%d %H:%M:%S"), ""]
            for m in st.msgs:
                _t = float(getattr(m, "ts", 0) or 0)
                ts = (time.strftime("%H:%M:%S", time.localtime(_t))
                      if _t else "")
                if m.kind == "user":
                    out += ["## 用户%s" % ((" · " + ts) if ts else ""), "",
                            str(m.text or ""), ""]
                elif m.kind == "assistant":
                    out += ["## 助手%s" % ((" · " + ts) if ts else ""), "",
                            str(m.text or ""), ""]
                elif m.kind == "thinking":
                    out += ["> 思考%s" % ((" · " + ts) if ts else ""), "",
                            str(m.text or ""), ""]
                elif m.kind == "tool":
                    # [2026-11-08 修] data_table 的 preview 是「已渲染表格 N 行 × M 列」
                    # 占位串；导出里再贴一遍等于把表格丢了。这里用同一套 normalize
                    # 画成 Markdown 表格（拿不到就照旧贴 preview，不静默吞内容）。
                    _md = ""
                    try:
                        if str(getattr(m, "name", "") or "") == "data_table":
                            from .tui_toolcard import table_markdown
                            _md = table_markdown(m)
                    except Exception:                        # noqa: BLE001
                        _md = ""
                    out += ["### 工具 `%s` %s" % (
                        m.name or "?", "✓" if m.ok else "✗"), ""]
                    if _md:
                        out += [_md, ""]
                    else:
                        out += ["```", str(m.preview or ""), "```", ""]
                elif m.kind in ("notice", "warn", "error"):
                    out += ["> [%s] %s" % (m.kind, str(m.text or "")), ""]
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write("\n".join(out))
            self._notice("已导出 Markdown：%s" % path)
            items = [
                {"label": "打开文件", "note": path, "_open_path": path},
                {"label": "复制路径", "note": "", "_copy_path": path},
                {"label": "关闭", "note": "", "_close": True},
            ]
            self.st.dialog = {"kind": "export", "title": "导出完成",
                              "items": items, "all": list(items), "sel": 0,
                              "filter": "", "hint": "Enter 执行 · Esc 关闭"}
            self.dirty = True
        except Exception as e:                               # noqa: BLE001
            self._notice("导出失败：%s" % e)

    def _do_compact(self):
        if self.client is None:
            self._notice("后端未连接，压缩不了")
            return
        self._notice("正在压缩会话…（会调用模型做摘要）")
        try:
            # [2026-11-08 task-7] 显式点名本界面正在看的会话：服务端 compact 路由
            # 按 payload.session 取历史，缺省落全局 current（多客户端共用后端会压别人）。
            _sess = self.st.session or None
            if hasattr(self.client, "compact_session"):
                r = self.client.compact_session(session=_sess)
            else:
                r = self.client.compact_session(session=_sess)
            if isinstance(r, dict) and r.get("error"):
                raise RuntimeError(str(r.get("error")))
            if isinstance(r, dict) and r.get("ok"):
                self._notice("压缩完成：%s 条 → %s 条"
                             % (r.get("before", "?"), r.get("after", "?")))
                self.refresh_status()
            else:
                why = (r or {}).get("reason") if isinstance(r, dict) else ""
                self._notice("未压缩：%s" % (why or "没有可压缩的旧区段"))
        except Exception as e:                               # noqa: BLE001
            self._notice("压缩失败：%s" % e)
        self.dirty = True

    def _rename_start(self, name):
        if not name:
            return
        self.st.dialog = None
        self._rename_old = name
        self._rename_input = True
        self._notice("输入会话新名字后按 Enter（Esc 取消）：%s" % name)
        self.dirty = True

    def _fork_start(self, src):
        if not src:
            return
        self.st.dialog = None
        self._fork_old = str(src)
        self._fork_input = True
        self._notice("输入新会话名后按 Enter（Esc 取消）：从 %s 复制" % src)
        self.dirty = True

    def _do_fork(self, new):
        src = self._fork_old
        self._fork_old = None
        self._fork_input = False
        new = str(new or "").strip()
        if not src or not new or new == src:
            self._open_sessions()
            return
        try:
            if self.client is None:
                raise RuntimeError("后端未连接")
            if hasattr(self.client, "fork_session"):
                r = self.client.fork_session(src, new)
            else:
                r = self.client.fork_session(src, new)
            if isinstance(r, dict) and r.get("error"):
                raise RuntimeError(str(r.get("error")))
            self._notice("已复制会话：%s → %s" % (src, new))
        except Exception as e:                               # noqa: BLE001
            self._notice("复制会话失败：%s" % e)
        self._open_sessions()

    def _open_confirm_undo(self):
        items = [
            {"label": "撤回（只撤对话，不回滚文件）", "note": "Enter",
             "_undo": True, "_files": False},
            {"label": "撤回并回滚最近一轮文件", "note": "用每轮快照",
             "_undo": True, "_files": True},
            {"label": "取消", "note": "Esc", "_undo": False},
        ]
        self.st.dialog = {"kind": "confirm_undo", "title": "撤回上一条消息",
                          "items": items, "all": list(items), "sel": 0,
                          "filter": "",
                          "hint": "撤回最近一条用户消息及其后的回复；可选同时回滚文件"}
        self.dirty = True

    def _do_undo(self, files=False):
        if self.client is None:
            self._notice("后端未连接，撤不了")
            return
        snap = None
        if files:
            try:
                from ..agent import turn_snapshot as _TS
                snap = _TS.last_snapshot()
            except Exception as e:                           # noqa: BLE001
                self._notice("读取文件快照失败：%s" % e)
                return
            if not snap:
                self._notice("没有可回滚的文件快照（本轮可能没改文件）")
                return
        try:
            # [2026-11-08 task-7] 撤回/重做同样点名会话（服务端按 payload.session 落盘，
            # 缺省落全局 current；不点名会撤到别人正在看的会话上）。
            _sess = self.st.session or None
            if hasattr(self.client, "undo_session"):
                r = self.client.undo_session(session=_sess)
            else:
                r = self.client.undo_session(session=_sess)
            if isinstance(r, dict) and r.get("error"):
                raise RuntimeError(str(r.get("error")))
            if isinstance(r, dict) and r.get("ok"):
                self._reload_history()
                # [2026-11-08 C-04 修] files=True 时下面紧接着就回滚文件，
                # 不能再硬写「文件未回滚」（自相矛盾，用户会以为没回滚）。
                self._notice("已撤回 %s 条消息（只撤对话%s）"
                             % (r.get("removed", "?"),
                                "" if snap else "，文件未回滚"))
                if snap:
                    try:
                        from ..agent import turn_snapshot as _TS
                        fr = _TS.restore_turn(snap.get("turn") or "",
                                              dry_run=False)
                        self._notice("文件回滚：恢复 %s 个，删除 %s 个%s"
                                     % (fr.get("restored", 0),
                                        fr.get("deleted", 0),
                                        (" · 错误 %d" % len(fr["errors"]))
                                        if fr.get("errors") else ""))
                    except Exception as fe:                  # noqa: BLE001
                        self._notice("文件回滚失败：%s" % fe)
            else:
                self._notice("未撤回：%s"
                             % ((r or {}).get("reason") if isinstance(r, dict)
                                else "没有可撤回的内容"))
        except Exception as e:                               # noqa: BLE001
            self._notice("撤回失败：%s" % e)
        self.dirty = True

    def _do_redo(self):
        if self.client is None:
            self._notice("后端未连接，重做不了")
            return
        try:
            # [2026-11-08 task-7] 同撤回：重做也要点名会话（redo 尾巴按会话落盘）。
            _sess = self.st.session or None
            if hasattr(self.client, "redo_session"):
                r = self.client.redo_session(session=_sess)
            else:
                r = self.client.redo_session(session=_sess)
            if isinstance(r, dict) and r.get("error"):
                raise RuntimeError(str(r.get("error")))
            if isinstance(r, dict) and r.get("ok"):
                self._reload_history()
                self._notice("已重做 %s 条消息（只恢复对话）"
                             % r.get("restored", "?"))
            else:
                self._notice("未重做：%s"
                             % ((r or {}).get("reason") if isinstance(r, dict)
                                else "没有可重做的内容"))
        except Exception as e:                               # noqa: BLE001
            self._notice("重做失败：%s" % e)
        self.dirty = True

    def _reload_history(self, hist=None):
        """从后端重新拉当前会话历史（undo/redo 后刷新界面）。

        [2026-10-22] 支持传入已拉好的 history：目标运行中每轮都要刷新一次，
        上层已经拿到清单时再拉一遍 `/v1/history` 纯属浪费（也拖慢轮询）。
        """
        if self.client is None:
            return
        if hist is None:
            try:
                # [P2-15] 显式带本界面正在看的会话名：不带名会落到服务端
                # 全局 current，多客户端共用后端时会把别人的会话历史拉进来。
                hist = self.client.history(self.st.session)
            except Exception:                                # noqa: BLE001
                return
        self.st.msgs = []
        self.st._line_cache.clear()
        self.st.view_top = 0
        self.st.follow = True
        self._load_history(hist)

    def _init_agents_md(self):
        """在当前工作目录生成 AGENTS.md（opencode /init 的等价物）。"""
        path = os.path.join(self.st.cwd or ".", "AGENTS.md")
        if os.path.exists(path):
            self._notice("AGENTS.md 已存在：%s" % path)
            return
        body = (
            "# AGENTS.md\n\n"
            "本文件给 AI agent 的项目规则（与 opencode /init 兼容）。\n\n"
            "## 项目目标\n- \n\n"
            "## 常用命令\n```sh\n# 测试\n# 构建\n# 运行\n```\n\n"
            "## 目录结构\n- \n\n"
            "## 约定\n- 改代码先读上下文；不确定就说不确定。\n"
            "- 输出完整；不要省略工具结果。\n")
        try:
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(body)
            self._notice("已生成 AGENTS.md：%s" % path)
        except Exception as e:                               # noqa: BLE001
            self._notice("生成 AGENTS.md 失败：%s" % e)

    # ── 会话切换（[2026-10-31] 从 tui_loop 迁入：会话操作归本 Mixin）──
    def _clear_turn_runtime(self):
        """切会话时清掉「这一回合还在进行」的全部运行态。

        [2026-11-07 会话隔离] 只清 `msgs` 和 ctx 计数是不够的：`running` /
        `turn_id` 还留着，用户在 B 会话发消息时 `_start_turn` 会命中
        `if running: steer(turn_id)` 分支，把新消息插进 A 的旧回合里。
        把这些状态清零之后，那条分支自然走不到 —— 不必改 `tui_loop.py`。
        """
        self.running = False
        self.turn_id = ""
        self._interrupted = False
        self._interrupt_requested = False
        self._turn_reasoning = None
        self._turn_asst = None
        # [2026-11-07 · 第二步] 收尾许可不再是计数：终局 `end` / 线程 `_done`
        # 都按「这次发起的序号 + turn_id」证明归属（见 tui_events._ev_final）。
        # 切换会话时把序号推进一格：在途 worker 的 `_done` 序号对不上，
        # 自然被丢弃，不需要再预留「欠几条」的配额。
        self._turn_seq = int(getattr(self, "_turn_seq", 0) or 0) + 1
        self._turn_closed = set()
        self._turn_owner = {}
        st = self.st
        for _k, _v in (("streaming", False), ("stream_t0", 0.0),
                       ("turn_phase", ""), ("phase", ""),
                       ("tool_t0", 0.0), ("tool_name", ""),
                       ("step", 0), ("first_event_ts", 0.0),
                       ("last_event_ts", 0.0),
                       ("turn_content_chars", 0),
                       ("turn_reasoning_chars", 0),
                       ("turn_tokens", 0.0), ("turn_tokens_buf", [])):
            try:
                setattr(st, _k, _v)
            except Exception:                            # noqa: BLE001
                pass
        try:
            # 旧会话的提问/权限确认随会话一起作废，否则答了会发到旧回合；
            # 排队中的提问也一起丢（advance=False），不跨会话接续（P2-02/P2-08）。
            self._clear_ask(advance=False)
        except TypeError:                                # 兼容旧签名（测试桩）
            self._clear_ask()
        except Exception:                                # noqa: BLE001
            pass
        # [P2-08] 排队消息属于旧会话的回合：留着会在切换后被 `_drain_pending`
        # 投进新会话。这里一并清掉（`/new` 也走本方法）。
        try:
            self.pending = []
            self.st.queued = 0
        except Exception:                                # noqa: BLE001
            pass

    def _retire_old_turn(self, name):
        """登记「旧会话回合已作废」，让迟到事件能被识别并丢弃。

        返回是否确实有一个回合被切走（用于测试与提示）。
        - 递增会话代次：旧流事件带的是旧代次，`apply_event` 直接丢弃；
        - 记住旧 turn_id，`_stream_turn` 启动时据此把自己的事件标成
          「不属于当前会话」。
        """
        was_running = bool(getattr(self, "running", False))
        old_tid = str(getattr(self, "turn_id", "") or "")
        self._sess_epoch = int(getattr(self, "_sess_epoch", 0) or 0) + 1
        self._session_target = str(name or "")
        if not was_running:
            return False
        if old_tid:
            self._stale_turns = set(getattr(self, "_stale_turns", None) or ())
            self._stale_turns.add(old_tid)
        return True

    def _switch_session(self, name):
        """切会话并回放历史（对话框/`/resume N`/`/switch name` 共用）。"""
        name = str(name or "").strip()
        if not name or self.client is None:
            self._notice("后端未连接，切不了会话")
            return False
        try:
            self.client.switch_session(name)
            # [2026-11-07 会话隔离] 先作废旧回合（登记代次/迟到事件），再清运行态：
            # 顺序反了的话，`_retire_old_turn` 就读不到旧 turn_id 了。
            self._retire_old_turn(name)
            self._clear_turn_runtime()
            self.st.msgs = []
            # [2026-10-31 用户「上下文是一个会话内的计算」] 切会话后旧会话的
            # 上下文占用必须立刻作废：否则 footer 进度条会带着上一个会话的
            # 数字，直到下一轮 5 秒轮询才纠正。清零后马上按新会话重拉一次。
            for _k in ("ctx_chars", "ctx_ratio", "ctx_budget",
                       "ctx_system", "ctx_tools", "ctx_window",
                       "ctx_hist_user", "ctx_hist_assistant",
                       "ctx_hist_tool", "ctx_hist_reasoning"):
                try:
                    setattr(self.st, _k, 0.0 if _k == "ctx_ratio" else 0)
                except Exception:                            # noqa: BLE001
                    pass
            try:
                self.refresh_status()
            except Exception:                                # noqa: BLE001
                pass
            # 服务端已切换成功；会话名以请求的名字为准（refresh_status 里
            # 用的是服务端快照，慢一拍的后面再纠正）。
            self.st.session = name
            self._notice("已切换到会话 %s" % name)
            self._reload_history()
            return True
        except Exception as e:                               # noqa: BLE001
            self._notice("切换失败：%s" % e)
            return False

    def _switch_session_arg(self, arg):
        """`/resume 2` / `/resume name` / `/switch name`：按序号或名字切换。"""
        from . import run_cmd
        arg = str(arg or "").strip()
        if not arg:
            self._open_sessions()
            return
        if not arg.isdigit():
            self._switch_session(arg)
            return
        try:
            snap, _why = run_cmd._sessions_snapshot(self.client)
        except Exception as e:                               # noqa: BLE001
            self._notice("读取会话失败：%s" % e)
            return
        rows = list((snap or {}).get("items") or [])
        rows.sort(key=lambda it: (0 if it.get("name") == (snap or {}).get("current")
                                  else 1,
                                  -float(it.get("updated") or 0)))
        n = int(arg)
        if n < 1 or n > len(rows):
            self._notice("没有第 %d 个会话（共 %d 个）" % (n, len(rows)))
            return
        self._switch_session(rows[n - 1].get("name"))
