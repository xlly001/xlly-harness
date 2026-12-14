# -*- coding: utf-8 -*-
"""命令补全引擎：Tab 补全斜杠命令与文件路径。

[2026-10-05 新增] 为什么需要
--------------------------
审计发现：**全项目没有任何命令补全**（全仓搜 complete/completion/TAB 零命中），
而项目有 **64 个斜杠命令**（`cli/help_text.py` 的 HELP）。用户必须把它们
全背下来 —— 而 Codex / Claude Code / Gemini CLI / Cursor 四家全部都有
命令补全或 `/` 菜单。这是 agent CLI 的标准能力，也是本项目最明显的
交互缺口之一。

设计
----
1. **命令清单单一事实源**：直接从 `cli/help_text.py` 的 `HELP` 解析，
   不另建一份注册表 —— 两份清单必然会漂移（本项目已多次踩过这个坑）。
2. **纯函数**：`complete(line, cursor)` 不碰终端、不碰 readline，
   输入字符串 → 返回候选列表。这样四个入口都能用同一份实现，
   而且可以脱离终端做单元测试。
3. **零第三方依赖**：只用标准库。

四个入口的接入方式不同：
    repl   -> readline.set_completer(...)（readline 可用时）
    fcli   -> 自绘输入层，直接在 RawInput.read_line 里处理 Tab
    wui    -> 自绘输入层，同理
    tui2   -> 同 wui
"""
from __future__ import annotations

import os
import re
from ..quiet import note as _qnote

# 从 HELP 解析命令：行首（允许缩进）的**一个或多个** /xxx 别名
# [2026-10-16 修] 原来只取第一个（`^\s*(/xxx)`），HELP 里 `/r  /reason` 这种
# 别名写法第二个就永远进不了补全；现在整段行首别名一起取，再由 _ALIAS_RE 拆开。
# 名字里允许 `!`：项目里有 `/goal!`（`!` 版本不额外提示、直接开跑），
# 老正则不含 `!` 时它会被截成 `/goal` 而**永远注册不上**。
_CMD_RE = re.compile(r"^\s*((?:/[A-Za-z0-9_!-][A-Za-z0-9_!-]*[ \t]*)+)")
_ALIAS_RE = re.compile(r"/[A-Za-z0-9_!-][A-Za-z0-9_!-]*")

# 补全候选上限：太多会刷屏
MAX_CANDIDATES = 60


class Cand:
    """一个补全候选。"""

    __slots__ = ("text", "desc", "kind")

    def __init__(self, text: str, desc: str = "", kind: str = "cmd"):
        self.text = text          # 补全后插入的文本（不含前导空格）
        self.desc = desc          # 给用户的说明
        self.kind = kind          # cmd / path / session

    def __repr__(self):
        return "Cand(%r)" % (self.text,)

    def __eq__(self, other):
        return isinstance(other, Cand) and self.text == other.text

    def __hash__(self):
        return hash(self.text)


# ══════════════════════════════════════════════════════
# 命令清单（从 HELP 解析，单一事实源）
# ══════════════════════════════════════════════════════
_HELP_CACHE = {"cmds": None, "desc": None}


