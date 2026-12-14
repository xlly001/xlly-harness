"""Markdown → ANSI 转换。让裸 Markdown 也能显示成彩色，不依赖模型遵守规则。

[2026-09-29] 新增软断行：超宽长行在标点处主动断开。
手机上（~45 列）一整段 100+ 字的文本会折成 5-6 行无标点文字墙，
看起来"没有分段、没有换行"。软断行让每行都尽量以标点收尾，
即使模型写出长段，终端里也是"一句一行"的通顺排版。
"""
import re
import unicodedata

ESC = chr(27)
BOLD = ESC + "[1m"
CYAN = ESC + "[36m"
GREEN = ESC + "[32m"
YELLOW = ESC + "[33m"
MAGENTA = ESC + "[35m"
GREY = ESC + "[90m"
RST = ESC + "[0m"


# ── 软断行工具 ──
_STRONG_PUNCT = "。！？；!?;"
# 弱标点：逗号类 + 右引号/右括号（在其后断行更自然）
_WEAK_PUNCT = "，、：,）】」』\""
_ALL_PUNCT = _STRONG_PUNCT + _WEAK_PUNCT

# ── 避头尾（禁则处理）───────────────────────────────────────
# 中文排版的基本规则：有些字符不能出现在行首（避头点），有些不能出现在
# 行尾（避尾点）。缺这层规则时，硬断点一旦落在标点前，标点就被甩到下一行
# 开头；落在词中间，词就被切成两半——用户截图里「替代字体」序/列」那种
# 断法就是这么来的（模型不会把词写断，只有按列宽硬切才会）。
#
# 行首禁则：标点、右括号类不能做一行的第一个字符。
# 注意这里**不含** ASCII 直引号（" '）——它们开闭同形，分不出是哪一个，
# 而开引号出现在行首是合法的（引号本来就该领着内容走，比如「'我不去。'」）。
# 所以歧义引号只放进行尾禁则，不放这里。
_NO_LINE_START = "，。、；：？！）】》」』”’…～,.;:!?)]}>"
# 收尾合并用：行首禁则 + ASCII 直引号。用于判断「剩下这一小截是不是
# 孤立的标点/尾引号」，是就并进上一行（见 _soft_wrap 的收尾分支）。
_TAIL_MERGE = _NO_LINE_START + "\"'"
# 行尾禁则：开引号、开括号类不能做一行的最后一个字符。
# 引号（" '）在中文里开闭同形，分不出是哪一个，所以按两头都禁处理——
# 否则「他说：'我不去。'」会被断成「他说：'」+「我不去。'」，
# 开引号孤零零挂在行尾。
_NO_LINE_END = "（【《「『“‘([{<\"'"
# 断点最多挪动几个字符。允许行略长/略短——语义完整优先于刚好卡住宽度。
# 上限 3 是有意的：连续标点块（如「……！」）不会在这里来回绕圈。
_MAX_SHIFT = 3


def _adjust_cut(rest, cut):
    """把断点挪到合法位置：标点不落行首、开引号不落行尾。

    只在原断点本身违法时才挪，且最多挪 _MAX_SHIFT 个字符。
    挪不动（比如整行都是标点）就原样返回，交给调用方的硬断兜底——
    排版难看总好过在这里死循环。
    """
    n = len(rest)
    if cut <= 0 or cut >= n:
        return cut

    # 行首禁则：rest[cut] 会是下一行的第一个字符，不能是标点。
    # 往**后**挪：把标点吃进当前行（当前行略长一点，但断口干净）。
    moved = 0
    while cut < n and rest[cut] in _NO_LINE_START and moved < _MAX_SHIFT:
        cut += 1
        moved += 1

    # 行尾禁则：rest[cut-1] 是当前行最后一个字符，不能是开引号/开括号。
    # 往**前**挪：把它推给下一行（当前行略短一点）。
    moved = 0
    while cut > 1 and rest[cut - 1] in _NO_LINE_END and moved < _MAX_SHIFT:
        cut -= 1
        moved += 1

    return cut


def _is_break_at(text, j):
    """判断位置 j 是否可作为断点（断在 j 之后）。"""
    ch = text[j]
    if ch in _ALL_PUNCT:
        return True
    # 破折号/省略号：连续时不拆对（等最后一个）
    if ch in "—…":
        return j + 1 >= len(text) or text[j + 1] != ch
    return False


