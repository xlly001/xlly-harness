"""回合事件渲染（[2026-10-01 P1] 从 cli/repl.py 拆出）。

纯搬运。这是 TUI 里最大的一块：正文流式输出、思考区开合、工具卡片、
回合统计栏、输出队列，以及表格/尺寸/颜色等渲染辅助。

状态归属
--------
_RICH_STATE / _TOOL_* / _TURN_META / _OUT_QUEUE / _MD_BUF 等共享全局
仍**定义在 repl 模块**，本模块统一通过 _R() 延迟取用——这样 repl 每轮
开头对它们的重置（_TOOL_START = {}、_RICH_STATE = {...}）能被立刻看到。
禁止在这里新增业务逻辑，只放「把事件画出来」这件事。
"""
from ..utils import os_compat
import os
import re
import sys
import time
import unicodedata

from .. import config
from ..quiet import note as _qnote
from ..ui import C
from . import code_hl as _code_hl
from . import toolstyle as _ts
from .inputbox import _ask_box, _ibox_info, _user_box
from .output_util import _phys_lines, _render_to_block, _text_to_blocks
from .statusbar import (_dw, _status_clear, _status_pause, _status_resume,
                        _status_stop, _tw, _wrap_width)




def _RPL():
    """延迟取得 repl 模块（避免循环导入）。"""
    from . import repl
    return repl


def _color_on():
    """当前是否允许颜色（无色档所有手写转义必须让路）。"""
    try:
        from . import ui_spec as _U
        return bool(_U.enabled())
    except Exception:
        return True


def _reset_seq():
    """复位序列；无色档为空串。"""
    try:
        from . import ui_spec as _U
        return _U.reset()
    except Exception:
        return chr(27) + "[0m"


def _fg_seq(role):
    """角色前景序列；无色档为空串。"""
    try:
        from . import ui_spec as _U
        return _U.fg(role)
    except Exception:
        return ""


def _log(line):
    """输出历史行：清状态行 -> （必要时换行）-> 打印。"""
    _status_clear()
    try:
        # 若正停在某行中间（如流式内容的光标），先换行避免拼接
        if _RPL()._RICH_STATE.get("cursor_visible"):
            sys.stdout.write("\b \b\n")
            sys.stdout.flush()
            _RPL()._RICH_STATE["cursor_visible"] = False
        print(line)
    except Exception as _e:
        _qnote(_e, "cli/repl:262")


def _md_table_flush(st):
    """把缓冲的 markdown 表格行画成真表格。

    [2026-10-02 修] 用户反馈「agent 输出的表格没有渲染」。原因：正文流里
    出现 markdown 表格（| a | b | 加一行 |---|---|）时，_stream_line 只会
    原样打出来——屏幕上就是一堆竖线和破折号，看不出是表格。

    这里把连续的表格行收起来，交给渲染器画成带边框的表格再输出。
    不是表格（比如第二行不是分隔行）就原样打，不做猜测。
    """
    rows = st.pop("_tbl", None) or []
    if not rows:
        return
    if len(rows) < 2:
        for r in rows:
            sys.stdout.write("%s\u2588%s %s\n" % (C.GREEN, C.RESET, r))
        return

    def _cells(s):
        s = s.strip()
        if s.startswith("|"):
            s = s[1:]
        if s.endswith("|"):
            s = s[:-1]
        return [c.strip() for c in s.split("|")]

    sep = rows[1].replace("|", "").replace("-", "").replace(":", "").replace(" ", "")
    if sep:
        for r in rows:                    # 不像表格，原样输出
            sys.stdout.write("%s\u2588%s %s\n" % (C.GREEN, C.RESET, r))
        return
    try:
        from . import rich as _r
        txt = _r._render_table({"headers": _cells(rows[0]),
                                "rows": [_cells(r) for r in rows[2:]]})
        for l in str(txt).split("\n"):
            sys.stdout.write("%s\u2588%s %s\n" % (C.GREEN, C.RESET, l))
    except Exception:
        for r in rows:
            sys.stdout.write("%s\u2588%s %s\n" % (C.GREEN, C.RESET, r))


def _body_stream():
    """取本轮正文流（没有就按当前终端宽度建一个）。

    [CLI 输出规范 v1] 正文的折行 / 上色 / 代码行号全部收敛到
    ``cli.body_render.BodyStream``，这里只负责「把增量喂进去、把整行吐上屏」。
    之前正文走的是本文件里的逐行临时逻辑：只染左轨道、正文保持终端默认色、
    代码块没有行号栏——用户反馈「全是纯白字」的根因就在这里。
    """
    st = _RPL()._RICH_STATE
    stream = st.get("_body_stream")
    if stream is None:
        try:
            from . import body_render as _br
            from .statusbar import _tw as _getw
            cols = int(_getw())
        except Exception:
            from . import body_render as _br
            cols = 80
        # [P4] 有 markdown_it 走库后端（块级结构交给库，显示/宽度仍归 body_render），
        # 无库或库异常时工厂内部自动回退 BodyStream，逐行渲染行为不变。
        try:
            stream = _br.make_body_stream(cols=cols)
        except Exception:
            stream = _br.BodyStream(cols=cols)
        st["_body_stream"] = stream
    return stream


def _flush_body_stream():
    """把正文流里还没吐完的半行 / 代码块 / 表格收尾（换阶段/回合结束前调用）。"""
    st = _RPL()._RICH_STATE
    stream = st.pop("_body_stream", None)
    if stream is None:
        return
    try:
        rows = stream.flush()
    except Exception as _e:
        _qnote(_e, "cli/turn_render.py:_flush_body_stream")
        rows = []
    try:
        _preview_clear()              # 收尾时半行预览必须先清掉，否则会粘在正文里
        for row in rows:
            if row:
                sys.stdout.write(row + "\n")
        sys.stdout.flush()
    except Exception as _e:
        _qnote(_e, "cli/turn_render.py:_flush_body_stream.print")


def _preview_enabled():
    """是否开启「半行逐字预览」。

    为什么需要：正文流按**完整行**出货，模型写一长段（没有换行）时，
    用户要盯着空白等这一整段写完才见字，观感就是「卡一下、蹦一大块」。
    预览把当前还没换行的半行先画在当前行上（`\r` + 清行重画），
    行一完成立刻清掉换成正式渲染行 —— 屏幕上得到的是逐字生长的效果。

    只在**真终端**（isatty）且没有关掉开关时启用：管道/重定向/CI 里写
    `\r`+`\x1b[2K` 会污染输出，测试也依赖纯文本。
    `XLLY_STREAM_PREVIEW=0` 可强制关闭。
    """
    if os.environ.get("XLLY_STREAM_PREVIEW", "1").strip().lower() in (
            "0", "false", "no", "off"):
        return False
    try:
        return bool(sys.stdout.isatty())
    except Exception:                                   # noqa: BLE001
        return False


def _preview_text(pending, cols):
    """把「未上屏的半行」压成一屏宽的单行预览文本（剥色/去换行/截断）。

    返回空串表示**不该预览**（空内容，或内容看起来是 Markdown 结构）：
    标题/表格/围栏/引用/列表行先画一半再被替换掉反而更花，这些交给
    正式渲染一次到位。
    """
    raw = str(pending or "")
    try:
        # widths.sw 是全仓去 ANSI 的唯一事实源（`_strip_ansi` 是别的函数里的
        # 嵌套函数，模块级拿不到 —— 别在这里再造一个私有实现）
        from .widths import sw as _sw
        text = _sw(raw)
    except Exception:                                   # noqa: BLE001
        text = re.sub(chr(27) + r"\[[0-9;?]*[A-Za-z]", "", raw)
    text = text.replace("\r", " ").replace("\n", " ")
    if not text.strip():
        return ""
    q = text.lstrip()
    if q.startswith(("#", "|", ">", "```", "- ", "* ", "1. ", "+ ")):
        return ""
    maxw = max(8, int(cols or 80) - 4)
    if len(text) <= maxw:
        return text
    # 超宽时保留尾部（用户最关心「刚写出来的那几个字」）
    return "…" + text[-(maxw - 1):]


def _preview_clear():
    """清掉当前行的预览（换成正式行之前必须先调）。"""
    st = _RPL()._RICH_STATE
    if not st.get("_preview_on"):
        return
    try:
        sys.stdout.write("\r\x1b[2K")
        sys.stdout.flush()
    except Exception as _e:                             # noqa: BLE001
        _qnote(_e, "cli/turn_render.py:_preview_clear")
    st["_preview_on"] = False


def _preview_show(text):
    """在当前行画预览（无换行，随后重画会覆盖）。"""
    st = _RPL()._RICH_STATE
    if not text:
        _preview_clear()
        return
    try:
        sys.stdout.write("\r\x1b[2K" + C.DIM + text + C.RESET)
        sys.stdout.flush()
        st["_preview_on"] = True
    except Exception as _e:                             # noqa: BLE001
        _qnote(_e, "cli/turn_render.py:_preview_show")
        st["_preview_on"] = False


def _stream_line(txt):
    """正文实时输出：交给 cli.body_render 逐行渲染（彩色正文 + 代码行号栏）。

    保留函数名是因为 session_loop / 事件分支都按这个名字接线；行为已从
    「朴素逐行打印」升级为「规范渲染」：
      · 正文用 ``text`` 暖白（不再是终端默认纯白）
      · 标题 / 加粗 / 行内代码 / 链接 / 列表 / 引用 / 表格各有角色色
      · 围栏代码块带语言徽标 + 行号栏（``XLLY_CLI_CODE_LINES=off`` 可关）
      · 流式分片被拆在行中间时由 BodyStream 缓冲，不会断色或重复行
    """
    if not txt:
        return
    st = _RPL()._RICH_STATE
    try:
        _status_clear()                  # 状态行占着当前行，先让开
    except Exception as _e:
        _qnote(_e, "cli/turn_render.py:_stream_line.status")
    try:
        rows = _body_stream().feed(txt) or []
        for row in rows:
            _preview_clear()          # 半行预览要先让位给正式行
            sys.stdout.write(row + "\n")
        sys.stdout.flush()
        # 不管这次有没有完整行，都把「还在攒的半行」画出来：
        # Markdown 库后端是按**块**出货的（空行/新块才吐），一条长段可能要
        # 好几秒才换到正式行；不预览的话用户这段时间什么都看不到。
        if _preview_enabled():
            # 老测试/自定义流可能没有 pending()（只实现了 feed/flush）：
            # 缺这个能力就只是没有预览，绝不能因此掉进下面的「朴素回退」分支
            # ——那条路会丢掉所有配色（code_hl_render_test 就是这么红的）。
            _stream = _body_stream()
            _pend = getattr(_stream, "pending", None)
            _pending_txt = _pend() if callable(_pend) else ""
            _preview_show(_preview_text(_pending_txt, _wrap_width()))
        elif rows:
            _preview_clear()
    except Exception as _e:
        # 渲染失败绝不吞内容：退回最朴素的逐行输出（宁丑勿丢）
        _qnote(_e, "cli/turn_render.py:_stream_line")
        try:
            for ln in str(txt).split("\n"):
                if ln:
                    sys.stdout.write(ln + "\n")
            sys.stdout.flush()
        except Exception:
            pass
    st["_streamed"] = True

