# -*- coding: utf-8 -*-
"""TUI 输入框簇：粘贴、行编辑、撤销/重做、输入历史、Shell 模式。

[2026-10-27 · 0.44.2 第二十三刀] 从 `cli/tui_loop.py` 整段迁出，行为逐字不变：
  · 粘贴：`_paste` / `_insert_paste` / `_expand_pastes`
  · 行编辑：`_edit` / `_composer_undo_step` / `_composer_redo_step` /
    `_composer_at_last_line`
  · 历史：`_hist_move` / `_save_history` / `_load_persistent_history` /
    `_open_histsearch`
  · Shell 模式：`_shell_hist_move` / `_run_shell` / `_shell_worker` /
    `_drain_pending`
  · 小提示：`_hint` / `_toast` / `_stamp_meta`

这一簇的共性是「输入框本身」：文本怎么进来（粘贴折叠/展开）、怎么改
（`lineedit` 纯函数 + 撤销栈）、怎么翻阅历史、`!` 进入 shell 后怎么跑命令。
它不处理按键路由（那在 `tui_keys`），也不碰对话渲染。

依赖说明（为什么这些能放顶层）：
  · `time` / `threading` / `subprocess` —— 历史时间戳、shell 后台线程、子进程；
  · `re` —— `_expand_pastes` 按序号认粘贴占位符（[2026-11-12] 起不再只靠整串
    `replace`：用户改一个字就会把占位符字面量当正文发出去）；
  · `V` —— `V.U.plain` / `V.clean_text` / `V.Msg` / `V.body_cols` /
    `V.composer_layout` / `V.mode_label`；
  · `LE`（`cli/lineedit.py`）—— 纯函数行编辑，无反向依赖；
  · `_clean_typed`（输入卫生）、`_decode_console`（子进程字节解码）。
  后两者与 `LE` 都是叶子，`_decode_console` 已下沉到 `tui_common`，
  因此本模块**不 import `tui_loop`**，不会造出 import 环。
"""
from __future__ import annotations

import re
import subprocess
import threading
import time

from . import lineedit as LE
from . import tui_app as V
from . import tui_composer_multiline as ML
from .tui.terminal.sanitize import clean_text as _clean_typed
from .tui_common import (
    _decode_console, answer_submit, restore_draft, stash_draft,
)


#: [2026-11-12] 粘贴占位符的身份 = 会话内唯一序号（`[粘贴 #3 · 2 行 · 1500 字符]`）。
#: 发送时不再拿整串去 `replace`：用户改一个字就匹配不上，字面量会被当正文发出去。
_PASTE_SEQ_RE = re.compile(r"#\s*(\d+)")


def _paste_seq_of(key):
    """从占位符取序号；取不到返回 None（此时只按精确串处理）。"""
    m = _PASTE_SEQ_RE.search(str(key or ""))
    return int(m.group(1)) if m else None


def _paste_key_re(no):
    """按序号认占位符，容忍常见误编辑但仍要求是这条占位符的骨架。

    容忍：`]` 被删、行数/字符数被改、`粘贴` 与 `#` 之间多打 1~6 个字。
    不容忍：序号本身被改（会串到别的占位符）—— 交给上层拦下。
    """
    return re.compile(
        r"\[\s*粘贴[^\]\n]{0,6}#\s*%d\s*·\s*\d+\s*行\s*·\s*\d+\s*字符\s*\]?"
        % int(no))


#: 认不出序号的占位符残段（如用户把「粘贴」改错）。命中即拦下，绝不发送。
_PASTE_RESIDUE_RE = re.compile(
    r"粘贴[^\]\n]{0,6}#|#\s*\d+\s*·|\d+\s*行\s*·\s*\d+\s*字符")

#: 正文里「看起来就是占位符」的签名（`[粘贴 #9 · …]`）。**不带 store 也查**：
#: 手打/从别处粘来的假占位符没有对应序号，原样发出去就是一段假文本。
#: 这里刻意只认 `粘贴 … #N`，不吃 `12 行 · 30 字符` 这类裸尾巴，
#: 否则用户正常讨论「共 12 行 · 30 字符」会被误拦。
_PASTE_LOOKS_RE = re.compile(r"粘贴[^\]\n]{0,6}#\s*\d+")