def load_commands():
    """返回 (命令列表, {命令: 说明})。从 help_text.HELP 解析，结果缓存。

    [2026-10-16 修·CLI 质量] 原来只取**一行里的第一个**命令，而 HELP 的别名是
    写在同一个行首的（`/r  /reason  重看…`、`/q  /quit  退出…`）—— 于是：
      · 第二个别名（`/reason` `/quit`）永远进不了补全/`/help` 清单 → **功能隐形**；
      · 别名还被当成上一个命令的**说明文本**（`/r` 的说明会以 "/reason …" 开头）。
    现在：行首连续的 /xxx 全部登记为命令，说明从**最后一个别名之后**开始取。
    """
    if _HELP_CACHE["cmds"] is not None:
        return _HELP_CACHE["cmds"], _HELP_CACHE["desc"]
    cmds, desc = [], {}
    try:
        from .help_text import HELP
        lines = (HELP or "").splitlines()
        cur = None
        for ln in lines:
            # [2026-10-16 修] HELP 里夹着工程注释行（`# [2026-10-04 补] …`）。
            # 它们既不该被当成命令，也**不该被下面的续行逻辑吸进上一条命令的说明**——
            # 实测会把"……HELP 里漏写了"追加到 /reload 的说明里，用户按 Tab 就看到这句。
            if ln.lstrip().startswith("#"):
                continue
            m = _CMD_RE.match(ln)
            if m:
                names = _ALIAS_RE.findall(m.group(1))
                if not names:
                    continue
                cur = names[0]
                # 说明取自"最后一个别名之后"，别名不会再漏进说明里
                rest = ln[m.end():].strip(" \t-—·:")
                for nm in names:
                    if nm not in desc:
                        cmds.append(nm)
                        desc[nm] = rest
                continue
            # 续行：接到上一个命令的说明里（HELP 里有换行说明的写法）
            if cur and ln.strip() and ln.startswith((" ", "\t")):
                extra = ln.strip()
                if extra and not extra.startswith("/"):
                    desc[cur] = (desc.get(cur, "") + " " + extra).strip()
    except Exception as _e:
        _qnote(_e, "cli/completion.py:89")
    _HELP_CACHE["cmds"] = cmds
    _HELP_CACHE["desc"] = desc
    return cmds, desc


def commands():
    return list(load_commands()[0])


def describe(cmd: str) -> str:
    return load_commands()[1].get(cmd, "")


# ══════════════════════════════════════════════════════
# 补全主逻辑（纯函数）
# ══════════════════════════════════════════════════════
def _common_prefix(items):
    if not items:
        return ""
    s1, s2 = min(items), max(items)
    i = 0
    while i < len(s1) and i < len(s2) and s1[i] == s2[i]:
        i += 1
    return s1[:i]


def complete_commands(word: str, limit: int = MAX_CANDIDATES):
    """补全一个 / 开头的词。前缀匹配优先，再做子串匹配。"""
    if not word.startswith("/"):
        return []
    cmds, desc = load_commands()
    w = word.lower()
    exact = [c for c in cmds if c.lower().startswith(w)]
    if not exact and len(w) > 1:
        # 退一步做"包含"匹配，便于 /cl 找到 /clear /config
        exact = [c for c in cmds if w[1:] and w[1:] in c.lower()]
    return [Cand(c, desc.get(c, "")) for c in exact[:limit]]


def _looks_like_path(word: str) -> bool:
    """判断这个 token 是不是在补文件路径。

    分隔符可能是 `/` 也可能是 os.sep —— Windows 上用户同样会打 `./src`。
    """
    if not word or word.startswith("-"):
        return False
    if word.startswith(("/", "./", "../", "~/")):
        return True
    if "/" in word or os.sep in word:
        return True
    return False


def complete_paths(word: str, cwd: str = "", limit: int = MAX_CANDIDATES):
    """补全文件路径。目录候选末尾补 os.sep。

    [2026-10-05] 注意 `word` 里的分隔符**可能是 `/` 也可能是 os.sep**：
    用户在 Windows 上也常打 `./src` 或 `src/main`。原来的实现只用 os.sep
    判断，导致 `/` 写法落进"没有目录部分"的分支，候选算错位置。
    这里统一：按最后一个分隔符（任一形式）切分。
    """
    if not word:
        return []
    base = cwd or os.getcwd()
    raw = word
    if raw.startswith("~"):
        try:
            raw = os.path.expanduser(raw)
        except Exception as _e:
            _qnote(_e, "cli/completion.py:159")
    # 归一化：把 `/` 换成当前平台分隔符，便于 dirname/basename 正确切分
    norm = raw.replace("/", os.sep) if os.sep != "/" else raw
    if os.path.isabs(norm):
        d = os.path.dirname(norm)
        prefix = os.path.basename(norm)
        search = d or os.sep
    elif os.sep in norm:
        d = os.path.dirname(norm)
        prefix = os.path.basename(norm)
        search = os.path.join(base, d) if d else base
    else:
        prefix, search = norm, base
    try:
        names = sorted(os.listdir(search))
    except Exception:
        return []
    # 返回时用用户原本的分隔符风格，避免补出 `src\` 而用户打的是 `src/`
    use_fwd = ("/" in raw) and (os.sep != "/")
    out = []
    pl = prefix.lower()
    for n in names:
        if pl and not n.lower().startswith(pl):
            continue
        full = os.path.join(search, n)
        text = n
        if os.path.isdir(full):
            text += "/" if use_fwd else os.sep
        out.append(Cand(text, "目录" if os.path.isdir(full) else "", "path"))
        if len(out) >= limit:
            break
    return out