def _out_push_text(txt):
    """正文入队：同段内追加，工具调用封口后自动另起一段。

    ⚠️ [2026-10-13 审计] **全仓无调用者**。原来 content 事件走的是入队+轮末统一渲染，
    改成"边流边显示"之后调用点被删了，但函数与 `repl.py:134` 的 import 清单都还在。
    连带影响：`_out_flush` 里那句 `_is_final = (_idx == total-1) and kind == "text"`
    永远不成立，于是 `agent>` 前缀与 `_reply_box` 也不再渲染 —— 这是**重构留下的死链**，
    不是 bug（当前行为是对的，只是这条老路径没接线）。
    要恢复"整轮统一渲染"就把它接回 content 分支；不恢复的话，删函数时记得同步删
    `repl.py` 的 import 清单（否则导入期 NameError）。
    """
    t = txt or ""
    if not t:
        return
    if (_RPL()._OUT_QUEUE and _RPL()._OUT_QUEUE[-1].get("kind") == "text"
            and not _RPL()._OUT_QUEUE[-1].get("_closed")):
        _RPL()._OUT_QUEUE[-1]["text"] += t
    else:
        _RPL()._OUT_QUEUE.append({"kind": "text", "text": t})


def _out_close_text():
    """标注段落边界：下一次正文另起一段，保证按步骤分段输出。"""
    if _RPL()._OUT_QUEUE and _RPL()._OUT_QUEUE[-1].get("kind") == "text":
        _RPL()._OUT_QUEUE[-1]["_closed"] = True


def _out_push_rich(blocks):
    """富文本块（styled_output / data_table / render）：生成即显示。

    [2026-10-02 实时化] 块是完整数据（一次给全），不存在半成品问题，
    所以入队后立刻 flush，不再等回合结束。
    """
    if not blocks:
        return
    _out_close_text()
    _RPL()._OUT_QUEUE.append({"kind": "rich", "blocks": list(blocks)})
    try:
        _out_flush()
    except Exception as _e:
        _qnote(_e, "cli/turn_render.py:221")


def _out_flush():
    """整轮结束时按生成顺序一次性渲染，返回是否输出了内容。"""
    # [2026-10-02 实时化] 流式模式下最后可能剩一行没换行（模型输出
    # 没以换行结尾），先把它补出去，否则那半行永远不显示。
    try:
        _rest = _RPL()._RICH_STATE.get("_sline")
        if _rest:
            _RPL()._RICH_STATE["_sline"] = ""
            _stream_line(_rest + "\n")
    except Exception as _e:
        _qnote(_e, "cli/turn_render.py:234")
    # [2026-10-02] 回合结束时把没来得及收尾的 markdown 表格补画出来
    try:
        _md_table_flush(_RPL()._RICH_STATE)
    except Exception as _e:
        _qnote(_e, "cli/turn_render.py:239")
    q = list(_RPL()._OUT_QUEUE)
    del _RPL()._OUT_QUEUE[:]
    if not q:
        return False
    try:
        from . import rich as _rich
    except Exception:
        _rich = None
    shown = 0
    total = len(q)
    for _idx, item in enumerate(q):
        kind = item.get("kind")
        body = None
        blocks = None
        # [2026-10-01] 整轮的最后一段正文 = 结尾正文。它和「阶段正文」
        # （工具之间的中间说明）性质不同：一个是过程旁白，一个是交代结果。
        # 这里给它加 agent> 前缀 + 空行，让它在滚动里一眼能认出来。
        _is_final = (_idx == total - 1) and kind == "text"
        if kind == "text":
            body = (item.get("text") or "").strip()
            if not body:
                continue
            try:
                blocks = _text_to_blocks(body, _wrap_width())
            except Exception:
                blocks = None
            if not blocks:
                blocks = [{"type": "text", "text": body}]
        elif kind == "rich":
            blocks = item.get("blocks") or []
            if not blocks:
                continue
        else:
            continue
        if shown:
            print()
        if _is_final:
            print(f"{C.CYAN}agent>{C.RESET}")
            print()
        try:
            if kind == "rich":
                # [CLI 输出规范 v1.1] 富文本块不再原样打印旧 rich 输出
                # （白字 + ███ 大帽）：接 blocks_render，统一轨道/角色色/表格。
                from . import blocks_render as _blocks
                _lines = _blocks.render_blocks(blocks, _tw())
                if _lines:
                    print("\n".join(_lines))
            else:
                if _rich is None:
                    raise RuntimeError("rich 渲染不可用")
                _rendered = _rich.render_rich(blocks)
                if kind == "text":
                    # [2026-10-02] agent 正文套上与用户输入框同款的上下边框，
                    # 颜色换绿色区分（用户是青色）。见 inputbox._reply_box。
                    try:
                        from .inputbox import _reply_box
                        _rendered = _reply_box(_rendered, tag="XLLY")
                    except Exception as _e:
                        _qnote(_e, "cli/turn_render.py:290")
                print(_rendered)
        except Exception:
            # 渲染失败兜底：正文原样输出，别把内容吞了
            if kind == "text" and body:
                print(body)
            else:
                for b in blocks:
                    if b.get("type") == "text":
                        print("  " + str(b.get("text", "")))
        shown += 1
    return shown > 0


_MD_TABLE = []          # 流式输出里待整块转换的表格行


def _flush_md_table(MF):
    """把缓冲的表格行整块交给 md_fix._convert_table 渲染。

    [2026-10-01 新增] 表格对齐依赖「知道整表列宽」，逐行渲染必然乱。
    """
    if not _MD_TABLE:
        return
    buf = list(_MD_TABLE)
    _MD_TABLE.clear()
    try:
        rendered = MF._convert_table(buf, _wrap_width())
        out = chr(10).join(rendered)
    except Exception as _e:
        _qnote(_e, "cli/turn_render:table")
        out = chr(10).join(MF._convert_line(l, _wrap_width()) for l in buf)
    try:
        _RPL()._RICH_STATE["content_lines"] = (
            _RPL()._RICH_STATE.get("content_lines", 0) + _phys_lines(out))
        sys.stdout.write(out + chr(10))
        sys.stdout.flush()
    except Exception as _e:
        _qnote(_e, "cli/turn_render:table-write")


def _render_md_chunk(text, flush=False):
    """流式 Markdown：按行实时转换（粗体/代码/标题/列表/引用）。

    ⚠️ [2026-10-13 审计] **全仓无调用者、无 import**。当前正文流走的是
    `_stream_line`（见上面 `_out_push_text` 的说明）。因为没人调它，
    `_RPL()._MD_BUF` 实际上**永远是空的** —— 于是依赖它的三处也跟着空转：
    `_flush_md()`（被 final / 回合收尾调用）恒返回、`_MD_TABLE`/`_flush_md_table`
    整块表格渲染永不触发、`slash_commands._turn_reply_text` 的 `_MD_BUF` 兜底
    永远是空串（那条兜底因此形同虚设，正文实际来自 `_LAST_REPLY`）。
    **不要以为"表格在流式渲染时被特殊处理"** —— 那条路现在没接线。
    """
# [P1 搬运] 原 global 声明已移除：这些名字归 repl 模块，统一走 _R() 访问
    try:
        from . import md_fix as _MF
    except Exception:
        _MF = None

    _RPL()._MD_BUF += text or ""

    # 找到所有完整行（以 chr(10) 结尾），逐行转换并打印。
    # [2026-10-01 fix] 表格必须整块处理：单行 pipe 拿不到列宽，
    # 之前每行走 _convert_line，表格原样吐出去，一折行就全乱。
    # 这里把连续的表格行缓冲起来，遇到非表格行或 flush 时整块转换。
    while chr(10) in _RPL()._MD_BUF:
        line, _RPL()._MD_BUF = _RPL()._MD_BUF.split(chr(10), 1)
        if (_MF is not None and line.strip().startswith("|")
                and line.count("|") >= 2):
            _MD_TABLE.append(line)
            continue
        if _MD_TABLE:
            _flush_md_table(_MF)
        out = (_MF._convert_line(line, _wrap_width()) if _MF else line)
        try:
            _RPL()._RICH_STATE["content_lines"] = (
                _RPL()._RICH_STATE.get("content_lines", 0) + _phys_lines(out))
            sys.stdout.write(out + chr(10))
            sys.stdout.flush()
        except Exception as _e:
            _qnote(_e, "cli/repl:295")

    if flush:
        if _MD_TABLE:
            _flush_md_table(_MF)
        # 剩余不完整行，一次性转换输出
        if _RPL()._MD_BUF:
            out = (_MF._convert_line(_RPL()._MD_BUF, _wrap_width())
                   if _MF else _RPL()._MD_BUF)
            try:
                _RPL()._RICH_STATE["content_lines"] = (
                    _RPL()._RICH_STATE.get("content_lines", 0) + _phys_lines(out))
                sys.stdout.write(out)
                sys.stdout.flush()
            except Exception as _e:
                _qnote(_e, "cli/repl:307")
        _RPL()._MD_BUF = ""


def _flush_md():
# [P1 搬运] 原 global 声明已移除：这些名字归 repl 模块，统一走 _R() 访问
    try:
        from . import md_fix as _MF
        _RPL()._MD_BUF = _MF.fix(_RPL()._MD_BUF, _wrap_width())
    except Exception as _e:
        _qnote(_e, "cli/repl:316")
    if _RPL()._MD_BUF:
        try:
            _RPL()._RICH_STATE["content_lines"] = (
                _RPL()._RICH_STATE.get("content_lines", 0) + _phys_lines(_RPL()._MD_BUF))
            print(_RPL()._MD_BUF, end="", flush=True)
        except Exception as _e:
            _qnote(_e, "cli/repl:323")
        _RPL()._MD_BUF = ""