def _cw(ch):
    """显示宽度。"[2026-10-02] 宽度计算收敛：委托 cli.widths 单一事实源。"委托 cli.widths，单一事实源。"""
    from . import widths as _widths
    return _widths.dw(ch)

def _dw(text):
    """显示宽度。"[2026-10-02] 宽度计算收敛：委托 cli.widths 单一事实源。"委托 cli.widths，单一事实源。"""
    from . import widths as _widths
    return _widths.dw(text)

# ── 字素簇边界（[2026-11-10] 折行切点必须落在簇边界上）────────────
# 旧实现按**码点**累加宽度、按码点索引切分。ZWJ 家庭 emoji（👩‍👩‍👧‍👦）会
# 被切成两半：终端把两半各画一次，两行都少列，表格右框线错开一列——用户
# 看到的「表格没渲染」就是这个。这里只补「簇边界」判定，宽度仍只由
# cli.widths.dw 计算，不引入第二套宽度表。
_ZWJ = 0x200D
_VS = (0xFE0E, 0xFE0F)
_KEYCAP = 0x20E3


def _is_ri(o):
    """区域指示符：连续两个组成一面国旗（一个簇）。"""
    return 0x1F1E6 <= o <= 0x1F1FF


def _is_attach(ch):
    """只能附着在前一个基字符之后的码点（不能做一行之首）。"""
    o = ord(ch)
    if o == _ZWJ or o in _VS or o == _KEYCAP:
        return True
    if 0x1F3FB <= o <= 0x1F3FF:          # 肤色修饰符
        return True
    if 0xE0020 <= o <= 0xE007F:          # 标签字符
        return True
    return bool(unicodedata.combining(ch))


def _cluster_end(vis, pos):
    """从 ``pos`` 处的基字符起，返回所在字素簇的结束下标（独占）。"""
    n = len(vis)
    i = pos + 1
    while i < n:
        if ord(vis[i]) == _ZWJ:          # ZWJ 链：连写符 + 后续基字符并入本簇
            i += 1
            if i < n:
                i = _cluster_end(vis, i)
            continue
        if _is_ri(ord(vis[i])) and _is_ri(ord(vis[i - 1])):
            run = 0
            k = i - 1
            while k >= pos and _is_ri(ord(vis[k])):
                run += 1
                k -= 1
            if run % 2 == 1:             # 落单的那个会被本簇配对
                i += 1
                continue
            break
        if _is_attach(vis[i]):
            i += 1
            continue
        break
    return i


def _cluster_floor(vis, start, pos):
    """把切点 ``pos`` 回退到最近的簇边界（不早于 ``start``）。

    切点落进簇内部时宁可把这一簇整体推到下一行，也不劈开它——劈开会让
    两行的可见宽度都变短，表格框线随之错位。若第一个簇本身就宽过切点
    （单簇超宽），只能整簇吃掉，避免「切点=起点」造成空行或死循环。
    """
    n = len(vis)
    if pos <= start:
        return pos
    last = start
    i = start
    while i < n:
        j = _cluster_end(vis, i)
        if j > pos:
            break
        last = j
        i = j
    if last == start:
        return min(_cluster_end(vis, start), n)
    return last


def _avoid_word_break(rest, cut):
    """别把英文单词切成两半。

    [2026-10-01 fix] 之前只防了「标点落行首」，没防「词中断」：
    硬断时直接切在字符索引上，于是 journal 被劈成 j / ournal、
    finish 被劈成 fin / ish，看着像乱码（用户反馈「乱换行」）。

    规则：若切点两侧都是词字符（字母/数字/下划线），就向前退到词首，
    把整个词挪到下一行。若这个词从行首就开始了（整词比行宽还长），
    那就只能原样断——否则会退到 0 造成空行甚至死循环。
    """
    if cut <= 0 or cut >= len(rest):
        return cut

    def _w(ch):
        # 只认 ASCII 词字符。CJK 字在 Python 里 isalnum() 同样为真，但中文
        # 没有词边界，任意两字之间都能断。不排除 CJK 的话，断点会一路退到
        # 上一个标点之后——那就又变成"遇标点就断"了（实测每行只到 72 列，
        # 明明是 80 列的行宽）。
        if ch.isascii() and (ch.isalnum() or ch == "_"):
            return True
        # [2026-10-01] 路径/标识符连接符也算词字符：xlly_harness/cli/md_fix.py
        # 这类长路径此前会被从 '/' 处劈开（用户反馈「长路径被切断」）。
        return ch in "/.-@:~"

    if not (_w(rest[cut - 1]) and _w(rest[cut])):
        return cut                      # 不在词中间，不干预
    j = cut
    # [2026-10-02 按用户要求提高横向利用] 回退上限从 40 收紧到 12。
    # 原来：只要词长不到 40，就整体挪到下一行——于是 tool_context_stats
    # 这类标识符会让上一行留下半行空白，40 列终端下利用率只剩 60%。
    # 现在：只有短词（<=12 字符）才为「保持词完整」让位；更长的词就在
    # 行尾断开——宁可拆一个长标识符，也不浪费一整行右半边。
    limit = max(0, cut - 12)
    while j > limit and _w(rest[j - 1]):
        j -= 1
    if j <= limit:
        return cut                    # 一个词比回退上限还长，硬断算了
    return j if j > 0 else cut