def complete(line: str, cursor: int | None = None, cwd: str = ""):
    """对一行输入做补全。返回 (候选列表, 被替换的起点, 被替换的终点)。

    只补光标所在的最后一个 token。返回的起点/终点用于让调用方替换。
    """
    if line is None:
        line = ""
    if cursor is None:
        cursor = len(line)
    cursor = max(0, min(cursor, len(line)))
    head = line[:cursor]
    # 找当前 token 的起点（空格分隔；但 / 开头的命令整行一个 token）
    start = 0
    for i in range(len(head) - 1, -1, -1):
        if head[i] in (" ", "\t"):
            start = i + 1
            break
    token = head[start:]
    if token.startswith("/") and start == 0:
        cands = complete_commands(token)
    elif token.startswith("/") and " " not in head:
        cands = complete_commands(token)
    elif _looks_like_path(token):
        cands = complete_paths(token, cwd=cwd)
    else:
        cands = []
    return cands, start, cursor


def apply(line: str, cands, start: int, end: int, index: int = 0):
    """把第 index 个候选应用到行上。返回 (新行, 新光标位置)。"""
    if not cands:
        return line, end
    idx = max(0, min(index, len(cands) - 1))
    text = cands[idx].text
    # 目录候选后面留空格方便继续输入；命令补全后加空格
    suffix = "" if text.endswith(os.sep) else " "
    new = line[:start] + text + suffix + line[end:]
    return new, start + len(text) + len(suffix)


def expand_common(line: str, cands, start: int, end: int):
    """多候选时补到公共前缀（Tab 第一次按的常规行为）。

    返回 (新行, 新光标, 是否变化)。
    """
    if len(cands) < 2:
        return line, end, False
    pre = _common_prefix([c.text for c in cands])
    if len(pre) <= len(line[start:end]):
        return line, end, False
    new = line[:start] + pre + line[end:]
    return new, start + len(pre), True


def suggest(word, limit: int = 6):
    """给一个 / 开头的词返回建议命令名（前缀/子串匹配）。"""
    return [c.text for c in complete_commands(word, limit=limit)]


def suggest_line(word: str, limit: int = 6) -> str:
    """输入框下方的一行命令提示；不适用时返回空串。"""
    if not word or not word.startswith("/"):
        return ""
    cands = suggest(word, limit=limit)
    if not cands:
        return ""
    return "匹配：" + "  ".join(cands) + "   (Tab 补全)"


def format_candidates(cands, per_row: int = 4, max_show: int = 40):
    """把候选渲染成多行文本，供自绘输入层打印。"""
    if not cands:
        return []
    rows = []
    width = max((len(c.text) for c in cands), default=0)
    col = max(12, min(28, width + 6))
    line = ""
    for i, c in enumerate(cands[:max_show]):
        cell = c.text.ljust(col)
        line += cell
        if (i + 1) % per_row == 0:
            rows.append(line.rstrip())
            line = ""
    if line.strip():
        rows.append(line.rstrip())
    if len(cands) > max_show:
        rows.append("… 另有 %d 个候选" % (len(cands) - max_show))
    return rows