def _hsl_to_rgb(h, s, l):
    """HSL -> (r,g,b)，h 单位度 0-360，s/l 0-1。"""
    h = h % 360
    c = (1 - abs(2 * l - 1)) * s
    x = c * (1 - abs((h / 60) % 2 - 1))
    m = l - c / 2
    if h < 60:      r1, g1, b1 = c, x, 0
    elif h < 120:   r1, g1, b1 = x, c, 0
    elif h < 180:   r1, g1, b1 = 0, c, x
    elif h < 240:   r1, g1, b1 = 0, x, c
    elif h < 300:   r1, g1, b1 = x, 0, c
    else:           r1, g1, b1 = c, 0, x
    return (int((r1 + m) * 255), int((g1 + m) * 255), int((b1 + m) * 255))


def _human_chars(n):
    """字符数按 **1000 进制** 显示。

    [2026-09-30 修] 原来复用了 human_tokens（1024 进制，那是给厂商 token 窗口
    用的），于是 max_context_chars=200000 在状态栏显示成 "195.3k"
    —— 用户拿配置里的 200000 去对，对不上，正是"数对不上"的一例。
    字符预算按十进制显示才是 200k。
    """
    try:
        v = int(n or 0)
    except (TypeError, ValueError):
        return str(n)
    if v <= 0:
        return "0"
    if v >= 1000000:
        return f"{v / 1000000:.1f}M".replace(".0M", "M")
    if v >= 1000:
        return f"{v / 1000:.1f}k".replace(".0k", "k")
    return str(v)


def _print_turn_meta():
    _meta_refresh()

    # 回答后：全宽蓝框 + 配置 + token + 彩虹条(上下文/额度)。

    if not isinstance(_RPL()._TURN_META, dict):
        _RPL()._TURN_META = {"start": 0.0, "steps": 0, "tools": 0,
                      "tools_time": 0.0, "tokens": 0, "content_chars": 0,
                      "had_content": False, "printed": False}
    if not isinstance(_RPL()._LAST_USAGE, dict):
        _RPL()._LAST_USAGE = {}

    if _RPL()._TURN_META.get("printed"):
        return
    if not _RPL()._LAST_USAGE:
        if not _RPL()._LAST_GOOD:
            return
        _RPL()._LAST_USAGE = dict(_RPL()._LAST_GOOD)
        _RPL()._TURN_META["stale"] = True
        print(f"  {C.YELLOW}[!!] 本轮未返回用量统计（API 异常或流中断），以下是上一轮数据{C.RESET}")
    _RPL()._TURN_META["printed"] = True

    u = _RPL()._LAST_USAGE
    if not _RPL()._TURN_META.get("stale"):
        _RPL()._LAST_GOOD = dict(u)
    p = u.get("prompt", 0) or 0
    c = u.get("completion", 0) or 0
    t = u.get("total", p + c) or (p + c)
    hit = u.get("cache_hit", 0) or 0
    rate = (hit / p * 100) if p else 0

    rows = _meta_usage_rows(_RPL()._TURN_META, t, p, hit, rate)

    f = _meta_frame()

    print()
    print(f"  {C.CYAN}\u250c" + "\u2500" * f["inner"] + "\u2510" + C.RESET)

    # 配置行（紧凑）
    _meta_config_row(f, p, hit, rate)

    print(f"  {C.CYAN}\u251c" + "\u2500" * f["inner"] + "\u2524" + C.RESET)
    if rows:
        for (_lbl, _txt) in rows:
            f["row_render"](f"{C.CYAN}{_lbl}{C.RESET}{f['VAL']}{_txt}{f['RST']}")

    # 上下文 + 额度：两条等宽进度条，标签 6 列对齐，尾部左对齐
    _meta_bars(f, p)
    print(f"  {C.CYAN}\u2514" + "\u2500" * f["inner"] + "\u2518" + C.RESET)
    _RPL()._LAST_USAGE = {}


def _meta_refresh() -> None:
    """实时刷新：每次渲染前重读 config.toml + 清余额缓存。"""
    try:
        from .. import config_loader
        from .. import config as _cfgmod
        _fresh = config_loader.load()
        _cfgmod.apply(_fresh)
    except Exception:
        _qnote(sys.exc_info()[1], "cli/repl:784")
    try:
        from .. import balance as _bal_mod
        _bal_mod._BAL_CACHE["ts"] = 0.0   # 强制下次查询
    except Exception as _e:
        _qnote(_e, "cli/turn_render.py:452")


def _meta_usage_rows(meta, t, p, hit, rate) -> list:
    """本轮用量行 + 会话/日/月/年累计（记账已中央化，这里只读）。"""
    bits = []
    if meta.get("steps"):
        bits.append(f"{meta['steps']} 步")
    if meta.get("tools"):
        bits.append(f"{meta['tools']} 工具")
    if meta.get("content_chars"):
        bits.append(f"{meta['content_chars']} 字")
    if t:
        bits.append(f"{t/1000:.1f}k tok" if t >= 1000 else f"{t} tok")
    if p and hit:
        bits.append(f"缓存 {rate:.0f}%")

    rows = []
    if bits:
        rows.append(("本轮  ", " · ".join(bits)))

    try:
        from ..storage import token_stats
        from ..state import STATE as _st
        _sess = _st.get("session", "default") if isinstance(_st, dict) else "default"
        _ws = _st.get("workspace", "default") if isinstance(_st, dict) else "default"
        _key = f"{_ws}/{_sess}"
        # [2026-09-29 fix] 记账已中央化到 llm/client.py，此处只读取显示。
        try:
            _cb = token_stats.get(session=_key)
            _sess_tok = (int((_cb or {}).get("total", 0) or 0)
                         if isinstance(_cb, dict) else 0)
        except Exception:
            _sess_tok = 0
        try:
            _d_tok, _m_tok, _y_tok = token_stats.daily_totals()
        except Exception:
            _d_tok = _m_tok = _y_tok = 0
        rows.append(("用量  ",
                     f"会话 {token_stats.fnum(_sess_tok)} · "
                     f"今日 {token_stats.fnum(_d_tok)} · "
                     f"月 {token_stats.fnum(_m_tok)} · "
                     f"年 {token_stats.fnum(_y_tok)}"))
    except Exception as _e:
        _qnote(_e, "cli/repl:481")
    return rows


def _meta_frame() -> dict:
    """颜色档位 + 框宽 + 行渲染闭包（配置行与进度条共用）。"""
    ESC = chr(27)
    RST = ESC + "[0m"
    KEY = ESC + "[38;5;244m"
    VAL = ESC + "[38;5;231m"
    MODEL_C = ESC + "[38;5;87m"
    OK_C = ESC + "[38;5;46m"
    WARN_C = ESC + "[38;5;226m"
    CRIT_C = ESC + "[38;5;196m"
    MID_C = ESC + "[38;5;214m"
    if not _color_on():
        RST = KEY = VAL = MODEL_C = OK_C = WARN_C = CRIT_C = MID_C = ""

    try:
        _cols = _tw()
    except Exception:
        _cols = 90
    _box = max(60, _cols - 2)
    _inner = _box - 2

    def _strip_ansi(t):
        # [2026-10-04 优化] 统一走 widths 的通用剥离（含光标移动/清行）。
        from .widths import sw as _swx
        return _swx(t)

    def _row_render(text):
        plain = _strip_ansi(text)
        vw = _dw(plain)          # [2026-10-04] 走 widths 单一事实源
        avail = _inner - 2
        if vw > avail:
            # 超宽时按可见字符截断，保留 ANSI（简化处理：按字符数截）
            acc, cut_chars = 0, 0
            in_esc = False
            for ch in text:
                if ch == chr(27):
                    in_esc = True
                if in_esc:
                    if ch.isalpha():
                        in_esc = False
                    continue
                cw = _dw(ch)         # [2026-10-04] 同上
                if acc + cw > avail - 1:
                    break
                acc += cw
                cut_chars += 1
            # 按可见字符数从头遍历 text，保留 ANSI
            out, seen, in_esc = [], 0, False
            for ch in text:
                out.append(ch)
                if ch == chr(27):
                    in_esc = True
                    continue
                if in_esc:
                    if ch.isalpha():
                        in_esc = False
                    continue
                seen += 1
                if seen >= cut_chars:
                    break
            text = ("".join(out) + chr(27) + "[0m...") if _color_on() else ("".join(out) + "...")
            vw = avail - 1
        pad = " " * max(0, avail - vw)
        print(f"  {C.CYAN}\u2502{C.RESET} {text}{pad} {C.CYAN}\u2502{C.RESET}")

    def _ratio_c(r):
        if r < 0.5:
            return OK_C
        if r < 0.7:
            return WARN_C
        if r < 0.85:
            return MID_C
        return CRIT_C

    def _uvw(text):
        # [2026-10-04] 收敛到 widths（原来是第三套本地实现）
        return _dw(_strip_ansi(text))

    def _lbl(text, total=6):
        return text + " " * max(0, total - _uvw(text))

    return {"ESC": ESC, "RST": RST, "KEY": KEY, "VAL": VAL, "MODEL_C": MODEL_C,
            "OK_C": OK_C, "WARN_C": WARN_C, "CRIT_C": CRIT_C, "MID_C": MID_C,
            "inner": _inner, "row_render": _row_render, "ratio_c": _ratio_c,
            "uvw": _uvw, "lbl": _lbl}