def _mask_ansi(text):
    """把 ANSI 转义序列摘出来，返回 (可见文本, 可见索引->原串索引 映射)。

    折行必须在"可见宽度"上做决策，但切片要落回原串——否则着色后的文本
    会把每个转义字节算成 1 列，整段被判超宽，表现成"标点后必定换行"。
    """
    if ESC not in text:
        return text, None
    vis = []
    idx_map = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == ESC and i + 1 < n and text[i + 1] == "[":
            j = i + 2
            while j < n and not ("@" <= text[j] <= "~"):
                j += 1
            i = j + 1
            continue
        vis.append(ch)
        idx_map.append(i)
        i += 1
    idx_map.append(n)          # 末位哨兵：支持切到串尾
    return "".join(vis), idx_map


def _legal_cut(vis, cut):
    """把断点挪到合法位置：不给下一行留标点，不给上一行留开括号。

    只在原断点违法时挪，且最多挪 _MAX_SHIFT 个字符。挪不动就原样返回，
    交给调用方按宽度硬断——排版难看总好过死循环。
    """
    n = len(vis)
    if cut <= 0 or cut >= n:
        return cut
    moved = 0
    while cut < n and vis[cut] in _NO_LINE_START and moved < _MAX_SHIFT:
        cut += 1
        moved += 1
    moved = 0
    while cut > 1 and vis[cut - 1] in _NO_LINE_END and moved < _MAX_SHIFT:
        cut -= 1
        moved += 1
    return cut


def _wrap_core(text, max_w):
    """核心折行：只在超宽时断，断点取「宽度到点回退到最近合法位置」。"""
    vis, idx_map = _mask_ansi(text)
    if max_w <= 0 or _dw(vis) <= max_w:
        return [text]
    if idx_map is None:
        idx_map = list(range(len(text))) + [len(text)]

    parts = []
    vstart = 0                      # 当前段在可见文本里的起点
    n = len(vis)

    def _orig(vpos):
        return idx_map[vpos]

    while vstart < n:
        tail_vis = vis[vstart:]
        if _dw(tail_vis) <= max_w:
            rest = text[_orig(vstart):]
            # 收尾段：若整段只是个孤立标点/尾引号，且并上去仍不超宽，就并
            if parts and rest and rest[0] in _TAIL_MERGE:
                from_ansi = parts[-1]
                if _dw(_mask_ansi(from_ansi + rest)[0]) <= max_w:
                    parts[-1] = from_ansi + rest
                    break
            parts.append(rest)
            break

        # 累加可见宽度，到临界点就停（含当前簇会让该行超宽，所以切在它之前）。
        # [2026-11-10] 必须**按字素簇**累加：`1️⃣`（1 + VS16 + 键帽）逐码点求和
        # 只得 1 列，而 `widths.dw` 按整簇算 2 列——差值会让这一行比列宽多 1 列，
        # 表格右框线错开。簇宽一律交给 `_dw`，与 dw 的规则同源。
        w = 0
        idx = vstart
        i = vstart
        while i < n:
            j = _cluster_end(vis, i)
            nw = w + _dw(vis[i:j])
            if nw > max_w:
                break
            w = nw
            idx = j
            i = j
        cut = idx - vstart
        if cut <= 0:
            cut = 1                      # 单簇就超宽，至少吃掉一簇防死循环

        cut = _legal_cut(vis, vstart + cut) - vstart
        if cut <= 0:
            cut = 1
        wb = _avoid_word_break(vis[vstart:], cut)
        if 0 < wb < cut:
            cut = wb
        # 切点必须落在字素簇边界：否则 ZWJ emoji / 国旗 / 肤色 emoji 被劈开，
        # 两行可见宽度都少列，表格右框线错开（用户报的「表格没渲染」）。
        cut = _cluster_floor(vis, vstart, vstart + cut) - vstart
        if cut <= 0:
            cut = 1

        parts.append(text[_orig(vstart):_orig(vstart + cut)])
        vstart += cut
    return parts


