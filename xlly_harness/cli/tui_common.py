# -*- coding: utf-8 -*-
"""TUI 的零依赖小工具（被 `tui_loop` 与拆出的 mixin 共用）。

[0.44.2 第十二刀] 从 `tui_loop.py` 下沉两个模块级 helper：

  · `_git_branch(cwd)` —— 当前 git 分支（footer 的 `目录:分支`）。
  · `_ago_short(ts)`    —— 会话列表的相对时间（刚刚 / N 分钟前 / …）。

为什么单独成模块：`tui_workspaces` 需要它们，但**不能** import `tui_loop`
（那会让 `tui_loop → tui_workspaces → tui_loop` 成环）。下沉到只依赖标准库的
`tui_common` 后，两边都从这里取，依赖方向保持单向。

[2026-10-27 第十八刀后补] 同理由把 `fuzzy_score` 一并下沉：`tui_dialogs`
的筛选需要它，原先在方法体内 `from .tui_loop import fuzzy_score`，同样会
被 `no_new_cycles_test` 记成环。

[2026-10-27 第二十三刀] 再把 `_decode_console` 下沉：`_shell_worker` 随
「输入框/历史/Shell」簇迁入 `tui_composer`，解码 helper 必须先落到叶子模块，
否则 `tui_composer → tui_loop` 又是一条环边。

注意命名保留前导下划线：它们是内部 helper，不是公开 API。
"""
from __future__ import annotations

import subprocess
import time

from .tui_i18n import t