def _meta_config_row(f, p, hit, rate) -> None:
    """配置行：模型/预设/effort/窗口/输出/温度/缓存/步数。"""
    try:
        # [2026-09-29 fix2] 全部改读 config.status_facts()：界面写的就是
        # 模型真正拿到的参数（原来写死的 _MM 表对不上正式名）。
        _f = config.status_facts()
        _model = _f["model"]
        _effort_raw = _f["effort_key"]
        _effort_cn = _f["effort"]
        _ec = (f["OK_C"] if _effort_raw == "low"
               else (f["WARN_C"] if _effort_raw in ("high", "medium", "mid")
                     else (f["CRIT_C"] if _effort_raw == "max" else f["VAL"])))
        _preset = _f["preset_key"]
        _preset_cn = _f["preset"]
        # [2026-10-02 改] 按「预设强度占比」上色，改数值/加删档位都不用动。
        _pr = None
        try:
            from .. import config_loader as _CL
            _pr = _CL.preset_ratio(_preset)
        except Exception:
            _pr = None
        if _pr is None:
            _preset_c = f["MID_C"]          # 认不出档位：中性色，不臆测
        else:
            _preset_c = (f["OK_C"] if _pr <= 0.34
                         else (f["WARN_C"] if _pr <= 0.67 else f["CRIT_C"]))
        _cache_c = (f["OK_C"] if rate >= 90
                    else (f["WARN_C"] if rate >= 70 else f["CRIT_C"]))
        _steps = _RPL()._TURN_META.get("steps", 0) or 0
        # [2026-10-02 改] 阈值跟着 agent.max_steps 按比例走，不再写死 7/15。
        try:
            _cap = int(getattr(config, "MAX_STEPS", 0) or 0)
        except Exception:
            _cap = 0
        if _cap > 0:
            _warn_at = max(5, int(_cap * 0.40))
            _crit_at = max(_warn_at + 3, int(_cap * 0.75))
        else:
            _warn_at, _crit_at = 7, 15          # 拿不到配置就退回旧阈值
        _sc = (f["OK_C"] if _steps <= _warn_at
               else (f["WARN_C"] if _steps <= _crit_at else f["CRIT_C"]))
        _ctx_win = config.human_tokens(_f["ctx_window"])
        _out_cap = config.human_tokens(_f["out_cap"])
        _sep = f" {f['KEY']}\u00b7{f['RST']} "
        # [2026-09-29 fix] 状态栏显示正式名，接口仍用 id
        _parts = [f"{f['MODEL_C']}{_model}{f['RST']}"]
        if _preset_cn:
            _parts.append(f"{_preset_c}{_preset_cn}{f['RST']}")
        if _effort_cn:
            _parts.append(f"{_ec}{_effort_cn}{f['RST']}")
        _parts.append(f"{f['MODEL_C']}{_ctx_win}{f['RST']}")
        _parts.append(f"{f['MID_C']}{_out_cap}{f['RST']}")
        try:
            _temp = float(getattr(config, "MODEL_TEMPERATURE", 0.3))
            _temp_c = (f["OK_C"] if _temp <= 0.4
                       else (f["WARN_C"] if _temp <= 0.8 else f["CRIT_C"]))
            _parts.append(f"{_temp_c}{_temp:.1f}{f['RST']}")
        except Exception as _e:
            _qnote(_e, "cli/repl:592")
        if p and hit:
            _parts.append(f"{_cache_c}{rate:.0f}%{f['RST']}")
        if _steps:
            _parts.append(f"{_sc}{_steps}步{f['RST']}")
        f["row_render"](_sep.join(_parts))
    except Exception as _e:
        _qnote(_e, "cli/repl:599")


def _meta_context_tail(f, p) -> tuple:
    """上下文条尾：优先治理预算口径（与压缩日志同源），拿不到才退回 token 比。"""
    from .. import config as _cfgmod
    from ..state import STATE as _ST
    _gov_pct = _ST.get("ctx_ratio")
    _gov_chars = _ST.get("ctx_chars") or 0
    _gov_budget = _ST.get("ctx_budget") or 0
    _win_tok = int(_cfgmod.status_facts().get("ctx_window") or 0)
    if _win_tok <= 0:
        _win_tok = int(getattr(_cfgmod, "CONTEXT_WINDOW", 0) or 0)

    if isinstance(_gov_pct, (int, float)) and _gov_budget:
        _r = min(1.0, max(0.0, float(_gov_pct) / 100.0))
        _pct = f"{float(_gov_pct):5.1f}%"
        _ctx_tail = (f"{f['ratio_c'](_r)}{_pct}{f['RST']} {f['VAL']}"
                     f"{_human_chars(_gov_chars)}"
                     f"/{_human_chars(_gov_budget)}{f['RST']}"
                     f"{C.DIM} 字{C.RESET}")
    else:
        _r = min(1.0, p / max(1, _win_tok)) if _win_tok > 0 else 0.0
        _pct = f"{_r*100:5.1f}%" if _win_tok > 0 else "  n/a"
        # [2026-09-30 fix] 这一支分母是模型窗口（token），和治理预算（字符）
        # 不是一个量。不把预算一并标出来，就会被读成「状态栏和配置不符」。
        _bud_now = 0
        try:
            from ..agent import context as _ctxm
            _bud_now = _ctxm.budget_chars()
        except Exception:
            _bud_now = 0
        _bud_txt = (f"{C.DIM} 预算{_human_chars(_bud_now)}字{C.RESET}"
                    if _bud_now else "")
        _ctx_tail = (f"{f['ratio_c'](_r)}{_pct}{f['RST']} {f['VAL']}"
                     f"{_cfgmod.human_tokens(p)}/"
                     f"{_cfgmod.human_tokens(_win_tok)}{f['RST']}"
                     f"{C.DIM}窗{C.RESET}{_bud_txt}")
    return _ctx_tail, _r


def _meta_quota_tail(f) -> dict:
    """额度尾：余额（不可查就如实说）+ 日/月/年花费（近似汇率折人民币）。"""
    from .. import cost as _cost_mod
    from .. import balance as _bal_mod
    try:
        _today_usd, _month_usd, _year_usd = _cost_mod.period_totals()
    except Exception:
        _today_usd = _month_usd = _year_usd = 0.0
    # [2026-09-30 修] 余额查不到就如实显示「无接口/未配 key/查询失败」，
    # 不再兜底成 0.0（那会被读成"余额是零"）。
    _bal = 0.0
    _bal_ok = False
    _bal_txt = "不可查"
    try:
        # [2026-10-16 修·实跑卡顿] 收尾渲染**绝不联网**：只读缓存/上次真值。
        _br = _bal_mod.query_balance(timeout=5, allow_network=False)
        if _br.get("available"):
            _bal = float(_br["balance"])
            _bal_ok = True
            _bal_txt = _bal_mod.balance_note(_br)
        else:
            _bal_txt = _bal_mod.balance_note(_br)
    except Exception as _e:
        _qnote(_e, "cli/repl:bal")
        _bal_txt = "查询失败"

    ESC = f["ESC"]
    _GRN_C = ESC + "[38;5;46m"
    _YEL_C = ESC + "[38;5;226m"
    _ORG_C = ESC + "[38;5;208m"
    _PUR_C = ESC + "[38;5;135m"
    if not _color_on():
        _GRN_C = _YEL_C = _ORG_C = _PUR_C = ""

    # [fix5] 花费记录是美元、余额是人民币，统一按近似汇率折算（估算值）。
    _FXR = 7.2
    _today_cny = float(_today_usd or 0.0) * _FXR
    _month_cny = float(_month_usd or 0.0) * _FXR
    _year_cny = float(_year_usd or 0.0) * _FXR
    RST = f["RST"]
    _bud_tail = (f"{_GRN_C}余{_bal_txt}{RST} "
                 f"{_YEL_C}日¥{_today_cny:.2f}{RST} "
                 f"{_ORG_C}月¥{_month_cny:.2f}{RST} "
                 f"{_PUR_C}年¥{_year_cny:.2f}{RST}")

    _sy = max(0.0, _today_cny)
    _smo = max(0.0, _month_cny)
    _syr = max(0.0, _year_cny)
    # [2026-09-30 修] 余额查不到时不把「余」画进条里（按可查性决定）。
    if _bal_ok:
        _qv = (max(0.0, _bal), _sy, _smo, _syr)
        _qc4 = (_GRN_C, _YEL_C, _ORG_C, _PUR_C)
        _qn4 = ("余", "日", "月", "年")
    else:
        _qv = (_sy, _smo, _syr)
        _qc4 = (_YEL_C, _ORG_C, _PUR_C)
        _qn4 = ("日", "月", "年")
    return {"tail": _bud_tail, "qv": _qv, "qc4": _qc4, "qn4": _qn4,
            "ycap": (_syr if _syr > 0 else max(_qv))}


def _meta_bars(f, p) -> None:
    """上下文 + 额度两条等宽进度条（标签 6 列对齐，尾部左对齐）。"""
    if p <= 0:
        return
    print(f"  {C.CYAN}├" + "─" * f["inner"] + "┤" + C.RESET)
    try:
        _uvw = f["uvw"]
        _lbl = f["lbl"]
        _avail = f["inner"] - 2
        _LBL_W = 6
        _ctx_tail, _r = _meta_context_tail(f, p)
        _q = _meta_quota_tail(f)
        # 两条 bar 等宽：按较长尾部预留，保证左右对齐且不超框
        _tail_w = max(_uvw(_ctx_tail), _uvw(_q["tail"]))
        _barw = max(8, _avail - _LBL_W - 2 - _tail_w)

        f["row_render"](f"{f['KEY']}{_lbl('上下文')}{f['RST']} "
                        f"{_RPL()._rainbow_bar(_r, _barw)} {_ctx_tail}")

        # 额度条：年=满量程（上限），余/日/月按占年百分比从左向右画；
        # 短段后画（叠在上层），保证最短段不被长段压住颜色。
        _qv, _qc4 = _q["qv"], _q["qc4"]
        _nseg = len(_qv)
        _ycap = _q["ycap"]
        _qints = None
        if _ycap <= 0:
            _bbar = C.DIM + "░" * _barw + f["RST"]
        else:
            _lens = []
            for _v in _qv:
                _ln = min(_barw, max(0, int(round(_v / _ycap * _barw))))
                if _v > 0 and _ln == 0:
                    _ln = 1
                _lens.append(_ln)
            _canvas = [None] * _barw
            for _ln, _i in sorted(((_lens[_i], _i) for _i in range(_nseg)),
                                  key=lambda x: (-x[0], -x[1])):
                for _x in range(_ln):
                    _canvas[_x] = _i
            _parts = []
            _prev = None
            for _x in range(_barw):
                _i = _canvas[_x]
                if _i != _prev:
                    if _prev is not None:
                        _parts.append(f["RST"])
                    if _i is not None:
                        _parts.append(_qc4[_i])
                    _prev = _i
                _parts.append("█" if _i is not None else "░")
            if _prev is not None:
                _parts.append(f["RST"])
            _bbar = "".join(_parts)
            _qints = [int(round(v / _ycap * 100)) for v in _qv]
        f["row_render"](f"{f['KEY']}{_lbl('额度')}{f['RST']} {_bbar} {_q['tail']}")
        if _qints:
            _pc_t = " ".join(
                f"{_qc4[_qi]}{_q['qn4'][_qi]}{_qints[_qi]}%{f['RST']}"
                for _qi in range(_nseg))
            f["row_render"](f"{f['KEY']}{_lbl('占年')}{f['RST']} {_pc_t}")
    except Exception as _e:
        _qnote(_e, "cli/repl:698")


def _fmt_size(chars):
    """字符数转可读大小。"""
    n = int(chars)
    if n < 1000:
        return f"{n}B"
    if n < 1000 * 1000:
        return f"{n/1000:.1f}KB"
    return f"{n/1000000:.2f}MB"


def _looks_like_table(text):
    lines = text.split("\n")
    if len(lines) < 2:
        return False
    pipe_lines = sum(1 for l in lines if l.count("|") >= 2)
    return pipe_lines >= 2