def _soft_wrap(text, max_w):
    """段内不折行：整段放得下就一行；放不下才按宽度折，折点避开标点。"""
    if chr(10) in text:
        out = []
        for seg in text.split(chr(10)):
            out.extend(_wrap_core(seg, max_w))
        return out
    return _wrap_core(text, max_w)



def _wrap_inline(line, max_w):
    """普通文本行：超宽时软断行，然后逐行做行内 Markdown 转换。"""
    if max_w <= 0 or _dw(line) <= max_w:
        return _inline(line)
    return chr(10).join(_inline(p) for p in _soft_wrap(line, max_w))


def _inline(line: str) -> str:
    """行内 Markdown 替换（**粗体** / *斜体* / `代码`）。"""
    # 反引号代码优先（避免内部 ** 被误伤）
    # [2026-10-01 G] 行内 code 交给 syntax.inline_code：统一用亮青 81，
    # 并按能力降级（TERM=dumb 时原样返回）。原来是固定的 YELLOW。
    from . import syntax as _syn
    line = re.sub(r"`([^`\n]+)`",
                  lambda m: _syn.inline_code(m.group(1)), line)
    # 加粗
    line = re.sub(r"\*\*([^*\n]+)\*\*", lambda m: BOLD + m.group(1) + RST, line)
    # 斜体（避免误伤加粗）
    line = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", lambda m: MAGENTA + m.group(1) + RST, line)
    return line


def _convert_line(line: str, max_w: int = 0) -> str:
    # 代码块标记 ```lang -> 灰
    if line.strip().startswith("```"):
        return GREY + line + RST
    # ## 标题
    m = re.match(r"^(#{1,6})\s+(.*)$", line)
    if m:
        return BOLD + CYAN + _inline(m.group(2)) + RST
    # 无序列表 - / * -> •
    m = re.match(r"^(\s*)[-*]\s+(.*)$", line)
    if m:
        return m.group(1) + "  " + CYAN + "•" + RST + " " + _inline(m.group(2))
    # 有序列表
    m = re.match(r"^(\s*)(\d+)\.\s+(.*)$", line)
    if m:
        return m.group(1) + "  " + CYAN + m.group(2) + "." + RST + " " + _inline(m.group(3))
    # 引用
    m = re.match(r"^(\s*)>\s+(.*)$", line)
    if m:
        return m.group(1) + GREY + "│ " + _inline(m.group(2)) + RST
    # 普通行：只做行内替换；过长则在标点处软断行
    # （表格行、缩进代码行不参与软断行，避免破坏结构）
    st = line.strip()
    if st.startswith("|") or line.startswith("    ") or line.startswith("\t"):
        return _inline(line)
    return _wrap_inline(line, max_w)


def _table_as_kv(rows, max_w=0):
    """窄终端降级：把表格转成「键 : 值」列表，不做挤压变形。

    [2026-10-01 新增] 表格所需总宽超过终端时，硬塞只会得到一列
    省略号。降级成键值对反而能读全。首行当表头，其余行的第 0 列
    当键，后面的列拼成值。
    """
    if not rows:
        return []
    head = rows[0]
    body = rows[1:] or [[]]
    out = []
    for r in body:
        key = r[0] if r else ""
        for k in range(1, max(len(head), len(r))):
            name = head[k] if k < len(head) else "列%d" % k
            val = r[k] if k < len(r) else ""
            line = "  %s · %s : %s" % (key, name, val)
            if max_w and max_w > 0 and _dw(line) > max_w:
                line = _cut_text(line, max_w)
            out.append(line)
    return out