def fuzzy_score(needle, haystack):
    """轻量 fuzzysort 等价物：子序列匹配 + 连续/词首加分，不中返回 None。

    opencode 的 dialog-select 用 fuzzysort（keys=title/category/searchText，
    命令行面板 threshold=0.7）；这里不引第三方库，按同样语义打分后排序。
    """
    n = str(needle or "").strip().lower()
    h = str(haystack or "").lower()
    if not n:
        return 1
    pos = 0
    score = 0
    streak = 0
    last = -1
    for ch in n:
        i = h.find(ch, pos)
        if i < 0:
            return None
        if i == last + 1:
            streak += 1
            score += 8 + streak * 2
        else:
            streak = 0
            score += 2
        if i == 0 or h[i - 1] in " _-/.:":
            score += 6
        last = i
        pos = i + 1
    return score + max(0, 20 - len(h) // 4)


def _decode_console(raw):
    """把子进程的原始字节解成文本。

    为什么要猜编码：Windows 中文版 cmd.exe 输出 GBK，而 TUI 自己的 stdout 是 UTF-8。
    原来 `subprocess.run(text=True)` 用进程默认编码硬解，碰上一个非 UTF-8 字节
    就让读线程抛 UnicodeDecodeError，`stdout` 直接变空 —— 命令执行了、界面却空白。
    顺序是有讲究的：先 utf-8（Linux/macOS/开了 chcp 65001 的情况），
    再 mbcs（Windows 本地代码页），最后 gbk 兜底；全失败才 replace。
    """
    if isinstance(raw, str):
        return raw
    if not raw:
        return ""
    for enc in ("utf-8", "mbcs", "gbk"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", "replace")


def _git_branch(cwd):
    """当前 git 分支（opencode footer 显示 directory:branch）。探测失败返回空串。"""
    try:
        p = subprocess.run(
            ["git", "-C", cwd, "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True, timeout=2, text=True)
        if p.returncode == 0:
            return (p.stdout or "").strip()
    except Exception:                                    # noqa: BLE001
        pass
    return ""


def _ago_short(ts):
    """相对时间：刚刚 / N 分钟前 / N 小时前 / N 天前（会话列表用）。"""
    try:
        d = max(0.0, time.time() - float(ts or 0))
    except (TypeError, ValueError):
        return ""
    if not ts:
        return ""
    if d < 90:
        return "刚刚"
    if d < 3600:
        return "%d 分钟前" % int(d // 60)
    if d < 86400:
        return "%d 小时前" % int(d // 3600)
    return "%d 天前" % int(d // 86400)


def stash_draft(app):
    """面板弹出时把输入框草稿暂存并清空输入框。

    [2026-10-31 用户实测] 输入框里有字、又有待决按钮时按 Enter，原来会把
    那段字当成「对这道题的文字回答」提交 —— 可它往往是用户提问前就在打的
    草稿。暂存后输入框是空的，Enter 只能走「提交选中按钮」；作答或跳过后由
    `restore_draft` 还原，用户打的字一个字都不丢。
    """
    st = app.st
    draft = str(getattr(st, "composer", "") or "")
    if not draft.strip() or getattr(app, "_ask_draft", None) is not None:
        return False
    app._ask_draft = (draft, int(getattr(st, "cur", 0) or 0))
    st.composer = ""
    st.cur = 0
    if hasattr(app, "_notice"):
        app._notice("输入框内容已暂存，作答后自动恢复")
    return True


def restore_draft(app):
    """还原 `stash_draft` 暂存的草稿（作答/跳过/中断都走这里）。"""
    d = getattr(app, "_ask_draft", None)
    app._ask_draft = None
    if d and not str(getattr(app.st, "composer", "") or "").strip():
        app.st.composer, app.st.cur = d[0], int(d[1] or 0)


# ── ask 面板提交（A-03）──────────────────────────────────────────────
# [2026-11-07 · 审计 A-03] 旧 `App._answer_ask` 先 `_clear_ask()` 再提交：
# 提交一失败，`_ask` / `st.ask` / 草稿全部被清，界面只剩一条会消失的
# toast，用户既不知道提交是否成功，也再找不到那个待审批项，只能重连。
# 现在改为「提交成功才清理」：失败只把错误挂回面板并还原本次输入，
# turn_id、选项、选中项原样保留，Enter 就是重试入口，不依赖 toast 存活。
def answer_ok(resp):
    """校验 `/v1/chat/answer` 的成功契约：`{"ok": true, "answer": <文本>}`。

    失败/超时由 transport 归一成 `{"error": ...}`；HTTP 非 2xx 也是 dict
    （可能带 error）。2xx 但缺 `ok`/`answer` 同样判失败 —— 把「服务端什么
    都没说」当成成功，正是状态对不上号的入口。
    """
    if not isinstance(resp, dict):
        return False, t("ask.error.bad_response")
    if resp.get("error"):
        return False, str(resp.get("error"))
    if not resp.get("ok") or "answer" not in resp:
        return False, t("ask.error.missing_fields")
    return True, ""


def _answer_idem(a, text):
    """[P2-10] 幂等键：同一个提问 + 同一份答案 => 同一个键，重试复用。

    响应丢失后重试时，服务端靠它回 ok（提问已被消费掉，正常路径只会回
    「提问已经结束了」），面板就不会永久悬挂。
    """
    import hashlib
    _a = a or {}
    raw = "%s\x1f%s\x1f%s" % (str(_a.get("turn_id") or ""),
                             str(_a.get("ask_id") or ""), text)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def answer_submit(app, text):
    """提交 ask 面板的回答；失败时保留待审批状态，界面可原地重试。"""
    st = app.st
    a = getattr(app, "_ask", None) or {}
    text = str(text or "")
    tid = str(a.get("turn_id") or getattr(app, "turn_id", "") or "")
    ui = getattr(st, "ask", None)
    if isinstance(ui, dict):
        ui.pop("error", None)               # 重试时先撤掉上一条错误行
    if app.client is None:
        _ask_failed(app, t("ask.error.offline"), text)
        return
    try:
        try:
            # [P2-10] 精确 ask_id + 幂等键；真实客户端支持这两个关键字。
            resp = app.client.answer(tid, text,
                                     ask_id=a.get("ask_id") or None,
                                     idem=_answer_idem(a, text))
        except TypeError:
            # 窄签名假客户端/旧客户端只接受 (turn_id, text)：退回两参调用，
            # 不因为增强参数把「提交成功」误判成失败。
            resp = app.client.answer(tid, text)
    except Exception as e:                                # noqa: BLE001
        _ask_failed(app, str(e) or e.__class__.__name__, text)
        return
    ok, err = answer_ok(resp)
    if not ok:
        _ask_failed(app, err, text)
        return
    app._clear_ask()                        # 只有确认成功才清状态
    app._notice(t("ask.submitted", answer=text or t("ask.skipped")))
    app.dirty = True


def _ask_failed(app, err, text):
    """失败：保留面板与 `_ask`，把失败原因与本次输入还原到界面。

    选项按钮提交（`text` 等于当前选中标签）不往输入框回填，保留选中项，
    Enter 直接重提同一个按钮；自由输入则把文字放回输入框，并用
    `retry_composer` 标记「这是重试内容」，成功后先清掉它再还原原草稿。
    """
    st = app.st
    app._ask_error = str(err or "")
    ui = getattr(st, "ask", None)
    if isinstance(ui, dict):
        ui["error"] = t("ask.submit_failed", err=app._ask_error)
    try:
        selected = app._ask_selected()
    except Exception:                                     # noqa: BLE001
        selected = ""
    if text and text != selected:
        st.composer, st.cur = text, len(text)
        if isinstance(ui, dict):
            ui["retry_composer"] = True
    app.dirty = True