def _extract_table(text):
    from . import rich
    lines = text.split("\n")
    table_lines = []
    for l in lines:
        if l.count("|") >= 2:
            table_lines.append(l)
    if len(table_lines) < 2:
        return None
    headers = []
    rows = []
    for l in table_lines:
        cells = [c.strip() for c in l.strip().strip("|").split("|")]
        if not cells:
            continue
        if not headers:
            headers = cells
        elif all(not c or c.startswith("-") or c.startswith("+") for c in cells):
            continue
        else:
            rows.append(cells)
    if not headers or not rows:
        return None
    return rich._render_table({"headers": headers, "rows": rows})


def _print_event(event, data):
    """事件打印：先清掉并暂停状态行，打印完在自然暂停处恢复。

    这样状态行不会与正文/工具输出互相覆盖、串行。

    [CLI 输出规范 v1] 非流式事件到达前先把正文流收尾：否则工具行、思考框、
    回合总结会插到正文段落中间（长任务里表现成「结果被顶到后面」）。
    """
    _status_pause()
    try:
        if event not in ("content", "reasoning", "usage"):
            _flush_body_stream()
        _print_event_inner(event, data)
    finally:
        # 行尾暂停：允许状态行重新绘制（若整轮已结束会被 _status_stop 接管）
        if event in ("end", "final"):
            _status_stop()
        else:
            _status_resume()


def _think_summary(lines, limit=None):
    """把一次思考的缓冲提炼成人类可读的要点列表（供思考框收尾展示）。

    [2026-09-29 二次升级] 用户要求：小结给人类看，必须看得懂、信息不能
    少、不许省略、不折叠。因此这里：
      1) 不再固定 3 条 —— 条数按思考量自适应：思考越多，提炼的要点越多
         (limit=None 时按 len(clean) 取 3~12 条)；
      2) 不做「首句 → 结论句」的拼接，改成逐条独立要点，保留完整句子，
         不在这一层截断（折行交给展示方，且展示方也不截断）；
      3) 排序仍按可读性：思路起点 → 结论/根因/方案类关键句 → 其它要点。
    每个要点都是完整句子，信息量只增不减。
    """
    clean, seen = [], set()
    for ln in (lines or []):
        s = str(ln).strip().strip("-*·•># ")
        s = re.sub(r"\s+", " ", s)
        if len(s) < 4:
            continue
        if s in seen:
            continue
        seen.add(s)
        clean.append(s)
    if not clean:
        return []
    n = len(clean)
    if limit is None:
        # 不设上限：思考多少就总结多少条，绝不丢信息（用户明确要求）
        limit = n
    KEYS = ("结论", "因此", "所以", "根因", "方案", "关键", "原因",
            "发现", "确认", "修复", "计划", "问题", "搞定", "注意", "→")
    focus, rest = [], []
    for s in clean:
        (focus if any(k in s for k in KEYS) else rest).append(s)
    out = [clean[0]]                     # 思路起点：让用户看到从哪想起
    for s in focus:                      # 再补结论/根因/方案类关键句
        if s not in out:
            out.append(s)
    for s in rest:                       # 最后补其它要点
        if s not in out:
            out.append(s)
    # 若思考本身不长（要点数不超过上限），全部展示，绝不丢信息
    return out if n <= limit else out[:limit]


def _open_think_frame():
    """画思考框的顶边。延迟到第一个内容分片到达时才调用。

    [2026-10-02 新增] 背景：原来 `thinking` 事件一到达就无条件打印顶边，
    而内容要等 `reasoning` 分片才来。模型这一轮没吐思考内容（或被
    reasoning_guard 吃掉）时，屏上就只剩一对边框加一行「阶段总结 · 3.4s」，
    纯噪声。现在改为延迟开框：没有内容就一个字符都不上屏。
    """
    if _RPL()._RICH_STATE.get("think_drawn"):
        return
    _E = chr(27)
    _R = _reset_seq()
    try:
        _cols = _tw()
    except Exception:
        _cols = 80
    _BW = max(20, _cols - 4)
    _t = _RPL()._think_title()
    _ec = _RPL()._think_edge(0)
    print()
    print(_ec + "╭" + _t + _ec + "─" * max(0, _BW - 10) + "╮" + _R)
    _RPL()._RICH_STATE["think_drawn"] = True


# ── 思考区排版助手（v1.1）────────────────────────────────────
def _think_join(parts):
    """把短行拼成一段：中文之间不加空格，ASCII 词之间才加空格。"""
    out = ""
    for raw in parts:
        piece = str(raw or "").strip()
        if not piece:
            continue
        if not out:
            out = piece
            continue
        a, b = out[-1], piece[0]
        ascii_a = a.isascii() and (a.isalnum() or a in "_-/.@:~")
        ascii_b = b.isascii() and (b.isalnum() or b in "_-/.@:~")
        if ascii_a or ascii_b:
            out += " " + piece
        elif a in "。！？；.!?;":
            out += " " + piece
        else:
            out += piece
    return out


def _think_strict(seg, width):
    """兜底：纯文本段一定按可见宽度切断（避免右边框被顶出）。"""
    if _dw(seg) <= width:
        return [seg]
    out, cur, acc = [], [], 0
    for ch in seg:
        cw = _dw(ch)
        if acc + cw > width and cur:
            out.append("".join(cur))
            cur, acc = [], 0
        cur.append(ch)
        acc += cw
    if cur:
        out.append("".join(cur))
    return out or [""]


def _think_row(content, body_w):
    """画一行框内内容（自动补右边框；首行时补顶边）。"""
    st = _RPL()._RICH_STATE
    if not st.get("think_drawn"):
        _open_think_frame()
    ri = int(st.get("think_edges", 0) or 0)
    st["think_edges"] = ri + 1
    ec = _RPL()._think_edge(ri)
    rst = _reset_seq()
    plain_w = _dw(_code_hl.strip_ansi(content))
    pad = " " * max(0, body_w - plain_w)
    print(ec + "\u2502" + rst + " " + content + rst + pad + " "
          + ec + "\u2502" + rst)
    st["think_lines"] = int(st.get("think_lines", 0) or 0) + 1


def _think_text(text, body_w):
    """思考叙述行：软折行 + 清 markdown 标记 + 低干扰正文色。"""
    from . import ui_spec as _U
    try:
        from .md_fix import _soft_wrap as _sw
        rows = _sw(text, max(8, body_w - 6)) or [text]
    except Exception:
        rows = _think_strict(text, max(8, body_w - 6))
    for seg in rows:
        seg = str(seg).replace("**", "").replace("`", "")
        for one in _think_strict(seg, body_w):
            _think_row(_U.style(one, "think.text"), body_w)


def _think_code_header(lang, body_w):
    """思考区代码块的迷你头：``▸ python``（语义色、不加框线）。"""
    from . import ui_spec as _U
    label = _U.glyph("code_badge") + " " + (lang or "code")
    _think_row(_U.paint(label, _U.lang_role(lang), bold=True), body_w)


def _think_code_line(line, body_w):
    """思考区代码行：行号 + ``┆`` + muted 语法色；超宽硬折续行。"""
    from . import ui_spec as _U
    st = _RPL()._RICH_STATE
    no = int(st.get("think_code_no", 0) or 0) + 1
    st["think_code_no"] = no
    fence = st.get("think_fence") or "plain"
    hlst = st.get("think_hl_state") or {}
    try:
        colored = _code_hl.highlight_line(line, fence, "muted", hlst)
    except Exception:
        colored = line
    code_w = max(6, body_w - 7)
    segs = (_U.split_visible(colored, code_w)
            if _U.dw(colored) > code_w else [colored])
    for i, seg in enumerate(segs):
        if i == 0:
            prefix = (" " + _U.paint(str(no).rjust(3), "code.num") + " "
                      + _U.paint(_U.glyph("gutter_sep"), "code.sep") + " ")
        else:
            prefix = (" " + "  " + _U.paint(_U.glyph("cont"), "code.num.key")
                      + " " + _U.paint(_U.glyph("gutter_sep"), "code.sep")
                      + " ")
        _think_row(prefix + seg, body_w)