def _cut_text(s, max_w):
    """按显示宽度截断，末尾留省略号（不劈开字素簇）。"""
    acc, cur = [], 0
    i, n = 0, len(s)
    while i < n:
        j = _cluster_end(s, i)          # 整簇取舍：半簇在终端里宽度会算错
        cw = _dw(s[i:j])
        if cur + cw > max(1, max_w - 1):
            break
        acc.append(s[i:j])
        cur += cw
        i = j
    return "".join(acc) + "…"


def _convert_table(lines, max_w: int = 0):
    """识别 | a | b | / |---|---| / | 1 | 2 | 三行一组，转成对齐表格。

    [2026-10-01 重写] 统一布局。旧版边框用 "─┬─".join("─"*(w+2))、
    内容行用 cell + pad + " │ "，两套算术不对称，实测 4 列表格边框 60 列、
    内容 55 列，差 5 列，右边框永远参差。现在边框和内容共用同一个
    每列宽度 (w + 2)，边框字符一律 ASCII 的竖线化写法（Unicode 制表符
    都是 Ambiguous 宽度，不同终端按 1 或 2 列渲染，会再次错位）。
    """
    out = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if (line.strip().startswith("|") and line.strip().endswith("|")
                and i + 1 < len(lines)
                and re.match(r"^\s*\|[\s\-:|]+\|\s*$", lines[i + 1])):
            rows = []
            j = i
            while j < len(lines) and lines[j].strip().startswith("|"):
                cells = [c.strip() for c in lines[j].strip().strip("|").split("|")]
                if not re.match(r"^[\s\-:]+$", "".join(cells)):
                    rows.append(cells)
                j += 1
            if rows:
                ncol = max(len(r) for r in rows)
                widths = [0] * ncol
                for r in rows:
                    for k in range(len(r)):
                        if _dw(r[k]) > widths[k]:
                            widths[k] = _dw(r[k])
                # 单列上限：别让一个超长单元格把整张表撑爆终端
                # [2026-10-01 fix] 用「自然总宽」判断是否放得下：
                #   总宽 = 4 + sum(列宽) + 2*ncol + (ncol-1)
                # 放不下就降级成键值对列表，而不是把每列压到只剩省略号
                # （实测 34 列终端上四列全变成 `改…`，虽然不溢出了但读不了）。
                natural = 4 + sum(widths) + 3 * ncol - 1
                if max_w and max_w > 0 and natural > max_w:
                    out.extend(_table_as_kv(rows, max_w))
                    i = j
                    continue

                def _fit(cell, w):
                    """把单元格裁/补到恰好 w 列显示宽度（整簇取舍，见 _cut_text）。"""
                    if _dw(cell) > w:
                        cell = _cut_text(cell, w)
                    return cell + " " * max(0, w - _dw(cell))

                def _border(left, mid, right):
                    return GREY + "  " + left + mid.join(
                        "─" * (w + 2) for w in widths) + right + RST

                def _row(cells, head=False):
                    body = []
                    for k in range(ncol):
                        cell = cells[k] if k < len(cells) else ""
                        body.append(" " + _fit(cell, widths[k]) + " ")
                    inner = "│".join(body)
                    if head:
                        inner = BOLD + CYAN + inner + RST
                    return "  │" + inner + "│"

                out.append(_border("┌", "┬", "┐"))
                out.append(_row(rows[0], head=True))
                out.append(_border("├", "┼", "┤"))
                for r in rows[1:]:
                    out.append(_row(r))
                out.append(_border("└", "┴", "┘"))
            i = j
        else:
            out.append(_convert_line(line, max_w))
            i += 1
    return out



def fix(text: str, max_w: int = 0) -> str:
    if not text:
        return text
    # [2026-10-01 撤销] 这里曾经在入口调 highlight.paint() 给正文着色，
    # 结果**把折行搞坏了**：_dw() 是逐字符量宽度的，而 paint 插进来的
    # ANSI 转义序列（\x1b[38;5;81m 这种）每个字节都被算成 1 列，
    # 一句没几个字就"超宽"，于是被判超宽 → 在标点处强行断行，
    # 表现成「标点符号后必定换行」（用户反馈看得很累）。
    # 折行必须拿到纯文本，着色要放在折行**之后**、且需要一套能跳过
    # ANSI 的切分算法（当前 _soft_wrap 按字符索引切片，也扛不住转义序列）。
    # 所以先撤掉，等有安全的着色接入点再说。
    lines = text.split(chr(10))
    return chr(10).join(_convert_table(lines, max_w))