class ComposerMixin:
    """粘贴、行编辑、撤销/重做、输入历史、shell 模式与瞬态提示。"""

    def _paste(self):
        try:
            text = str(self.clipboard_provider() or "")
        except Exception:                                    # noqa: BLE001
            text = ""
        if not text:
            self._notice("剪贴板是空的（或读不到）")
            return
        self._insert_paste(text)

    def _insert_paste(self, text):
        """把任意来源的粘贴文本插入输入框（剪贴板 / bracketed paste 共用）。

        [2026-11-09 R136.81] 净化收敛到 `ML.sanitize_paste`：换行保留，
        ESC / `\\r` / `Ctrl+C` 等控制字节一律丢弃。粘贴的字节只能是文本，
        不允许在下游被当成按键（取消/提交/中断）。
        """
        text = ML.sanitize_paste(text)
        if not text:
            return
        # [2026-10-25 用户反馈「多行粘贴被识别成多个粘贴、变成插话」]
        # 根因：一次粘贴可能被终端拆成多个 paste 事件（分块投递），而大段粘贴
        # 会折叠成占位符——于是出现 [粘贴 #1][粘贴 #2][粘贴 #3]，内容被拆散，
        # 发送时展开顺序错乱，观感就是"粘贴变成插话"。
        # 修法：只要上一段的占位符还没发出去（仍在输入框里），就继续并入同一个，
        # 不按时间窗口判断——长粘贴被拆成多块时，块与块的间隔可能很长。
        now = time.time()
        self._last_paste_at = now
        prev_key = getattr(self, "_last_paste_key", None)
        if prev_key and prev_key in str(self.st.composer or ""):
            old_full = self._paste_store.pop(prev_key, "")
            merged = old_full + text
            self._paste_seq += 1
            new_key = "[粘贴 #%d · %d 行 · %d 字符]" % (
                self._paste_seq, merged.count("\n") + 1, len(merged))
            self._paste_store[new_key] = merged
            self.st.composer = str(self.st.composer or "").replace(prev_key, new_key)
            self.st.cur = min(len(str(self.st.composer or "")),
                              int(self.st.cur or 0) + (len(new_key) - len(prev_key)))
            self._last_paste_key = new_key
            self.dirty = True
            return
        # 大段粘贴折叠成占位符（opencode paste summary），发送时自动展开
        if len(text) > 1200:
            self._paste_seq += 1
            key = "[粘贴 #%d · %d 行 · %d 字符]" % (
                self._paste_seq, text.count("\n") + 1, len(text))
            self._paste_store[key] = text
            self._last_paste_key = key
            self._edit("char", key)
            self._notice("大段粘贴已折叠成占位符，发送时自动展开")
        else:
            self._last_paste_key = None
            self._edit("char", text)
        self.dirty = True

    def _expand_pastes(self, text):
        """把粘贴占位符换回全文（发送前调用；用完即清）。

        [2026-11-12 修·折叠占位符被编辑后把字面量当正文发出去]
        旧实现只有 `out.replace(key, full)`：占位符被用户改动一个字符
        （粘贴后顺手按一下退格删掉末尾 `]` 就是最常见的路径），替换落空，
        而 `_paste_store` 照旧 `clear()` —— 于是**占位符字面量原样进了对话**，
        上千字正文丢失且无从恢复。用户以为改的是内容，实际发出去的是
        「…已折叠…」假文本。

        修法：占位符的身份改用**会话内唯一序号 `#N`**，精确串只作快路径：
          1. 原样存在 → 直接替换；
          2. 被改过 → 按 `#N` 找回同一个占位符（容忍 `]` 被删、行数/字符数
             被改、`粘贴` 与 `#` 之间多打几个字），换回**原文**；
          3. 改到序号都认不出，但正文里还留着占位符残段 → **不发送**：
             返回空串让 `submit` 走既有的「空输入」提前返回，输入框与
             `_paste_store` 都不动，并复用既有提示「已取消」
             （与 `tui_keys.py` 的 Esc 取消同一句，不新增文案）。
          4. 残段也没了（用户把占位符整段删掉）→ 只丢这条记录，照常发送
             剩余文字 —— 此时发送的确实都是用户能看见的正文。
          5. 正文里有「像占位符」的签名但 store 里没有这个序号（手打、从别处
             粘来的 `[粘贴 #9 · 12 行 · 30 字符]`）→ 同样拦下：它没有原文可
             还原，原样发出去就是一段假文本。**store 为空与非空都要查**：
             非空时只查「已定位 span 之外的正文」，不会误伤真占位符。

        TODO（文案）：兜底用的是既有「已取消」，语义偏含糊（用户改了一下占位符
        却看到「已取消」）。项目里目前没有「展开失败 / 占位符已失效」的既有
        字符串，按"不许新增文案"的约束先复用；补文案时替换这两处即可。
        """
        out = str(text or "")
        if not self._paste_store:
            if _PASTE_LOOKS_RE.search(out):
                self._notice("已取消")
                return ""
            return text
        spans = []                       # (start, end, 全文)：先定位，后一次拼接
        unresolved = []
        for key, full in list(self._paste_store.items()):
            i = out.find(key) if key else -1
            if i >= 0:
                spans.append((i, i + len(key), full))
                continue
            no = _paste_seq_of(key)
            hit = _paste_key_re(no).search(out) if no is not None else None
            if hit:
                spans.append((hit.start(), hit.end(), full))
                continue
            unresolved.append(key)
        # 残段判定只看「没被认领的正文」：已定位的占位符已经从 rest 里挖掉，
        # 避免两个占位符并存时拿另一个的骨架误判。
        rest = out
        for start, end, _full in sorted(spans, reverse=True):
            rest = rest[:start] + rest[end:]
        # 两种拦下条件：
        #   · 有认不出的真记录、且 rest 里还留着它的残段（用户改坏了骨架）；
        #   · rest 里有「像占位符」的签名但 store 里没有这个序号（手打/别处粘来的
        #     假占位符，或本条记录已被删、序号却还留在正文里）。
        # 第二条必须 always-on：store 非空时同样可能混进一个 `[粘贴 #9 …]`，
        # 它没有原文可还原，原样发出去就是假文本。
        if _PASTE_LOOKS_RE.search(rest) or (
                unresolved and _PASTE_RESIDUE_RE.search(rest)):
            # 宁可拦下，也不把字面量当正文发出去。
            # 输入框与 `_paste_store` 都不动，用户改回/删掉残段后可重发。
            self._notice("已取消")
            return ""
        for key in unresolved:
            self._paste_store.pop(key, None)
        for start, end, full in sorted(spans, reverse=True):
            out = out[:start] + full + out[end:]
        self._paste_store.clear()
        return out

    def _stamp_meta(self):
        """回合结束时给最后一条助手消息盖元信息：■ 模式 · 模型 · 时长。"""
        st = self.st
        for m in reversed(st.msgs):
            if m.kind != "assistant":
                continue
            if getattr(m, "meta", ""):
                return
            el = 0.0
            if st.stream_t0:
                el = max(0.0, time.time() - st.stream_t0)
            # 以回合结束时界面上的模式为准：用户中途切到 Chat 后，footer
            # 已是 Chat，消息元信息不能再显示开回合时的 Build。
            mode = str(st.agent_mode or getattr(self, "_turn_mode", "")
                       or "build")
            label = V.mode_label(mode)
            m.mode = label
            m.meta = "%s · %s" % (label, st.model or "-")
            if el >= 0.1:
                m.meta += " · %.1fs" % el
            return

    def _hint(self, text, secs=2.5):
        """瞬态提示：显示在 footer，几秒后自动消失，不占对话。"""
        self.st.hint = str(text)
        self.st.hint_until = time.time() + secs
        self.dirty = True

    def _composer_at_last_line(self):
        """光标是否已经在输入框最后一行（下面没有可上下移动的文本）。"""
        try:
            _cols, _rows = self._size()
            bc = V.body_cols(self.st, _cols)
            comp = V.composer_layout(self.st, bc)
            lines = comp["lines"] or [""]
            return int(comp["line"]) >= len(lines) - 1
        except Exception:                                    # noqa: BLE001
            return True

    def _hist_move(self, direction):
        """CLI 同款输入历史：↑↓ 翻阅已提交输入，草稿在回到末尾时恢复。

        [2026-11-09 R136.81] 导航前先做一次去重 + 上限归一（保留最近一次，
        上限见 ``ML.HISTORY_CAP``）。归一是幂等的，只有首次导航会改变列表
        长度；此时把 ``hist_pos`` 回到末尾，避免旧下标错位。
        """
        hist = ML.normalize_history(self.history)
        if len(hist) != len(self.history):
            self.history = hist
            self.hist_pos = len(hist)
        if not hist:
            return False
        n = len(hist)
        if direction < 0:
            if self.hist_pos <= 0:
                return True
            if self.hist_pos >= n:
                self._hist_draft = self.st.composer
            self.hist_pos -= 1
            self.st.composer = hist[self.hist_pos]
        else:
            if self.hist_pos >= n:
                return True
            self.hist_pos += 1
            self.st.composer = (self._hist_draft
                                if self.hist_pos >= n
                                else hist[self.hist_pos])
        self.st.cur = len(self.st.composer)
        self.dirty = True
        return True

    def _save_history(self):
        """把输入历史写回 cli_history.txt（仅真实运行；测试默认不落盘）。"""
        if not getattr(self, "_persist_history", False):
            return
        try:
            from . import history as _H
            _H.append(list(reversed(ML.normalize_history(self.history))))
        except Exception:                                    # noqa: BLE001
            pass

    def _load_persistent_history(self):
        """启动时读跨会话输入历史（与 CLI 共用 cli_history.txt）。"""
        try:
            from . import history as _H
            self.history = list(reversed(_H.load()))
            self.hist_pos = len(self.history)
            self._persist_history = True
        except Exception:                                    # noqa: BLE001
            self._persist_history = False

    def _open_histsearch(self):
        """Ctrl+R：反向搜索输入历史（CLI 同款），Enter 填入输入框。

        [2026-11-09 R136.81] **前缀检索**：打开时输入框里已有的文本作为前缀
        种子（例如输入 ``/bu`` 再按 Ctrl+R），候选集只保留以它开头的条目，
        顺序仍是「从新到旧」。没有前缀命中时回落到全量，避免打开一个空面板。
        """
        hist = ML.normalize_history(self.history)
        if len(hist) != len(self.history):
            self.history = hist
            self.hist_pos = len(hist)
        seed = str(getattr(self.st, "composer", "") or "")
        cands = ML.prefix_search(hist, seed) if seed else list(reversed(hist))
        if not cands:
            cands = list(reversed(hist))
        items = []
        for text in cands:
            label = " ".join(str(text).split())
            if not label:
                continue
            items.append({"label": label, "note": "Enter 填入",
                          "_hist": str(text)})
        if not items:
            self._notice("还没有可搜索的输入历史")
            return
        self.st.dialog = {"kind": "histsearch", "title": "历史搜索（Ctrl+R）",
                          "items": items, "all": list(items), "sel": 0,
                          "filter": "",
                          "hint": "Enter 填入输入框 · ↑↓ 选择 · 输入筛选 · Esc 关闭"}
        self.dirty = True

    def _shell_hist_move(self, direction):
        """shell 模式下 ↑/↓ 翻阅已执行命令（opencode composer.shell.up/down）。"""
        hist = self.shell_hist
        if not hist:
            return
        self.shell_pos = max(0, min(len(hist), self.shell_pos + direction))
        self.st.composer = hist[self.shell_pos] if self.shell_pos < len(hist) else ""
        self.st.cur = len(self.st.composer)
        self.dirty = True

    def _run_shell(self, cmd):
        """shell 模式：本地执行命令，结果按 ShellDisplay 追加到对话。

        [2026-10-20 修·界面卡死] 原来在主线程 `subprocess.run(..., timeout=30)`：
        一条会等输入的命令（`more` / 交互式程序 / 卡住的网络命令）能把**整个界面**
        冻住 30 秒——期间按键、Esc、鼠标全部无响应，用户看到的就是"TUI 死了"。
        （随机键测试正是卡在这里：shell 模式下回车即同步执行。）
        现在改成后台线程执行，结果通过事件队列回主线程渲染；执行期间再按回车会提示。
        """
        st = self.st
        if getattr(self, "_shell_running", False):
            self._notice("上一条命令还在执行…（完成后自动显示结果）")
            return
        msg = V.Msg("shell", cmd)
        msg.preview = "执行中…"
        msg.ok = True
        st.msgs.append(msg)
        self.shell_hist.append(cmd)
        self.shell_pos = len(self.shell_hist)
        self._shell_running = True
        self.dirty = True
        threading.Thread(target=self._shell_worker,
                         args=(msg, cmd, st.cwd), daemon=True).start()

    def _shell_worker(self, msg, cmd, cwd):
        """后台执行本地命令。**不要在这里碰 UI 状态**（只回投事件）。"""
        t0 = time.time()
        try:
            # [2026-10-20 修·输出为空] 原来 `text=True` 让 subprocess 按**本进程**
            # 的编码解码管道：中文 Windows 的 cmd.exe 输出是 GBK，一旦碰上非 UTF-8
            # 字节，读线程直接抛 UnicodeDecodeError，`stdout` 变成空串——
            # 命令明明执行了，界面上却什么也没有。现在收字节、按候选编码依次试解。
            # [2026-10-21 用户反馈后续] stdin 必须断开：子进程继承控制台输入
            # 会改掉/抢走 TUI 的输入模式（实测跑完本地 shell 后 Esc、Ctrl+T、
            # 滚轮、点击全失效；交互式命令还会吃掉按键）。给 DEVNULL 后，
            # 命令拿不到键盘（需要交互的命令会立刻 EOF），TUI 输入不受影响。
            p = subprocess.run(cmd, shell=True, stdin=subprocess.DEVNULL,
                               capture_output=True,
                               timeout=30, cwd=cwd or None)
            raw = (p.stdout or b"") + (p.stderr or b"")
            out = _decode_console(raw)
            rc = p.returncode
        except subprocess.TimeoutExpired:
            out, rc = "(命令超时 30s)", 124
        except Exception as e:                            # noqa: BLE001
            out, rc = "执行失败：%s" % e, 1
        self.events.put(("_shell_done", {"msg": msg, "out": out,
                                         "rc": rc, "elapsed": time.time() - t0}))

    def _drain_pending(self):
        """回合结束后把排队消息发出去（一次一条，发出去后 running 再由 worker 置位）。

        [P2-09] 走 `submit` 但带上 `_draining` 标记：`submit` 会跳过
        ask / rename / fork / key / ws / mcp 等输入态截获分支，排队的正文
        不会被当成当前提问的答案或某个输入框的值吞掉。命令解析仍保留
        （排队内容在入队前已经过一遍 `submit`，这里是幂等的）。
        """
        if self.running or not self.pending:
            return
        text = self.pending.pop(0)
        self.st.queued = len(self.pending)
        # [P2-09] 标记来源：`submit` 的输入态截获分支看到 `_draining` 就跳过，
        # 排队的正文不会被当成当前提问的答案或某个输入框的值。
        self._draining = True
        try:
            self.submit(text)
        finally:
            self._draining = False

    def _edit(self, kind, value=""):
        st = self.st
        # [2026-10-25 输入卫生] 文本写入前洗一遍：控制字符/半截转义序列不进正文。
        if isinstance(value, str):
            value = _clean_typed(value)
        before = (st.composer, st.cur)
        # [2026-11-09 R136.81] 多行/字素语义（行首尾、宽字符、零宽序列）由
        # `tui_composer_multiline` 接管；词级键它内部再委托 `lineedit`。
        st.composer, st.cur, _h = ML.edit(st.composer, st.cur, kind, value)
        if st.composer != before[0]:
            self._composer_undo.append(before)
            if len(self._composer_undo) > 100:
                self._composer_undo = self._composer_undo[-100:]
            self._composer_redo = []
        self.dirty = True

    def _composer_undo_step(self):
        if not self._composer_undo:
            self._toast("没有可撤销的输入")
            return
        st = self.st
        self._composer_redo.append((st.composer, st.cur))
        st.composer, st.cur = self._composer_undo.pop()
        st.cur = max(0, min(int(st.cur or 0), len(st.composer)))
        self.dirty = True

    def _composer_redo_step(self):
        if not self._composer_redo:
            self._toast("没有可重做的输入")
            return
        st = self.st
        self._composer_undo.append((st.composer, st.cur))
        st.composer, st.cur = self._composer_redo.pop()
        st.cur = max(0, min(int(st.cur or 0), len(st.composer)))
        self.dirty = True

    def _toast(self, text, seconds=2.2):
        """右上角临时提示（不写进对话，避免复制提示永久占一行）。"""
        self.st.toast = str(text or "")[:80]
        self.st.toast_until = time.time() + float(seconds)
        self.dirty = True

    # ── ask_user / 权限确认（server 端等回答；不答会空等超时）──
    # [P2-02/P2-03 · 行数棘轮] 自 `tui_loop.py` 整段迁入：提问面板贴在底部
    # composer 上方，和输入框是同一块交互面，归 ComposerMixin 更内聚。
    def _open_ask(self, data):
        data = data if isinstance(data, dict) else {}
        # [P2-02] 面板已经占着就排队，不再覆盖：服务端按提问顺序消费 answer，
        # 被覆盖的那条永远答不上；等当前这条答完 `_clear_ask` 自动接上队首。
        if (self._ask is not None
                or getattr(self.st, "ask", None) is not None):
            _q = list(getattr(self, "_ask_queue", None) or [])
            _aid = str(data.get("ask_id") or "")
            _dup = bool(_aid) and (
                _aid == str((self._ask or {}).get("ask_id") or "")
                or any(_aid == str((d or {}).get("ask_id") or "")
                       for d in _q))
            if not _dup:
                _q.append(dict(data))
                self._ask_queue = _q
            self.dirty = True
            return
        q = str(data.get("question") or "需要你回答")
        opts = data.get("options") or []
        labels = []
        for o in opts:
            if isinstance(o, dict):
                label = str(o.get("label") or o.get("value") or "")
                note = str(o.get("desc") or o.get("hint") or "")
            else:
                label, note = str(o), ""
            if label:
                labels.append({"label": label, "note": note})
        # mode_job 的提问没有 chat turn：硬塞 self.turn_id 会被服务端判成
        # 「turn 不匹配（409）」，所以这里必须留空。
        _tid = ("" if data.get("mode_job")
                else str(data.get("turn_id") or self.turn_id or ""))
        _aid = str(data.get("ask_id") or "")
        # [2026-11-07 · P2-15] 提问面板优先：两者都认「空输入框的 Enter」，
        # 路由却把 Enter 判给计划 —— 一次回车就误批准整份计划。先收起计划，
        # 提问结束后 `_poll_plan` 会把它拉回来。
        if getattr(self.st, "plan_pending", None):
            self.st.plan_pending = None
        stash_draft(self)
        self._ask = {"question": q,
                     "turn_id": _tid,
                     "ask_id": _aid,
                     "allow_input": bool(data.get("allow_input", True))}
        # [2026-10-20] 不再弹中央对话框：提问贴在底部 composer 上方，
        # 一排选项按钮 + 输入框（用户反馈）。
        self.st.ask = {"question": q, "options": labels, "sel": 0,
                       "ask_id": _aid,
                       "allow_input": bool(data.get("allow_input", True)),
                       # [2026-11-10 L14 六审] 审批原因必须活到面板：上游
                       # ask_tools → routes_mode 已透传，这里再被白名单丢掉
                       # 就等于白改。缺省空串，与 payload 契约一致。
                       "reason_code": str(data.get("reason_code") or ""),
                       "reason": str(data.get("reason") or ""),
                       # payload 剩下的最后一个字段；一并收进面板，全链路
                       # 键集断言（tests/approval_test.py）才能覆盖全体。
                       # **仅键集契约占位，不表示倒计时已实现**：渲染层
                       # （tui_panelview / tui_hit / tui_frame）没有任何地方读
                       # 这个键，面板上不显示倒计时，别把它当成计时功能。
                       "timeout": int(data.get("timeout") or 0)}
        self.st.dialog = None
        self._ask_input = False
        self.dirty = True

    def _ask_labels(self):
        """提问面板的按钮标签（与渲染共用一套，见 `tui_panelview.ask_labels`）。

        [2026-11-08 R3] 以前这里和 `ask_panel` 各写一份 `append("跳过")`：
        内置按钮叫「跳过」会跟服务端选项撞名（两个同名按钮，一个提交空答案、
        一个提交「跳过」），而且两处一旦改一处就会下标错位。现在只有
        `tui_panelview.ask_labels` 一个来源（内置按钮 = i18n `ask.dismiss`）。
        """
        from .tui_panelview import ask_labels
        return ask_labels(getattr(self.st, "ask", None) or {})

    def _ask_value(self, label):
        """按钮标签 → 要提交的答案（内置「跳过此问」= 空答案，其余原样）。

        [2026-11-08 R3/B-04] 唯一取值口径：`_ask_selected`、`tui_keys` 的
        Enter 路径、`tui_hit.ask_click_hit` 都走它，禁止再写裸「跳过」哨兵。
        """
        from .tui_panelview import ask_value
        return ask_value(getattr(self.st, "ask", None) or {}, label)

    def _ask_selected(self):
        a = getattr(self.st, "ask", None) or {}
        labels = self._ask_labels()
        try:
            sel = int(a.get("sel") or 0)
        except (TypeError, ValueError):
            sel = 0
        label = labels[sel % len(labels)] if labels else ""
        return self._ask_value(label)

    def _clear_ask(self, advance=True):
        """回合结束/出错：清掉等待状态（服务端那边的提问也随回合结束）。

        只由成功提交或回合真正结束时调用；提交失败走 `tui_common._ask_failed`，
        不会到这里，否则待审批项就再也找不回来了（A-03）。

        [P2-02] `advance=True`（默认）时接上排队中的下一条提问；
        会话切换等「整批作废」的场合传 `advance=False`。
        """
        had = (self._ask is not None or self._ask_input
               or getattr(self.st, "ask", None) is not None)
        a = getattr(self.st, "ask", None) or {}
        if a.get("retry_composer"):
            # 输入框里躺着的是上次失败的重试内容，先清掉再还原原草稿
            self.st.composer, self.st.cur = "", 0
        self._ask = None
        self._ask_input = False
        self.st.ask = None
        restore_draft(self)                           # 面板关掉就还原草稿
        if had:
            self.dirty = True
        if not advance:
            self._ask_queue = []
            return
        _q = list(getattr(self, "_ask_queue", None) or [])
        if _q:
            _nxt = _q.pop(0)
            self._ask_queue = _q
            self._open_ask(_nxt)

    def _clear_ask_for(self, turn_id):
        """[P2-03] 只清属于指定回合的待答项。

        无回合身份的终局/错误不再无脑清面板：别的回合（mode_job / 排队项）
        的提问必须留着，否则用户永远答不上，服务端也会空等超时。
        """
        tid = str(turn_id or "")
        _q = list(getattr(self, "_ask_queue", None) or [])
        if tid:
            self._ask_queue = [d for d in _q
                               if str((d or {}).get("turn_id") or "") != tid]
        a = getattr(self, "_ask", None) or {}
        atid = str(a.get("turn_id") or "")
        if a and (not tid or not atid or atid != tid):
            return
        self._clear_ask()

    def _answer_ask(self, text):
        """提交 ask 回答；失败仍保留待审批状态，可原地重试（见 tui_common）。"""
        answer_submit(self, text)