def _close_think_box():
    """收尾思考框：底边框 + 白色总结行（思考完成 · 耗时 · 行数）。

    [2026-09-29 fix] 原先思考框的收尾只在 thinking_done 里做，而该事件
    时序错误导致框一开就关、内容成孤立行。现在所有需要收尾的位置统一
    调用本函数，并输出一行白色总结。
    """
    if not _RPL()._RICH_STATE.get("think_open"):
        return
    # [2026-10-04 fix] 「短行合并」缓冲兜底：原来只有 thinking_done 分支
    # 才会把 think_pend 吐出来。模型没发那个事件（或收尾走 content 路径）时，
    # 攒着的短行一个字都不显示——用户看到「思考很久，框里却空的」；
    # 更糟的是它还会残留到下一轮（串轮）。这里无条件吐出。
    _pend = _RPL()._RICH_STATE.pop("think_pend", None) or []
    if _pend:
        try:
            _think_text(_think_join(_pend), max(20, _tw() - 6))
        except Exception as _e:
            _qnote(_e, "cli/turn_render.py:close-think-pend")

    # [2026-10-02] 延迟开框的收尾：框里一个字都没有（thinking 之后
    # reasoning 分片一个没来），连顶边都没画过，那就整个撤掉——
    # 不打印底边、不打「阶段总结」，也不留空行。这是空思考的出口。
    if not _RPL()._RICH_STATE.get("think_drawn"):
        _RPL()._RICH_STATE["think_open"] = False
        _RPL()._RICH_STATE["think_lines"] = 0
        _RPL()._RICH_STATE["think_t0"] = 0
        _RPL()._RICH_STATE["think_buf"] = []
        return
    _E = chr(27)
    # [三次升级] 底边框接续正文行号，让整框渐变连贯不断层
    _B = _RPL()._think_edge(int(_RPL()._RICH_STATE.get("think_edges", 0) or 0))
    _Wt = _fg_seq("text.strong")
    _R = _reset_seq()
    try:
        _cols = _tw()
    except Exception:
        _cols = 80
    _BW = max(20, _cols - 4)
    t0 = _RPL()._RICH_STATE.get("think_t0") or 0
    dt = (time.time() - t0) if t0 else 0
    n = int(_RPL()._RICH_STATE.get("think_lines", 0) or 0)
    bits = ["阶段总结"]
    if dt >= 0.1:
        bits.append(f"{dt:.1f}s")
    if n:
        bits.append(f"{n} 行")
    label = " " + " · ".join(bits) + " "
    _fill = max(2, _BW - _dw(label) - 1)
    print(_B + "╰─" + _Wt + label + _R + _B + "─" * _fill + "╯" + _R)
    # [2026-09-29 三次修复] 用户反馈「阶段总结不见了」：上一轮二次升级把
    # 每框的要点打印整段关掉（只留一行「思考完成」），阶段总结就消失了。
    # 现在恢复：收尾行标题改为「阶段总结」，下面逐条打印本阶段要点，
    # 每条都是完整句子，不做首尾拼接、不折叠（超出上限只提示条数）。
    _pts = []
    try:
        _pts = _think_summary(list(_RPL()._RICH_STATE.get("think_buf") or []))
    except Exception:
        _pts = []
    if _pts:
        # [2026-09-30 改] 用户要求：阶段总结不是思考的一部分，应该用**正文颜色**
        # 且**简短**。原来用 245 灰（和思考流同色）最多打 12 条、每条还换行，
        # 看起来像思考的延续，把屏幕刷得很长。
        # 现在：正文色 + 最多 3 条 + 每条压成一行。
        from .rich import _wrap_display as _wd
        _body_w = max(20, _BW - 6)
        _MAXP = 3
        for _p in _pts[:_MAXP]:
            _one = re.sub(r"\s+", " ", str(_p)).strip()
            # [2026-10-04 fix] 原来用 len() 当宽度：一行 30 个汉字实际
            # 占 60 列，len 只有 30，于是不截断就超宽、被终端自动折行，
            # 版式冲散。改成按显示宽度截断，并把 3 列缩进算进预算。
            _lim = max(8, _body_w - 5)
            if _dw(_one) > _lim:
                from .widths import trunc as _trunc
                _one = _trunc(_one, _lim)
            # [CLI 输出规范 v1] 阶段总结是正文的一部分，用 text 角色色
            # （此前不带颜色 = 终端默认白，和正文不是一个色温）。
            try:
                from . import ui_spec as _Uc
                _one_s = _Uc.style(_one, "text")
            except Exception:
                _one_s = _one
            try:
                from . import ui_spec as _Ub
                _bullet = _Ub.paint(_Ub.glyph("kv"), "accent")
            except Exception:
                _bullet = "-"
            print("   " + _bullet + " " + _one_s)
        if len(_pts) > _MAXP:
            print(f"   {C.DIM}（另有 {len(_pts) - _MAXP} 条要点本阶段略）{C.RESET}")
    # [2026-10-01] 阶段总结用的是正文色，如果不留空行，会和紧随其后的
    # 回复正文糊成一坨（用户反馈「阶段正文和结尾正文在一起了」）。
    print()
    _RPL()._RICH_STATE["think_open"] = False
    _RPL()._RICH_STATE["think_lines"] = 0
    _RPL()._RICH_STATE["think_t0"] = 0
    _RPL()._RICH_STATE["think_buf"] = []


def _rich_tool_head(name, args, cols):
    """富文本工具（styled_output/render/data_table）也打印一行调用卡。"""
    try:
        from . import tool_render as _tr
        _RPL()._TOOL_CALLED += 1
        idx = _RPL()._TOOL_CALLED
        print()
        for ln in _tr.call_lines(name, args, idx=idx,
                                 total=_RPL()._TOOL_TOTAL, cols=cols,
                                 classic=not _ts.claude_style()):
            print(ln)
        _RPL()._TURN_META["tools"] += 1
    except Exception as _e:
        _qnote(_e, "cli/turn_render.py:rich-tool-head")


def _rich_tool_tail(nblocks, cols):
    """富文本块渲染完的收尾行（工具结果事件会被 skip，不能没有反馈）。"""
    try:
        from . import ui_spec as _U
        print("  " + _U.paint(_U.glyph("result"), "ok") + " "
              + _U.paint("已渲染 %d 个块" % int(nblocks), "text.dim"))
        _RPL()._TOOL_DONE += 1

    except Exception as _e:
        _qnote(_e, "cli/turn_render.py:rich-tool-tail")


def _print_event_inner(event, data):
    try:
        _cols = _tw()
    except Exception:
        _cols = 80
    # [2026-10-04 fix] 统一基准：思考/正文行宽与收尾行都用 `_cols - 6`
    # （原来硬压 60 列上限，120 列终端下收尾行比内容行窄 54 列）。
    # 每次进入事件先复位，防止颜色继承。
    sys.stdout.write(_reset_seq())
    data = _norm_event_data(data)

    if event == "thinking":
        return _ev_thinking(data, _cols)

    elif event == "reasoning":
        return _ev_reasoning(data, _cols)

    elif event == "thinking_done":
        return _ev_thinking_done(data, _cols)

    elif event == "step":
        return _ev_step(data, _cols)

    elif event == "content":
        return _ev_content(data, _cols)

    elif event == "tools_planned":
        return _ev_tools_planned(data, _cols)

    elif event == "tool_call":
        return _ev_tool_call(data, _cols)

    elif event == "tool_result":
        return _ev_tool_result(data, _cols)

    elif event == "compact":
        return _ev_compact(data, _cols)

    elif event == "usage":
        return _ev_usage(data, _cols)

    elif event == "note":
        return _ev_note(data, _cols)

    # ── [2026-10-05 补 · P0-2] warning / hotload 此前**没有渲染分支** ──
    # 后端 agent/loop.py 会发 warning（思考闸门触发、步数闸门触发），
    # 而本文件当时没有对应分支 —— 后果是用户当场看不到。
    # 后端为了绕开这点，在 loop.py:357 额外补了一条 note 并留了话：
    #   "前端（cli/turn_render.py）目前没有 warning 的渲染分支，只发 warning
    #    用户当场看不到。这里补一条 note 保证可见；**等前端加上分支后可撤**。"
    # 现在前端分支补上了。注意：后端那条兜底 note 暂时保留（见下方说明），
    # 因为它还带「累计 N 字」的补充信息，而 warning 只带 kind/chars/step。
    elif event == "warning":
        return _ev_warning(data, _cols)

    elif event == "hotload":
        return _ev_hotload(data, _cols)

    elif event == "proactive":
        # [2026-11-03 主动渠道] 过闸门的主动提醒（proactive 行动落点）
        _d = data or {}
        return (C.CYAN + "⚡ " + str(_d.get("title") or "主动提醒") + "："
                + str(_d.get("content") or "")[:300] + C.RESET + "\n")

    elif event == "queue":
        # [2026-11-03] 回合排队提示（routes_chat 并发准入）
        return (C.DIM + "⏳ " + str((data or {}).get("message")
               or "服务繁忙，已排队") + C.RESET + "\n")

    elif event == "error":
        return _ev_error(data, _cols)

    elif event == "budget":
        return _ev_budget(data, _cols)

    elif event == "ask_user":
        return _ev_ask_user(data, _cols)

    elif event == "steer":
        return _ev_steer(data, _cols)

    elif event == "final":
        return _ev_final(data, _cols)

    elif event == "end":
        return _ev_end(data, _cols)


# ── 事件渲染（_print_event_inner 只做分发；每个处理函数只负责一种事件）──
def _norm_event_data(data):
    """防御：data 可能是 JSON 字符串 / 纯文本 / 其他类型，直接 .get() 会抛。"""
    if isinstance(data, str):
        s = data.strip()
        if s[:1] in ("{", "["):
            try:
                import json as _jj
                data = _jj.loads(s)
            except Exception:
                data = {"text": data}
        else:
            data = {"text": data}
    if not isinstance(data, dict):
        if isinstance(data, (list, tuple)):
            data = {"items": list(data)}
        elif data is None:
            data = {}
        else:
            data = {"text": str(data)}
    return data


def _ev_thinking(data, cols):
    """thinking：清掉上一框残留，延迟开框（等第一个内容分片）。"""
    st = _RPL()._RICH_STATE
    st["_rline"] = ""
    # [2026-10-04 fix] 上一轮残留的短行缓冲必须清掉，否则串轮。
    st["think_pend"] = []
    st["think_open"] = True
    st["think_t0"] = time.time()
    st["think_lines"] = 0
    st["think_buf"] = []          # [fix5] 本框思考缓冲（提炼小结用）
    # [v1.1] 上一框如果异常结束在代码围栏里，围栏状态不能串到下一框
    st["think_fence"] = None
    st["think_code_no"] = 0
    st["think_hl_state"] = {}
    st["think_edges"] = 0         # [三次升级] 边框渐变行计数
    # [2026-10-02 改] 不在这里画框：模型没吐思考内容时屏上只剩一对空边框。
    st["think_drawn"] = False


def _ev_reasoning(data, cols):
    """reasoning：逐行折行/短行合并/代码围栏，流式写入思考框。"""
    try:
        _cols = _tw()
    except Exception:
        _cols = 80
    _BW = max(20, _cols - 4)
    _body_w = _BW - 2  # 左右各 1 空格 padding

    chunk = data.get("text", "")
    buf = _RPL()._RICH_STATE.get("_rline", "") + (chunk or "")
    _RPL()._RICH_STATE["_rline"] = ""
    while buf:
        if chr(10) in buf:
            line, buf = buf.split(chr(10), 1)
            is_end = True
        else:
            line, buf = buf, ""
            is_end = False

        st = _RPL()._RICH_STATE
        in_fence = st.get("think_fence") is not None
        is_fence, flang = _code_hl.fence_lang(line)

        # 代码围栏：思考区用迷你代码块（▸ 语言 + 行号 + muted 语法色）。
        if in_fence:
            if is_fence and not flang:
                st["think_fence"] = None
                st["think_code_no"] = 0
                continue
            if not is_end:
                st["_rline"] = line
                break
            _think_code_line(line, _body_w)
            continue
        if is_fence:
            # 围栏前的短行缓冲先吐出来，否则会跑到代码块后面（串序）
            _pend0 = st.pop("think_pend", None) or []
            if _pend0:
                _tb0 = st.setdefault("think_buf", [])
                if len(_tb0) < 200:
                    _tb0.append(_think_join(_pend0).strip())
                _think_text(_think_join(_pend0), _body_w)
            st["think_fence"] = flang or "plain"
            st["think_code_no"] = 0
            st["think_hl_state"] = {}
            _think_code_header(flang or "plain", _body_w)
            continue

        if not is_end:
            st["_rline"] = line
            break
        cur = line.strip()
        if not cur:
            continue

        # 短行合并：两三个字的动作标记攒到接近满宽再画；代码不参与。
        pend = st.setdefault("think_pend", [])
        if _dw(_code_hl.strip_ansi(cur)) < _body_w * 0.6:
            pend.append(cur)
            pw = sum(_dw(_code_hl.strip_ansi(x)) for x in pend) + len(pend) - 1
            if pw < _body_w * 0.85:
                continue
            line2 = _think_join(pend)
            pend.clear()
        elif pend:
            line2 = _think_join(pend + [cur])
            pend.clear()
        else:
            line2 = cur

        _tb = st.setdefault("think_buf", [])
        if len(_tb) < 200:
            _tb.append(line2.strip())
        _think_text(line2, _body_w)


def _ev_thinking_done(data, cols):
    """thinking_done：吐出残留行（围栏内走代码行）并收尾思考框。"""
    try:
        _cols = _tw()
    except Exception:
        _cols = 80
    _BW = max(20, _cols - 4)
    _body_w = _BW - 2
    st = _RPL()._RICH_STATE
    rest = st.get("_rline", "")
    pend = st.pop("think_pend", None) or []
    if pend:
        rest = _think_join(pend + ([rest] if rest.strip() else []))
    if rest.strip():
        if st.get("think_fence") is not None:
            _think_code_line(rest, _body_w)
        else:
            _tb = st.setdefault("think_buf", [])
            if len(_tb) < 200:
                _tb.append(rest.strip())
            _think_text(rest, _body_w)
    st["_rline"] = ""
    _close_think_box()


def _ev_step(data, cols):
    """step：步骤标题（带累计 token/耗时），已出正文后不再打断。"""
    n = data.get("n", 0)
    _RPL()._TURN_META["steps"] = n
    # [2026-09-29] 一旦本回合已开始输出正文，就不再打印「── 步骤 N ──」。
    if n and n > 1 and not _RPL()._TURN_META.get("had_content"):
        elapsed = time.time() - _RPL()._TURN_META["start"] if _RPL()._TURN_META["start"] else 0
        tk = _RPL()._TURN_META["tokens"]
        meta = []
        if tk > 0:
            meta.append(f"{tk/1000:.1f}k tok" if tk >= 1000 else f"{tk} tok")
        if elapsed > 1:
            meta.append(f"{elapsed:.1f}s")
        suffix = f" · {' · '.join(meta)}" if meta else ""
        # [三次升级] 步骤标题改真彩渐变，与思考框边框呼应
        try:
            from .color import gradient_text_stops as _gts
            _head = _gts(f"步骤 {n}{suffix}", "candy")
        except Exception:
            _head = f"{C.PURPLE}步骤 {n}{suffix}{C.RESET}"
        print(f"\n  ── {_head} ──")


def _ev_content(data, cols):
    """content：关思考框 -> 新一轮复位 -> 边流边显示正文。"""
    _W60 = max(20, cols - 6)
    # [三次升级] 关闭思考框时沿用当前渐变行号 + 柔和正文色
    _B = _RPL()._think_edge(int(_RPL()._RICH_STATE.get("think_edges", 0) or 0))
    _T = _RPL()._think_body_color()
    _R = _reset_seq()
    # 思考框若还开着，强制收尾
    if _RPL()._RICH_STATE.get("think_open"):
        rest = re.sub(r"\n{2,}", "\n", _RPL()._RICH_STATE.get("_rline", ""))
        if rest.strip():
            pad = " " * max(0, _W60 - _dw(rest))
            print(_B + "│" + _R + " " + _T + rest + _R + pad + " " + _B + "│" + _R)
        _RPL()._RICH_STATE["_rline"] = ""
        _close_think_box()
    if not _RPL()._RICH_STATE.get("content_started"):
        # 新一轮回答开始：先把上一段正文流收尾（半行/代码块不留到下一段）
        _flush_body_stream()
        _RPL()._RICH_STATE.pop("_body_stream", None)
        # 新一轮回答开始：重置输出守卫状态
        _RPL()._RICH_STATE["content_lines"] = 0
        _RPL()._RICH_STATE["rich_used"] = False
        # [2026-10-04] 新回答开始：清掉上一轮可能残留的正文围栏状态
        _RPL()._RICH_STATE["body_fence"] = None
        _RPL()._RICH_STATE["body_hl_state"] = {}
        _RPL()._RICH_STATE["_answer_text"] = ""
        _RPL()._RICH_STATE["content_started"] = True
    _RPL()._RICH_STATE["streaming"] = True
    txt = data.get("text", "")
    _RPL()._RICH_STATE["_answer_text"] = _RPL()._RICH_STATE.get("_answer_text", "") + txt
    _RPL()._TURN_META["content_chars"] += len(txt)
    _RPL()._TURN_META["had_content"] = True
    # [2026-10-02 实时化] 正文改为边流边显示：按行立刻输出。
    _stream_line(txt)


def _ev_tools_planned(data, cols):
    """tools_planned：重置工具计数并打印「将调用 N 个工具」。"""
    names = data.get("names", [])
    _RPL()._TOOL_TOTAL = len(names)
    _RPL()._TOOL_DONE = 0
    _RPL()._TOOL_CALLED = 0
    if _RPL()._TOOL_TOTAL > 1:
        try:
            from . import tool_render as _tr
            print()
            print(_tr.planned_line(_RPL()._TOOL_TOTAL, cols=_tw()))
        except Exception:
            print(f"\n  {C.GRAY2}将调用 {_RPL()._TOOL_TOTAL} 个工具{C.RESET}")


def _ev_tool_call(data, cols):
    """tool_call：先封口正文段，再分发专用工具或普通调用行。"""
    # 思考框若还开着（纯思考后直接调工具的步骤），先收尾
    _close_think_box()
    # [2026-09-29 四次修复] 工具前这段正文属「中间说明」，封口后另起一段。
    _out_close_text()
    try:
        _out_flush()
    except Exception as _e:
        _qnote(_e, "cli/turn_render.py:1432")
    _RPL()._RICH_STATE["content_started"] = False
    _RPL()._RICH_STATE["_after_tool"] = True
    if _RPL()._RICH_STATE.get("cursor_visible"):
        sys.stdout.write("\b \b")
        sys.stdout.flush()
        _RPL()._RICH_STATE["cursor_visible"] = False
    _RPL()._RICH_STATE["streaming"] = False
    name = data.get("name", "")
    args = data.get("args", {})
    tid = data.get("id", "")

    if _tool_call_special(name, args, cols):
        return

    # 清掉实时行
    if _RPL()._LIVE_TICK["line_on"]:
        print("\r\033[K", end="", flush=True)
        _RPL()._LIVE_TICK["line_on"] = False
    # [CLI 输出规范 v1.1] 调用行统一交给 cli.tool_render。
    _RPL()._TOOL_CALLED += 1
    idx = _RPL()._TOOL_CALLED
    if True:
        try:
            from . import tool_render as _tr
            _classic = not getattr(_ts, "claude_style", lambda: False)()
            print()
            for _ln in _tr.call_lines(
                    name, args, idx=idx, total=_RPL()._TOOL_TOTAL,
                    cols=_tw(), classic=_classic):
                print(_ln)
        except Exception as _e:
            _qnote(_e, "cli/turn_render.py:tool-call")
            _tcol, _tmark, _tlabel = _ts.tool_style(name)
            print(f"\n  {_tcol}{C.BOLD}{_tmark} {name}{C.RESET} "
                  f"{C.GRAY}[{idx}/{_RPL()._TOOL_TOTAL}]{C.RESET}  "
                  f"{_tcol}{_tlabel}{C.RESET}")
            for _ln in _ts.fmt_tool_args(args, _tcol):
                print(_ln)
        _RPL()._TOOL_START[tid] = time.time()
        _RPL()._TURN_META["tools"] += 1


def _tool_call_special(name, args, cols) -> bool:
    """intent / data_table / styled_output / render / emit_plan 的专用渲染。"""
    if name == "intent":
        what = args.get("what", "")
        try:
            from . import tool_render as _tr
            print(_tr.intent_line(what, cols=cols))
        except Exception:
            print(f"  {C.PINK}\u2192 {what}{C.RESET}")
        _RPL()._RICH_STATE["skip_next_result"] = True
        return True

    if name == "data_table":
        # [2026-11-08 修·三界面一致] 结构转换交给工具侧 `dataviz.present`
        # （排序 / 数值格式化 / limit / summary / 字段别名与工具执行同一套），
        # 块顺序由 `blocks_render.data_table_blocks` 统一给出。原先是这里手写
        # 简化转换：format/limit/sort/summary 全丢，同一 args 在 CLI 与 TUI
        # 显示成两张不同的表（实测 CLI "12000"/3 行 vs TUI "11.7K"/2 行）。
        # 转换失败就退回通用工具卡（不静默吞内容）。
        blks = None
        try:
            from .blocks_render import data_table_blocks
            blks = data_table_blocks(args)
        except Exception:                                # noqa: BLE001
            blks = None
        if blks:
            _table_blk = next((b for b in blks if b.get("type") == "table"), {})
            _rich_tool_head("data_table",
                            {"title": blks[0].get("text", "")
                             if blks[0].get("type") == "title" else "",
                             "rows": len(_table_blk.get("rows") or []),
                             "columns": len(_table_blk.get("headers") or [])},
                            cols)
            _out_push_rich(blks)
            _rich_tool_tail(len(blks), cols)
            _RPL()._RICH_STATE["skip_next_result"] = True
            return True

    if name == "styled_output":
        _blocks_in = args.get("blocks", []) or []
        _rich_tool_head("styled_output",
                        {"blocks": "%d 块" % len(_blocks_in)}, cols)
        _out_push_rich(_blocks_in)
        _rich_tool_tail(len(_blocks_in), cols)
        _RPL()._RICH_STATE["rich_used"] = True
        _RPL()._RICH_STATE["skip_next_result"] = True
        return True

    if name == "render":
        # TUI 侧渲染 render 工具（与 styled_output 同链路）
        _rt = str(args.get("type", "") or "").strip().lower()
        _rich_tool_head("render", {"type": _rt or "?"}, cols)
        _blk = _render_to_block(_rt, args.get("data"))
        if _blk is None:
            _out_push_rich([{"type": "warn", "text": f"render 未知类型: {_rt}"}])
        else:
            _out_push_rich([_blk])
        _rich_tool_tail(1, cols)
        _RPL()._RICH_STATE["rich_used"] = True
        _RPL()._RICH_STATE["skip_next_result"] = True
        return True

    if name == "emit_plan":
        _RPL()._render_plan(args)
        _RPL()._RICH_STATE["skip_next_result"] = True
        return True
    return False


def _ev_tool_result(data, cols):
    """tool_result：表格型结果转 rich 表格，其余按普通卡片输出。"""
    if _RPL()._RICH_STATE.get("skip_next_result"):
        _RPL()._RICH_STATE["skip_next_result"] = False
        return
    tid = data.get("id", "")
    t0 = _RPL()._TOOL_START.pop(tid, time.time())
    dt = time.time() - t0
    name = data.get("name", "")
    _RPL()._TOOL_DONE += 1
    # 清掉实时行
    if _RPL()._LIVE_TICK["line_on"]:
        print("\r\033[K", end="", flush=True)
        _RPL()._LIVE_TICK["line_on"] = False
    preview = str(data.get("preview", "")).strip()
    is_err = preview.startswith("[错误]") or preview.startswith("[!!]")
    table_text = ""
    if not is_err and _looks_like_table(preview):
        try:
            table_text = _extract_table(preview) or ""
        except Exception as _e:
            _qnote(_e, "cli/turn_render.py:tool-table")
            table_text = ""
    try:
        from . import tool_render as _tr
        _full = bool(getattr(config, "FULL_TOOL_OUTPUT", False))
        for _ln in _tr.result_lines(
                name, preview, ok=not is_err, elapsed=dt,
                done=_RPL()._TOOL_DONE, total=_RPL()._TOOL_TOTAL,
                cols=_tw(), full=_full,
                files=data.get("files") or [],
                table_text=table_text):
            print(_ln)
    except Exception as _e:
        _qnote(_e, "cli/turn_render.py:tool-result")
        _color = C.RED2 if is_err else C.GREEN2
        print(f"  {_color}x {name}{C.RESET}  {C.GRAY2}{dt:.1f}s{C.RESET}")
        for _ln in preview.split("\n")[:12]:
            print(f"    {C.GRAY3}{_ln}{C.RESET}")
    _RPL()._TURN_META["tools_time"] += dt


def _ev_compact(data, cols):
    """compact：上下文已压缩。"""
    print(f"  {C.GRAY2}· 上下文已压缩{C.RESET}")


def _ev_usage(data, cols):
    """usage：记本轮用量（供收尾 meta 显示）。"""
    _RPL()._LAST_USAGE.update(data)
    _RPL()._TURN_META["tokens"] += data.get("total", 0)


def _ev_note(data, cols):
    """note：普通提示行。"""
    print(f"  {C.ORANGE}· {data.get('text', '')}{C.RESET}")


def _ev_warning(data, cols):
    """warning：警告（kind/step 已含在 text 里就不重复拼）。"""
    _w_txt = str(data.get('text') or data.get('message')
                 or data.get('warning') or '警告')
    _w_kind = data.get('kind') or ''
    _w_step = data.get('step')
    _w_tail = ""
    if _w_kind and str(_w_kind) not in _w_txt:
        _w_tail += f"（{_w_kind}）"
    if _w_step and f"第 {_w_step} 步" not in _w_txt:
        _w_tail += f" 第 {_w_step} 步"
    print(f"  {C.YELLOW}! {_w_txt}{_w_tail}{C.RESET}")


def _ev_hotload(data, cols):
    """hotload：工具热加载结果（变化/失败数）。"""
    _h_txt = data.get('text') or '工具已热加载'
    _h_changed = data.get('changed')
    _h_failed = data.get('failed') or 0
    _h_tail = ""
    if _h_changed:
        _h_tail += f"（变化 {_h_changed} 个"
        if _h_failed:
            _h_tail += f"，失败 {_h_failed} 个"
        _h_tail += "）"
    print(f"  {C.DIM}· 热加载：{_h_txt}{_h_tail}{C.RESET}")


def _ev_error(data, cols):
    """error：一句可照做的提示 + 清工具记录；完整栈只在 XLLY_DEBUG=1 时打。"""
    _err = str(data.get('error') or '')
    print(f"  {C.RED2}x {_err}{C.RESET}")
    # [2026-09-30 修] 不再无条件打调用栈（会把之前的对话顶走）。
    _hint = _err_hint(_err)
    if _hint:
        print(f"  {C.DIM}{_hint}{C.RESET}")
    try:
        _RPL()._TOOL_START.clear()
    except Exception as _e:
        _qnote(_e, "cli/turn_render.py:1701")
    if os.environ.get("XLLY_DEBUG", "") in ("1", "true", "True"):
        try:
            import traceback as _tb
            _tb.print_stack()
        except Exception:
            _qnote(sys.exc_info()[1], "cli/repl:error stack")
            pass


def _ev_budget(data, cols):
    """budget：预算等级提示。"""
    lv = data.get("level", "warn")
    color = C.RED2 if lv == "over" else C.ORANGE
    print(f"  {color}! 预算 {lv}{C.RESET}")


def _ev_ask_user(data, cols):
    """ask_user：渲染问题 + 选项，等用户回数字或自由输入。"""
    q = str((data or {}).get("question", "") or "").strip()
    opts = list((data or {}).get("options") or [])
    allow = bool((data or {}).get("allow_input", True))
    _RPL()._ASK_STATE.update({"active": True, "question": q,
                              "options": opts, "allow_input": allow})
    _status_clear()
    try:
        _ask_cols = os_compat.get_terminal_width()
    except Exception:
        _ask_cols = 80
    print(_ask_box(q, opts, allow, footer=_ibox_info(_ask_cols)))


def _ev_steer(data, cols):
    """steer：插话回显（发送时已本地回显过的去重）。"""
    txt = data.get("text", "")
    if _RPL()._STEER_ECHOED and _RPL()._STEER_ECHOED[0] == txt:
        _RPL()._STEER_ECHOED.pop(0)
    else:
        _status_clear()
        print(_user_box(txt, tag="插话"))


def _ev_final(data, cols):
    """final：收尾输出（正文段落 + 富文本块），保存全文并打 meta。"""
    _RPL()._ASK_STATE["active"] = False   # 回合收尾，提问状态作废
    if _RPL()._RICH_STATE.get("cursor_visible"):
        sys.stdout.write("\b \b")
        sys.stdout.flush()
        _RPL()._RICH_STATE["cursor_visible"] = False
    _RPL()._RICH_STATE["streaming"] = False
    _flush_md()
    # ── 统一输出：本轮所有正文段落 + 富文本块按生成顺序一次性渲染 ──
    _out_close_text()
    try:
        _out_flush()
    except Exception as _e:
        _qnote(_e, "cli/repl:final-flush")
    _RPL()._RICH_STATE["content_started"] = False
    _RPL()._RICH_STATE["content_lines"] = 0
    _RPL()._RICH_STATE["rich_used"] = False
    _RPL()._RICH_STATE["_answer_text"] = ""
    # 保存全文
    from datetime import datetime as _dt2
    # [2026-10-13] 这是**跨回合留存**的那份正文（下一轮 final 才覆盖）。
    _RPL()._LAST_REPLY["text"] = data.get("content", "") or _RPL()._REASONING_BUF
    _RPL()._LAST_REPLY["ts"] = _dt2.now().strftime("%H:%M:%S")
    # 清掉实时行
    if _RPL()._LIVE_TICK["line_on"]:
        print("\r\033[K", end="", flush=True)
        _RPL()._LIVE_TICK["line_on"] = False
    # 打丰富 meta
    _print_turn_meta()


def _ev_end(data, cols):
    """end：记终止状态、清工具残留、兜底吐出未渲染的正文。"""
    # [2026-10-13 补·自续语义] 自续循环靠 stop 判断这一轮是否被打断/截断。
    try:
        _d = data if isinstance(data, dict) else {}
        _stop = str(_d.get("status") or _d.get("reason")
                    or _d.get("stop_reason") or _d.get("stop") or "").strip()
        if _stop:
            _RPL()._TURN_META["stop"] = _stop
        # [2026-11-08 产品策略] 把"为什么暂停"原样带给 goal 引擎，
        # 让 state.reason 能写清停在哪一步、为什么停、可选什么。
        if isinstance(_d.get("decision"), dict) and _d.get("decision"):
            _RPL()._TURN_META["decision"] = dict(_d["decision"])
    except Exception as _e:
        _qnote(_e, "cli/turn_render.py:end-stop")
    if _RPL()._RICH_STATE.get("cursor_visible"):
        sys.stdout.write("\b \b")
        sys.stdout.flush()
        _RPL()._RICH_STATE["cursor_visible"] = False
    _RPL()._RICH_STATE["streaming"] = False
    # [2026-10-02 fix] 收尾清理：中途出错/中断时 tool_call 等不到 tool_result。
    try:
        _RPL()._TOOL_START.clear()
    except Exception as _e:
        _qnote(_e, "cli/turn_render.py:1786")
    try:
        if _RPL()._LIVE_TICK.get("line_on"):
            print("\r\033[K", end="", flush=True)
            _RPL()._LIVE_TICK["line_on"] = False
    except Exception as _e:
        _qnote(_e, "cli/turn_render.py:1792")
    # 兜底：万一 final 没来（异常/中断），队列里攒的正文和块也要吐出来。
    _out_close_text()
    try:
        _out_flush()
    except Exception:
        _qnote(sys.exc_info()[1], "cli/repl:1876")
        pass
    _RPL()._RICH_STATE["content_started"] = False


def _err_hint(err):
    """把常见接口错误翻译成一句能照做的提示。

    [2026-09-30] 加这个是因为一次 400（reasoning_content 必须回传）只打了
    一大坨调用栈，用户看不懂也不知道该做什么。
    """
    e = (err or "").lower()
    if "reasoning_content" in e and "must be passed back" in e:
        return ("思考模式的推理内容必须原样回传。若是升级后首次出现，"
                "用 /reload 重启客户端即可；仍报错请 /doctor 反馈。")
    if "401" in e or "invalid_api_key" in e or "authentication" in e:
        return "key 无效或过期：/setup 选 3 重新填该厂商的 key。"
    if "404" in e or "model not found" in e or "does not exist" in e:
        return ("模型 id 不对或该厂商没有这个模型：/models 看目录，"
                "或用 /models fetch 拉真实列表。")
    if "429" in e or "rate limit" in e:
        return "请求过频或余额不足：稍等重试，或 /setup 换便宜档模型。"
    if "insufficient" in e or "balance" in e or "quota" in e:
        return "余额/额度不足：换厂商或充值。"
    if "timed out" in e or "timeout" in e:
        return "超时：可用 /setup 选 6 预设里的「快速模式」降低等待。"
    if "context" in e and ("length" in e or "too long" in e or "exceed" in e):
        return ("上下文超限：/setup 选 a 调小「上下文预算」或"
                "「工具输出上限」。")
    if "tool_calls" in e and "misformatted" in e:
        return "该模型的工具调用格式不兼容：换一个模型试试。"
    return ""
