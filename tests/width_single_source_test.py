#!/usr/bin/env python3
"""宽度单事实源 · 常驻断言（L04）。

为什么要有这条测试
------------------
库里曾**同时**存在两套字素簇宽度规则：

  · 一处对簇内所有非零宽字符取 ``max()``（旧 composer）；
  · 一处声明「簇内宽度由**首个基字符**决定」（``cli/widths.py``）。

两者在「ASCII 基字符 + 宽字符尾巴」这类簇上给出不同答案
（``a\\u200d中``：max 派 = 2，首基字符派 = 1）。分歧的后果不是数字难看，
而是**光标落位与实际渲染列宽错开一格**——下拉、退格、行尾裁剪全部跟着错。
现在已收敛到 ``widths.dw``，但收敛本身没有护栏：下一次复制粘贴一个
``east_asian_width`` 判断，第二个事实源就无声无息地长回来了。

三层断言
--------
第一层（静态 · ast）
    扫描整个 ``cli/``：除 ``xlly_harness/cli/widths.py`` 外，任何文件都不得
    直接调用 ``unicodedata.east_asian_width`` / ``wcwidth`` / ``wcswidth``，
    不得自建「宽字符集合」（``("W","F")`` / ``{"W","F"}``），不得用
    ``ord(c) > 0x2E80`` 这类 CJK 区间土办法判宽，也**不得把宽度写成常量**——
    扁平表 ``{"→": 1, ...}`` 与成对登记 ``{"glyph": "→", "width": 1}`` 都点名
    （后者是 ``cli/tui_tool_badge.py`` 的真实形态，一个 EAW 调用都没有，
    上一版守卫完全看不见它）。命中即失败并**点名文件:行号**。
    白名单上限硬编码为 **0**（`WHITELIST_MAX`）：不预留额度——预留的额度就是
    没人认领的通行证。谁真需要豁免，由他改这个常量并在条目里写明理由。
    白名单只豁免它写明的命中类别，不是整份文件免检。
    覆盖率下限**写死**（cli 220 / 全包 800）并打印「实测 / 下限」：它守的是
    「树被删小」——删掉一半文件后 rglob 全量也跟着变小，恒等式（下条）发现不了。
    扫描面本身则由**精确恒等式**守：``scanned + 不可解析 + 跳过 == rglob 全量``，
    且扫描根必须是声明的那个、跳过集合必须与声明精确相等。不做比例余量：
    「下限 ≥ 实测 × 0.9」这类余量既允许扫描面被悄悄改窄（换 root / 加 skip /
    少 walk 一层），也会在树上正常长大时逼人抬数字——两头都不是门禁该管的事。
    解析失败的文件**只排除自己**，其余照扫：输出里打「跳过 N 个不可解析文件
    （名单）」，N>0 判红。红的指向具体文件，而不是「整份扫描器不可用」。
    另有一份**全包存量登记**（``LEGACY``）：CLI 之外的旧实现按「只许变少、
    不许新增」处理，新增文件或同一文件命中行数上涨即判红。登记表的**目标
    是 0**——它是债务清单不是豁免清单；每项必须标注三类阻塞原因之一
    （BOUNDARY 边界 / DESIGN 刻意保留 / TODO 没人做），单位是命中行数。

第二层（动态 · 语料）
    纯 ASCII / CJK / 零宽组合 / VS15 / VS16 / 键帽 / 标签序列 / ZWJ 家庭 /
    ZWJ 职业 / 区域指示符国旗 / ASCII 基 + 宽字符尾 / 分解谚文，逐项断言：
      · ``dw(x)`` == 期望值；
      · ``dw(x)`` == 逐簇 ``dw`` 之和（这条才是「同构」的实质）；
      · 每个簇的宽度都落在 0/1/2。
    每条都打印实测值与**旧实现的值**（回归注释），差值方向一眼可见。

第三层（负向对照 · 防恒绿）
    在测试内部用字符串造一个假的重复实现写进临时目录，验证第一层**抓得到**；
    再放一个「注释/文档字符串里提到 east_asian_width 但实现是干净的」文件，
    验证扫描器不会因为注释误报。抓不到或全报，都说明扫描逻辑坏了。

已知局限（诚实登记，勿当成「已覆盖」）
--------------------------------------
  · ast 只能看见**语法层**：``getattr(unicodedata, "east_asian_width")``、
    经 ctypes / 字符串拼装 / 间接分派拿到宽度的写法看不见。
  · 宽字符集合只认 ``("W","F")`` 与 ``{"W","F"}`` 两种字面形态；
    ``"WF"`` 字符串仅在赋值目标名含 ``wide`` 时判红。
  · 区间土办法只认 ``ord()`` 与 ``0x2E80`` / ``0x4E00`` 的比较：
    这两条正是 ``widths.py`` 文档里点名的历史写法，收紧范围以压低误报。
  · 常量宽度表启发式只扫 ``cli/``（owner 裁决的射程）：``core`` / ``tools``
    等处的图标表不在其内，全包扫描仍只守 EAW / 自建宽表。
  · 常量表只认 **dict 字面量里的两种值形态**。**已知抓不到的形态**（完整清单
    与「为什么接受」写在 ``CONST_TABLE_UNSEEN``，并由负向对照证明它们确实
    抓不到——不是许愿「都抓得到」）：
      ``{"→": ("→", 1, "color")}`` 元组内含 int、
      ``WIDTHS = ("→", 1)`` 元组常量、
      ``[(name, 1) for name in ...]`` 推导式、
      ``{**base, "→": 1}`` 字典展开、
      ``d["→"] = 1`` 逐项赋值 / ``d.update(...)``、
      从外部数据文件读进来的宽度。
  · 分解谚文（conjoining jamo）的宽度**各终端本来就不一致**，纯标准库层
    归一不了；本测试只锁「与 ``widths`` 现实现一致」，不宣称该值在终端上
    正确。写成「有意口径」会让人以为测过且没问题——那是最坏的结果。

有意设计（勿当缺陷修）
----------------------
``widths.py`` 把 APC / OSC / DCS 转义序列按**零宽**处理，这是**有意设计**，不是 bug。
图形协议（Kitty / iTerm2 / Sixel）的位图恰好封装在这类序列里：它的宽度取决于图片
像素数与终端 cell 尺寸，与字符列无关。若按真实列宽计，一张图会被算成上百列，
裁剪、折行、命中矩形全部错位；按零宽处理才能保证「无论终端贴不贴图，帧列宽一致」。
代价是位图序列**不能进帧**（无法按行裁切）：帧内图形统一走半块字符（见 ``cli/gfx``），
协议级只作能力标记，留给不拼帧的全屏视图。改这条之前先读
``cli/gfx/capability.py`` 模块文档「为什么协议级也只输出半块」。

时长预算（快组 10s 上限）
------------------------
当前 73 项实测 5.8~6.4s（并行线满载时见过 9.0s），离 ``run_quick.py`` 快组的
10s 上限只剩 1~4s——**已经不能再往里堆语料了**。
后续再加语料**若超 10s，必须拆成两组**：快组只留 ast 扫描（静态、与文件数
线性），慢组放 24 语料 × 12 族（动态）。**不许把整份文件挪出快组**——
那等于让「写代码时顺手复制一个 east_asian_width」重新变成没人拦的事。

用法
----
    cd xlly-harness && python tests/width_single_source_test.py

退出码 0 = 全绿；1 = 有断言失败（逐条打印文件:行号或实测值）。
"""
from __future__ import annotations

import ast
import os
import pathlib
import sys
import tempfile
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

PKG = os.path.join(ROOT, "xlly_harness")
CLI = os.path.join(PKG, "cli")
#: 唯一允许计算显示宽度的文件（相对 ROOT，统一用 / 分隔）。
SOURCE = "xlly_harness/cli/widths.py"

#: cli/ 白名单：只允许「测试文件自身」或「注释里写明理由 + issue 记录」的极少数项。
#: 结构：rel -> (理由, issue 记录, 允许命中的特征子串)。**空的才是健康状态。**
#: 白名单只豁免它**写明的那一类命中**，不是整份文件免检——否则往白名单文件里
#: 加一个 east_asian_width 调用也会被一起放过，白名单就成了后门。
#: 2026-11-10 记录：本清单曾登记 cli/tui_tool_badge.py（12 字形 -> 常量 1），
#: 核对时该文件已自行改为 ``width_of()`` 现算 ``dw(glyph)``，故条目删除、
#: 白名单回到 0 项——豁免不是拿到就永久持有的。
WHITELIST: dict[str, tuple[str, str, tuple[str, ...]]] = {}

#: 白名单上限：**0**。不预留额度——预留的额度就是没人认领的通行证，
#: 半年后自然有人往坑里跳。谁真需要豁免，由他改这个常量并写明理由。
WHITELIST_MAX = 0

#: 存量清单的单位：值是**命中行数**（``文件:行号`` 去重后的行数），不是文件数、
#: 也不是调用点数。命中行数 = 7 时它不是 7 个文件；把 7 当成文件数是最容易犯的误读，
#: 所以单位单独成常量，而不是写在注释里等人去猜。
LEGACY_UNIT = "命中行数（文件:行号 去重）"

#: 终极目标：0。没有目标值的存量清单会永久存在——因为没人为「5→0」负责。
#: 这份清单是**债务**，不是豁免：每次判红/判绿都打印「当前 / 目标」。
LEGACY_TARGET = 0

#: 阻塞原因只许三类，混在一起等于没分类（三类对应三种处理动作）：
#:   BOUNDARY —— 别人文件的**边界**问题：该层 import ``cli.widths`` 属反向依赖，
#:               需 layering owner 决定「基准下移」还是「登记白名单」；
#:   DESIGN   —— **刻意保留**的独立实现：有明确不同的口径，且写明为什么不能合并；
#:   TODO     —— **单纯没人做**：无结构阻塞，可直接委托 ``widths.dw``。
#:
#: 为什么 DESIGN 现在是 0：我没找到任何一处写着「口径不同、故不合并」的证据，
#: 所以不填这一类——把没人做的事说成「刻意保留」，就等于替它关掉了后续追问。
#: 这句话留着是为了防下一个人凭直觉把某条改判成 DESIGN：要判 DESIGN，
#: 必须先改代码或注释，拿出「口径不同」的证据，否则只能留在 BOUNDARY / TODO。
LEGACY_KINDS = ("BOUNDARY", "DESIGN", "TODO")

#: 全包存量登记：rel -> (命中行数, 阻塞类别, 阻塞原因)。
#: 口径是「只许变少、不许新增」：删掉不判红（其它线正在清理），
#: 新增文件或命中行数上涨判红。每次判红都打印文件:行号，不接受只报整数。
#: 逐条理由都是读码 + 实测得出的，不是按同类文件外推的（外推会造出假判据）。
LEGACY = {
    "xlly_harness/core/handoff_context.py": (
        2, "BOUNDARY",
        "窄屏纯文本渲染（Termux 无网）；core→cli 属反向依赖，"
        "须 layering 白名单同意（现有先例仅 core/superagent_runtime.py:1438）"),
    "xlly_harness/safety/impact.py": (
        1, "BOUNDARY",
        "安全影响报告的 _wrap 折行；safety→cli 同样是反向依赖，处理方式同上"),
    "xlly_harness/render/graphics/canvas.py": (
        1, "BOUNDARY",
        "字符画布格宽 char_width；render→cli 反向依赖，需随画布口径一并决策"),
    "xlly_harness/render/graphics/export.py": (
        1, "BOUNDARY",
        "SVG 导出 _is_wide（只判 W/F，不求宽度和）；与 canvas 同层，宜一并迁移"),
    "xlly_harness/tools/extra_dataset.py": (
        1, "TODO",
        "工具输出补列 _display_width/_pad；tools→cli 已有 4 处先例"
        "（dataviz/media_picker/render_tool/styled），无结构阻塞，可委托 widths.dw"),
    # 2026-11-10 已删除 xlly_harness/utils/width.py（零引用整份重复实现），
    # 因此这里不再登记它：债务是删掉的，不是挂在清单上等的。
}

#: 覆盖率下限：零文件的扫描器永远返回「无越界」，那是常量不是守卫。
#: **写死，不许自动跟随实测值**。它现在只守一件事：**树被删小**——文件被删掉
#: 一半时 rglob 全量同步变小，``scanned + 不可解析 + 跳过 == 全量`` 的恒等式
#: 仍然成立，只有下限能判红。扫描面是否被改窄由恒等式直接守（换 root / 加 skip /
#: 少 walk 一层都会当场红），不再用「实测 × 0.9」的比例余量。
#:
#: **定位（勿误读，勿拿它算「覆盖率低了多少」）**：``MIN_CLI_FILES`` / ``MIN_PKG_FILES``
#: 现在**只防「扫描面缩水」**（树被删小），**不证明覆盖率**。一个文件只要没被
#: 删掉、没被 skip、没解析失败，就已被恒等式计入；下限与「实际覆盖了多少行、
#: 多少分支」无关。看到「实测 846 / 下限 800」不要推「还差 46 个才够覆盖率」——
#: 那 46 个差额没有任何含义，覆盖率由别处的行/分支统计负责。
#:
#: 2026-11-10 的抬升（220 / 800）：这是在**旧下限 200 / 750 已经判红**的情况下
#: 写下的，不是「把红改绿」。写下时的真实读数（提交 6776d351 的树，scanned 已
#: 扣除 widths.py 自身）：
#:   · cli 224（目录内 .py 文件 225）：200 < 224 × 0.9 = 201.6 —— 旧下限当场红；
#:   · 全包 841（包内 .py 文件 842）：750 < 841 × 0.9 = 756.9 —— 旧下限当场红。
#: 红在抬升之前就存在，抬升只是按当时的规则执行。但当时注释里写的
#: 「实测过 222 就提到 220」「实测过 790 就提到 800」取自同一提交内**更早 3 秒**
#: 的读数，与抬升时的 224 / 841 不是同一次测量——这两个「复核点」是错的，
#: 已撤下；抬升依据只有上面两个当场读数。
#: 保留 220 / 800 的理由：它们是当时的保守下限（220 ≤ 224、800 ≤ 841），
#: 不随实测值自动上浮。此后树继续长大也不再逼人抬数字——扫描面由恒等式守，
#: 下限只管「树别被删小」。（不写「当前实测是多少」：并行线增删文件会让它漂移，
#: 读数只以运行时的「实测 / 下限」打印为准。）
MIN_CLI_FILES = 220
MIN_PKG_FILES = 800

#: CJK 区间土办法的边界常量（见模块 docstring 的局限说明）。
WIDE_BOUNDARY = (0x2E80, 0x4E00)

#: 常量宽度表的判定阈值：一张「非 ASCII 单字符 -> int」的扁平 dict，条目数 ≥ 6 才点名。
#: 取 6 是为了压噪声（1~2 个字形的小映射可能只是别名表）；cli/ 实测 0 处。
#: 噪声实测（2026-11-10）：若把该启发式开到全包，会命中 1 处误报——
#: ``scheduler/nlp.py:17`` 的中文数字表 ``{"零": 0, "一": 1, ...}``（13 项）。
#: 它是数字映射不是显示宽度，所以本启发式**只对 cli/ 生效**（见 _scan 的 check_tables）。
CONST_TABLE_MIN = 6

#: 常量宽度表启发式**已知抓不到**的形态。写成清单是为了不让「有启发式」变成
#: 「已覆盖」的错觉；每一形态都给「为什么接受」，并且负向对照里会**证明它们
#: 确实抓不到**（文件 ``_FAKE_UNSEEN``）——检测器的能力边界要能被跑出来，
#: 不能只在文档里许愿。
#:   form                         why_accepted
CONST_TABLE_UNSEEN = (
    ('{"→": ("→", 1, "color")}',
     "值是元组不是 int 字面量；要抓必须做类型推断，误报比收益高。"
     "真实仓库当前 0 处，且真出现时读代码的人一眼能看见"),
    ('WIDTHS = ("→", 1)',
     "模块级元组/序列常量，不经过 visit_Dict；它也像坐标表/版本元组，"
     "静态无法与它们区分"),
    ('[(name, 1) for name in ...]',
     "推导式（ListComp）：宽度值来自循环变量，字面量位置没有一个可核对的 int；"
     "按「出现即人工评审」处理"),
    ('{**base, "→": 1}',
     "``node.keys`` 里有 None（``**`` 展开），键集静态不可知；"
     "本启发式跳过展开项后只剩 1 项，达不到扁平阈值"),
    ('d["→"] = 1 / d.update(...)',
     "逐项赋值与 update 是语句不是 dict 字面量，ast 层没有「表」可认；"
     "要抓得做数据流分析，成本远超本守卫"),
    ("从外部数据文件读入的宽度",
     "宽度不在源码里，ast 根本看不见；退路是调用方自测断言 "
     "``width_of(g) == widths.dw(g)``"),
)


def _is_glyph(node) -> bool:
    """单个非 ASCII 字符的字面量——字形键。"""
    return (isinstance(node, ast.Constant) and isinstance(node.value, str)
            and len(node.value) == 1 and ord(node.value) > 127)


def _is_int_literal(node) -> bool:
    """裸 int 字面量（bool 是 int 子类，必须排除，否则 True/False 也算宽度）。"""
    return (isinstance(node, ast.Constant)
            and isinstance(node.value, int) and not isinstance(node.value, bool))

fails: list[str] = []


def check(name: str, cond: bool, extra: str = "") -> bool:
    print("  %-46s %s %s" % (name, "[ok]" if cond else "[!!]", extra))
    if not cond:
        fails.append(name)
    return bool(cond)


# ═══════════════════════════════════════════════════════
# 第一层：ast 扫描
# ═══════════════════════════════════════════════════════
def _dotted(node) -> str:
    """把 ``a.b.c`` / ``ord`` / ``f()`` 还原成可比较的点号串。"""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value)
        return (base + "." + node.attr) if base else node.attr
    if isinstance(node, ast.Call):
        return _dotted(node.func) + "()"
    return ""


def _mentions_ord(node) -> bool:
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call) and _dotted(sub.func).endswith("ord"):
            return True
    return False


class _WidthScan(ast.NodeVisitor):
    """按语法节点找「第二个宽度事实源」。注释与字符串天然不可见——这是 ast 的优点。"""

    def __init__(self, rel: str, check_tables: bool = True):
        self.rel = rel
        self.check_tables = check_tables
        self.hits: list[tuple[str, int, str]] = []
        self._seen: set[tuple[int, str]] = set()

    def _hit(self, node, why: str) -> None:
        key = (getattr(node, "lineno", 0), why)
        if key in self._seen:
            return
        self._seen.add(key)
        self.hits.append((self.rel, key[0], why))

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr in ("east_asian_width", "wcwidth", "wcswidth"):
            self._hit(node, "直接调用 %s（宽度只允许 %s 提供）" % (node.attr, SOURCE))
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        if node.id in ("east_asian_width", "wcwidth", "wcswidth"):
            self._hit(node, "引用 %s" % node.id)
        self.generic_visit(node)

    def _check_table(self, targets, value, node) -> None:
        """自建宽字符集合：("W","F") / {"W","F"} / 目标名含 wide 的 "WF"。"""
        if isinstance(value, (ast.Tuple, ast.List, ast.Set)):
            vals = [e.value for e in value.elts if isinstance(e, ast.Constant)]
            if len(vals) >= 2 and set(vals) == {"W", "F"}:
                self._hit(node, "自建宽字符集合 %r" % (vals,))
        elif isinstance(value, ast.Constant) and value.value == "WF":
            names = [_dotted(t) for t in targets]
            if any("wide" in n.lower() for n in names):
                self._hit(node, '自建宽字符集合 "WF"')

    def visit_Assign(self, node: ast.Assign) -> None:
        self._check_table(node.targets, node.value, node)
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if node.value is not None:
            self._check_table([node.target], node.value, node)
        self.generic_visit(node)

    def visit_Compare(self, node: ast.Compare) -> None:
        # ord(c) 与 CJK 宽块边界比较 = 土办法宽度表（widths.py 文档点名的旧写法）
        if _mentions_ord(node):
            for sub in ast.walk(node):
                if isinstance(sub, ast.Constant) and sub.value in WIDE_BOUNDARY:
                    self._hit(node, "ord() 比 %#x 判宽（土办法）" % sub.value)
                    break
        self.generic_visit(node)

    def visit_Dict(self, node: ast.Dict) -> None:
        """常量宽度表：**自己不算，直接把宽度写成字面量**——上一版守卫够不到的洞。

        两种形态：
          · 扁平表 ``{"→": 1, "←": 1, ...}``（≥ CONST_TABLE_MIN 项才点名，压噪声）；
          · 成对登记 ``{"glyph": "→", "width": 1, ...}``——本仓库真实存在的那一种
            （``cli/tui_tool_badge.py`` 的 FAMILIES）。它一个字典只有 3 个键，
            按扁平阈值永远抓不到，所以必须单独认。
        """
        if self.check_tables:
            pairs = list(zip(node.keys, node.values))
            flat = sum(1 for k, v in pairs
                       if k is not None and _is_glyph(k) and _is_int_literal(v))
            if flat >= CONST_TABLE_MIN:
                self._hit(node, "常量宽度表（字形->数字 %d 项）：无 EAW 调用也算宽度事实源"
                          % flat)
            keys = {k.value for k in node.keys if isinstance(k, ast.Constant)}
            if "glyph" in keys and "width" in keys:
                glyph = next((v for k, v in pairs
                              if isinstance(k, ast.Constant) and k.value == "glyph"), None)
                width = next((v for k, v in pairs
                              if isinstance(k, ast.Constant) and k.value == "width"), None)
                if glyph is not None and width is not None \
                        and _is_glyph(glyph) and _is_int_literal(width):
                    self._hit(node, "常量宽度表（glyph+width 成对）：字形宽度写成字面量，"
                                    "绕过 EAW 检测")
        self.generic_visit(node)


def _scan(root: str, base: str = ROOT, skip=(),
          check_tables: bool = True
          ) -> tuple[list[tuple[str, int, str]], int, list[tuple[str, int]],
                     list[str]]:
    """递归 ast 扫描；返回 ``(hits, 实际扫描文件数, 不可解析文件, 被跳过文件)``。

    ``rel`` 用 / 分隔。第四个返回值只装**真实存在且被 skip 掉**的文件——
    覆盖率恒等式需要它：``scanned + 不可解析 + 跳过 == rglob 全量``。

    ``check_tables=False`` 只关「常量宽度表」这一条：按 owner 裁决，该启发式的
    射程限定在 ``cli/``（渲染面），全包扫描只守 EAW/自建宽表，避免把各处
    图标表全拉进来污染存量登记。

    解析失败的文件**只排除自己**，继续扫其余：一个被别人半写入的文件不该让
    整份扫描变成「不可用」。不可解析清单单独返回、由调用方判红并打印名单——
    这样红的指向具体文件，而不是「扫描器坏了」。
    """
    hits: list[tuple[str, int, str]] = []
    unparsed: list[tuple[str, int]] = []
    skipped: list[str] = []
    scanned = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d != "__pycache__")
        for fn in sorted(filenames):
            if not fn.endswith(".py"):
                continue
            path = os.path.join(dirpath, fn)
            rel = os.path.relpath(path, base).replace(os.sep, "/")
            if rel in skip:
                skipped.append(rel)
                continue
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    tree = ast.parse(f.read(), filename=path)
            except SyntaxError as exc:
                # 只排除自己：不中断扫描，也不混进 hits（否则会被当成宽度越界）
                unparsed.append((rel, exc.lineno or 0))
                continue
            scanned += 1
            visitor = _WidthScan(rel, check_tables=check_tables)
            visitor.visit(tree)
            hits.extend(visitor.hits)
    return hits, scanned, unparsed, skipped


def _all_rel(root: str, base: str) -> list[str]:
    """``root`` 下所有 ``.py`` 的真实清单（相对 ``base``，/ 分隔，跳过 __pycache__）。

    这是恒等式的**分母**：不用 ``os.walk``，换一套 API 独立数一遍，
    两边对不上就说明扫描面被改窄（或 walk 逻辑被改坏）。
    """
    out = []
    for p in pathlib.Path(root).rglob("*.py"):
        if "__pycache__" in p.parts:
            continue
        out.append(os.path.relpath(str(p), base).replace(os.sep, "/"))
    return out


def _coverage_problem(root: str, expect_root: str, base: str,
                      expect_skip, scanned: int,
                      unparsed, skipped) -> tuple[bool, str]:
    """扫描面**精确恒等式**：``scanned + 不可解析 + 跳过 == rglob 全量``。

    返回 ``(是否通过, 说明)``。三条判据缺一不可：
      · 扫描根必须仍是 ``expect_root``——换 root 等于换了被守卫的对象；
      · 实际跳过集合必须与声明**精确相等**——多一个 skip 会让等式两边一起
        变小，从而「自平衡」；
      · 三项之和必须与 rglob 全量逐一对上——少 walk 一层、少扫一个目录，
        差额当场暴露。

    与「实测 × 0.9」的比例余量相比，这条不奖励绝对数量，只要求「声明覆盖的
    面被完整走过」：树正常长大时它不会红，扫描面被改窄时它一定红。
    """
    if os.path.realpath(root) != os.path.realpath(expect_root):
        return False, "扫描根被替换：%r != 声明 %r" % (root, expect_root)
    all_rel = _all_rel(root, base)
    actual_skip = sorted(skipped)
    want_skip = sorted(expect_skip)
    if actual_skip != want_skip:
        return False, ("跳过集合不符：实际 %s / 声明 %s（多出的 skip 会让恒等式自平衡）"
                       % (actual_skip, want_skip))
    if scanned + len(unparsed) + len(actual_skip) != len(all_rel):
        return False, ("恒等式不成立：scanned %d + 不可解析 %d + 跳过 %d = %d，"
                       "rglob 全量 %d（差额 %+d）"
                       % (scanned, len(unparsed), len(actual_skip),
                          scanned + len(unparsed) + len(actual_skip),
                          len(all_rel), len(all_rel) - scanned
                          - len(unparsed) - len(actual_skip)))
    return True, ("scanned %d + 不可解析 %d + 跳过 %d == rglob %d"
                  % (scanned, len(unparsed), len(actual_skip), len(all_rel)))


def _unparsed_check(scope: str, unparsed: list[tuple[str, int]]) -> None:
    """解析失败清单：打印「跳过 N 个（名单）」并判红（N>0）。"""
    if unparsed:
        print("  [--] 跳过 %d 个不可解析文件：%s"
              % (len(unparsed), ["%s:%d" % u for u in unparsed[:8]]))
    check("%s无不可解析文件（跳过 %d 个）" % (scope, len(unparsed)), not unparsed,
          "" if not unparsed else
          "名单：%s" % ["%s:%d" % u for u in unparsed])


def _split_whitelisted(hits, whitelist):
    """按「命中类别」而不是「文件」豁免；返回 ``(判红命中, 被豁免命中)``。

    单独成函数是为了能在负向对照里用合成数据打它：白名单一旦退化成
    「整份文件免检」，第二种命中就会被一起放过——那是后门，不是豁免。
    """
    kept, exempt = [], []
    for hit in hits:
        entry = whitelist.get(hit[0])
        if entry and any(pat in hit[2] for pat in entry[2]):
            exempt.append(hit)
        else:
            kept.append(hit)
    return kept, exempt


def t_cli_single_source() -> None:
    """cli/ 严格单源：只有 widths.py 可以碰宽字符属性、也不许把宽度写成字面量。"""
    hits, scanned, unparsed, skipped = _scan(CLI, skip=(SOURCE,))
    # 定位写死在断言旁，勿把它读成覆盖率：本条**只防扫描面缩水**（树被删小），
    # **不证明覆盖率**。扫描面完整性由下一条恒等式守；覆盖率不在这份文件里。
    check("cli/ 扫描覆盖率（实测 / 下限）", scanned >= MIN_CLI_FILES,
          "%d / %d" % (scanned, MIN_CLI_FILES))
    # 第二条：扫描面必须被完整走过。恒等式（而不是比例余量）——换 root、
    # 加 skip、少 walk 一层都会当场判红，且不会因为树正常长大而逼人抬数字。
    ok, why = _coverage_problem(CLI, CLI, ROOT, (SOURCE,), scanned, unparsed, skipped)
    check("cli/ 扫描面精确恒等式（scanned+不可解析+跳过 == rglob 全量）", ok, why)
    # 解析失败只排除自己：扫描继续，红因指向具体文件而不是「扫描器不可用」。
    _unparsed_check("cli/ ", unparsed)

    kept, exempt = _split_whitelisted(hits, WHITELIST)
    if exempt:
        print("  [--] 白名单按声明类别豁免 %d 处：%s"
              % (len(exempt), ["%s:%d" % (r, l) for r, l, _w in exempt]))

    check("cli/ 下只有 widths.py 在算宽度", not kept,
          "越界 %d 处：%s" % (len(kept), ["%s:%d %s" % h for h in kept[:6]]))

    check("cli/ 白名单 ≤ %d 项" % WHITELIST_MAX, len(WHITELIST) <= WHITELIST_MAX,
          "实有 %d 项" % len(WHITELIST))
    for rel, (reason, issue, scopes) in WHITELIST.items():
        ok = bool(reason.strip()) and bool(issue.strip()) and bool(scopes) \
            and os.path.isfile(os.path.join(ROOT, rel))
        check("白名单项有理由+issue+豁免类别+文件存在：%s" % rel, ok,
              "reason=%r issue=%r scopes=%r" % (reason, issue, scopes))
    # 豁免失效不判红（并行线可能已修好），但必须说出来：白名单不清就会越攒越多。
    used = {rel for rel, _l, _w in exempt}
    stale_wl = sorted(set(WHITELIST) - used)
    if stale_wl:
        print("  [--] 白名单未生效（该文件已无可豁免命中，请删除条目）：%s" % stale_wl)


def t_package_no_growth() -> None:
    """全包（CLI 之外）只许变少：新增文件或命中数上涨都判红。"""
    hits, scanned, unparsed, skipped = _scan(PKG, skip=(SOURCE,), check_tables=False)
    # 同 cli/：本条**只防扫描面缩水**（树被删小），**不证明覆盖率**；
    # 扫描面完整性由下一条恒等式守。
    check("全包扫描覆盖率（实测 / 下限）", scanned >= MIN_PKG_FILES,
          "%d / %d" % (scanned, MIN_PKG_FILES))
    ok, why = _coverage_problem(PKG, PKG, ROOT, (SOURCE,), scanned, unparsed, skipped)
    check("全包扫描面精确恒等式（scanned+不可解析+跳过 == rglob 全量）", ok, why)
    _unparsed_check("全包", unparsed)
    by_file: dict[str, list[tuple[int, str]]] = {}
    for rel, lineno, why in hits:
        if rel.startswith("xlly_harness/cli/"):
            # cli/ 归第一层严格判，这里不重复记账：否则同一个 cli 文件会在
            # 两处报红，看的人分不清该改哪一层。不可解析的 cli 文件也已在
            # 第一层按「跳过名单」单独判红，不会流到这里。
            continue
        by_file.setdefault(rel, []).append((lineno, why))

    new_files = sorted(set(by_file) - set(LEGACY))
    check("全包无新增宽度事实源", not new_files,
          "新增 %d 个：%s" % (len(new_files),
                            ["%s:%s" % (rel, [l for l, _ in by_file[rel]])
                             for rel in new_files[:4]]))

    grown = [(rel, len(v), LEGACY[rel][0]) for rel, v in by_file.items()
             if rel in LEGACY and len(v) > LEGACY[rel][0]]
    check("存量登记未增长（只许变少）", not grown,
          "上涨：%s" % ["%s %d->%d" % g for g in grown[:4]])

    # 登记表自身的质量：类别必须落在三类里、理由不能空。否则「存量清单」
    # 会退化成一张没人解释的名单，下一个人只能猜每项能不能动。
    bad_entries = sorted(rel for rel, (cnt, kind, why) in LEGACY.items()
                         if kind not in LEGACY_KINDS or not str(why).strip())
    check("存量项都有三类之一+阻塞理由", not bad_entries, "缺项：%s" % bad_entries)
    check("存量目标是 0（清单是债务，不是豁免）", LEGACY_TARGET == 0,
          "登记目标=%d" % LEGACY_TARGET)

    # 变少不判红（其它线正在清理），但必须说出来：登记表过期要跟着改，
    # 否则下一个人会以为「登记=现状」。
    stale = sorted(rel for rel in LEGACY
                   if len(by_file.get(rel, [])) < LEGACY[rel][0])
    if stale:
        print("  [--] 存量登记已过期（不判红，请顺手下调 LEGACY）：%s" % stale)
    hits_total = sum(len(v) for v in by_file.values())
    reg_total = sum(cnt for cnt, _k, _w in LEGACY.values())
    kinds = {k: 0 for k in LEGACY_KINDS}
    for _rel, (cnt, kind, _why) in LEGACY.items():
        kinds[kind] += cnt
    print("  [--] 存量统计：%d 文件 / %d %s；登记 %d 文件 / %d 处；目标 %d"
          % (len(by_file), hits_total, LEGACY_UNIT, len(LEGACY), reg_total,
             LEGACY_TARGET))
    print("  [--] 分类：%s" % " / ".join("%s %d" % (k, kinds[k])
                                        for k in LEGACY_KINDS))


# ═══════════════════════════════════════════════════════
# 第二层：语料
# ═══════════════════════════════════════════════════════
# 簇分割器：只做**边界切分**，不参与宽度判定（宽度全部来自 widths.dw）。
# 之所以不复用 composer 的 clusters()：本测试要守的正是「只有一套簇规则」，
# 拿被测方的分割器去和被测方的宽度对账，会把两处错误一起放过。
_ZWJ = 0x200D
_VS15 = 0xFE0E
_VS16 = 0xFE0F
_KEYCAP = 0x20E3


def _is_ri(ch: str) -> bool:
    return 0x1F1E6 <= ord(ch) <= 0x1F1FF


def _is_skin(ch: str) -> bool:
    return 0x1F3FB <= ord(ch) <= 0x1F3FF


def _is_tag(ch: str) -> bool:
    return 0xE0020 <= ord(ch) <= 0xE007F


def _is_attach(ch: str) -> bool:
    """簇内附加符（组合标记）：边界事实，不是宽度事实。"""
    return unicodedata.combining(ch) != 0


def _clusters(text: str) -> list[str]:
    from xlly_harness.cli.widths import sw
    s = sw(text)
    out: list[str] = []
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        o = ord(c)
        if o == _ZWJ or o in (_VS15, _VS16, _KEYCAP) or _is_tag(c) or _is_attach(c):
            out.append(c)          # 孤立附加符：自成 0 宽簇
            i += 1
            continue
        if _is_ri(c):
            j = i
            while j < n and _is_ri(s[j]):
                j += 1
            while i < j:           # 两两成簇，落单的一个单独成簇
                step = 2 if j - i >= 2 else 1
                out.append(s[i:i + step])
                i += step
            continue
        start, i = i, i + 1
        cur = None             # 惰性求值：宽度一律取自 widths.dw
        joined = False
        while i < n:
            d = s[i]
            od = ord(d)
            if od == _ZWJ:
                joined = True
                i += 1
                continue
            if od in (_VS16, _KEYCAP):
                i += 1
                continue
            if od == _VS15 or _is_attach(d) or _is_tag(d):
                i += 1
                continue
            if cur is None:
                from xlly_harness.cli.widths import dw
                cur = dw(s[start])
            if _is_skin(d) and cur >= 2:
                i += 1
                continue
            if joined:
                joined = False
                i += 1
                continue
            break
        out.append(s[start:i])
    return out


#: (名称, 文本, 期望, 旧实现值, 备注)
#: 「旧实现值」= 收敛前 ``dw`` 的逐码点累加口径（与 render_width_test 的
#: 「旧值 11 / 旧值 8 / 旧值 3」同一来源）。簇分歧用例在备注里另记 max() 派的值。
CORPUS = [
    ("空串", "", 0, 0, "边界：空输入"),
    ("纯 ASCII", "hello", 5, 5, "逐字 1 列"),
    ("CJK + 半角混排", "中文abc", 7, 7, "2+2+1+1+1"),
    ("零宽组合（e+重音）", "e\u0301", 1, 1, "组合标记 0 列"),
    ("VS16 红心", "\u2764\ufe0f", 2, 2,
     "旧 2 属巧合（❤=1 + VS16 被当 A 类=1）；max() 派为 1"),
    ("VS15 红心（文本型）", "\u2764\ufe0e", 1, 2,
     "新行为：VS15 归零 → 1；旧逐码点把 VS15 当 A 类算 1 列"),
    ("裸红心（无 VS）", "\u2764", 1, 1, "EAW=N，不得抬到 2"),
    ("键帽（带 VS16）", "1\ufe0f\u20e3", 2, 3, "旧 3 → 整簇 2"),
    ("键帽（不带 VS16）", "1\u20e3", 2, 2, "旧 2，修复后不得减少"),
    ("标签序列（苏格兰旗）", "\U0001F3F4\U000E0067\U000E0062\U000E0073"
                             "\U000E0063\U000E0074\U000E007F", 2, 8, "旧 8 → 2"),
    ("ZWJ 家庭", "\U0001F469\u200D\U0001F469\u200D\U0001F467\u200D\U0001F466",
     2, 11, "旧 11 → 2（4 个基字符 + 3 个 ZWJ）"),
    ("ZWJ 职业（女程序员）", "\U0001F469\u200D\U0001F4BB", 2, 5, "2+1+2 → 2"),
    ("ZWJ 情侣（中间夹窄基字符）", "\U0001F468\u200D\u2764\ufe0f\u200D\U0001F468",
     2, 8, "旧 8 → 2"),
    ("肤色修饰符", "\U0001F44D\U0001F3FD", 2, 4, "旧 4 → 2"),
    ("国旗（区域指示符对）", "\U0001F1E8\U0001F1F3", 2, 2, "RI 对整簇 2"),
    ("落单的区域指示符", "\U0001F1E8", 1, 1, "单个 RI 只算 1"),
    ("三个连续 RI", "\U0001F1E8\U0001F1F3\U0001F1FA", 3, 3,
     "2+1：奇数长度的落单处理"),
    ("ASCII 基 + ZWJ + 宽字符尾", "a\u200d\u4e2d", 1, 4,
     "首基字符决定 → 1；旧 dw 逐码点 4；旧 composer max() = 2"),
    ("宽基字符 + ZWJ + ASCII 尾", "\u4e2d\u200da", 2, 4,
     "首基字符决定 → 2；旧 composer max() 同为 2"),
    ("分解谚文（NFD）", "\u1112\u1161\u11ab", 4, 4,
     "**已知与终端不一致，无法在纯标准库层归一**：conjoining jamo 的显示宽度"
     "各终端不同（有的算 0 宽、有的算 1），影响面是韩文分解形文本在部分终端错位；"
     "此处 4 = 2+1+1 只表示与 widths 现实现一致，不表示该值在各终端正确"),
    ("预组合谚文（NFC）", "\ud55c", 2, 2, "同一字的 NFC 形态"),
    ("孤立 ZWSP", "\u200b", 1, 1, "格式符按「非 W/F ⇒ 1」（登记口径）"),
    ("制表符", "\t", 1, 1, "控制字符沿用 1 列约定"),
    ("ANSI 包裹的 ZWJ 家庭", "\x1b[31m\U0001F469\u200D\U0001F469\u200D"
                              "\U0001F467\u200D\U0001F466\x1b[0m", 2, 11,
     "转义序列先经 sw() 剥离，宽度不变"),
]


def t_corpus() -> None:
    from xlly_harness.cli.widths import dw
    for name, text, want, legacy, note in CORPUS:
        got = dw(text)
        delta = "" if got == legacy else "（旧 %d）" % legacy
        check("%s = %d" % (name, want), got == want, "实得 %d%s ｜ %s"
              % (got, delta, note))

    print("  ── 簇分解（簇宽必须等于逐簇求和）")
    for name, text, want, _legacy, _note in CORPUS:
        parts = _clusters(text)
        widths = [dw(p) for p in parts]
        total = sum(widths)
        detail = " ".join("%r=%d" % (p, w) for p, w in zip(parts, widths))
        ok_sum = total == dw(text)
        ok_legal = all(w in (0, 1, 2) for w in widths)
        check("  %s 逐簇和" % name, ok_sum and ok_legal,
              "%d 簇 %s ｜ %s" % (len(parts), detail if parts else "(空)",
                                 "" if ok_sum else
                                 "逐簇和 %d ≠ dw %d" % (total, dw(text))))

    # 语料覆盖自检：漏了某一族就等于给那一族开了后门。
    # 用「族名 -> 必须在用例名里出现的子串」显式登记，避免靠宽松子串互相顶替。
    families = {
        "纯 ASCII": "纯 ASCII",
        "CJK": "CJK",
        "零宽组合": "零宽组合",
        "VS15": "VS15",
        "VS16": "VS16",
        "键帽": "键帽",
        "标签序列": "标签序列",
        "ZWJ 家庭": "ZWJ 家庭",
        "ZWJ 职业": "ZWJ 职业",
        "区域指示符": "区域指示符",
        "ASCII 基+宽尾": "ASCII 基 + ZWJ",
        "分解谚文": "分解谚文",
    }
    names = [name for name, *_ in CORPUS]
    missing = sorted(fam for fam, needle in families.items()
                     if not any(needle in n for n in names))
    check("语料覆盖 %d 个必测族" % len(families), not missing,
          "缺：%s" % missing)


# ═══════════════════════════════════════════════════════
# 第三层：负向对照
# ═══════════════════════════════════════════════════════
_FAKE_DUP = '''\
import unicodedata


def w(ch):
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


_WIDE = ("W", "F")


def v(c):
    return 2 if ord(c) > 0x2E80 else 1


# 常量宽度表（扁平）：一个 EAW 调用都没有，上一版守卫完全看不见
GLYPHS = {"\\u2192": 1, "\\u2190": 1, "\\u253c": 1,
          "\\u25ce": 1, "\\u220f": 1, "\\u2299": 1}

# 常量宽度表（成对）：本仓库真实形态（cli/tui_tool_badge.py 的 FAMILIES）
FAMILIES = {"read": {"glyph": "\\u2192", "width": 1}}
'''

_FAKE_CLEAN = '''\
"""文档字符串里提到 east_asian_width 不算实现。"""
# 注释里写 unicodedata.east_asian_width 也不算实现。
from xlly_harness.cli.widths import dw


def w(s):
    return dw(s)


# 下面两处是「看着像宽度表」但必须不报的对照：
# ASCII 键的计数表、字符串值的别名表——都不参与显示宽度。
COUNTS = {"ab": 1, "cd": 2}
NAMES = {"read": "R", "write": "W"}
'''

#: 已知抓不到的形态（与 ``CONST_TABLE_UNSEEN`` 一一对应）。
#: 这个文件的作用是**证明清单没说假话**：这些写法故意写成「宽度字面量」，
#: 第一层必须一个都不报——如果哪天报了，说明守卫变强了，回改清单；
#: 如果不报，说明文档里那句「抓不到」是跑出来的事实，不是许愿。
_FAKE_UNSEEN = '''\
# 1) 元组内含 int：值是 tuple，不是 int 字面量
PAIRS = {"\\u2192": ("\\u2192", 1, "color")}

# 2) 元组常量：不是 dict 字面量
WIDTHS = ("\\u2192", 1)

# 3) 推导式：宽度来自循环变量，没有可核对的字面量位置
NAMES = [(name, 1) for name in ("\\u2192", "\\u2190")]

# 4) 字典展开：keys 里有 None，键集静态不可知
_BASE = {"x": 1}
MERGED = {**_BASE, "\\u2192": 1}

# 5) 逐项赋值 / update：语句不是 dict 字面量
_TABLE = {}
_TABLE["\\u2192"] = 1
_TABLE.update({"\\u2190": 1})
'''

#: 半写入文件（他线写到一半）：用来证明「解析失败只排除自己，其余照扫」。
_FAKE_BROKEN = "def broken(:\n    return 1\n"

_EXPECT_WHY = (
    "east_asian_width",
    "宽字符集合",
    "土办法",
    "字形->数字",
    "glyph+width",
)


def t_negative_control() -> None:
    """注入假重复实现：第一层必须抓到；干净文件与「已登记的洞」必须不被误报。"""
    tmp = tempfile.mkdtemp(prefix="xlly-wss-")
    try:
        for name, text in (("fake_dup.py", _FAKE_DUP),
                           ("fake_clean.py", _FAKE_CLEAN),
                           ("fake_unseen.py", _FAKE_UNSEEN),
                           ("fake_broken.py", _FAKE_BROKEN)):
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        hits, scanned, unparsed, skipped = _scan(tmp, base=tmp)
    finally:
        # 不留残骸：临时目录连文件一起清掉（项目里已经有过 mkdtemp 不 rmtree 的教训）
        for fn in os.listdir(tmp) if os.path.isdir(tmp) else []:
            try:
                os.remove(os.path.join(tmp, fn))
            except OSError:
                pass
        try:
            os.rmdir(tmp)
        except OSError:
            pass

    check("负向对照：3 个可解析 + 1 个不可解析", scanned == 3,
          "实扫 %d 个可解析" % scanned)
    # item 4：半写入文件不该让整份扫描不可用——它只排除自己，其余照扫，
    # dup 里的重复实现仍然被抓到；不可解析清单单独返回、由调用方判红。
    check("半写入文件只排除自己、其余照扫",
          len(unparsed) == 1 and unparsed[0][0] == "fake_broken.py"
          and any(h[0] == "fake_dup.py" for h in hits),
          "unparsed=%s" % (unparsed,))
    hit_files = {rel for rel, _l, _w in hits}
    for needle in _EXPECT_WHY:
        caught = [h for h in hits if h[0] == "fake_dup.py" and needle in h[2]]
        check("注入的 %s 被抓到" % needle, bool(caught),
              "%s" % (caught[:2] if caught else
                      [h for h in hits if h[0] == "fake_dup.py"]))
    check("注释/文档字符串不误报", "fake_clean.py" not in hit_files,
          "误报：%s" % [h for h in hits if h[0] == "fake_clean.py"])
    check("ASCII 键的计数表/别名表不误报",
          not [h for h in hits if h[0] == "fake_clean.py"], "")

    # 已知抓不到的形态：负向对照证明「清单没说假话」——它们确实一个都不报。
    # 这不是漏测，是登记在案的射程边界（见 CONST_TABLE_UNSEEN 的「为什么接受」）。
    print("  [--] 常量表已知抓不到 %d 种形态（登记在 CONST_TABLE_UNSEEN）："
          % len(CONST_TABLE_UNSEEN))
    for form, _why in CONST_TABLE_UNSEEN:
        print("       · %s" % form)
    unseen_hits = [h for h in hits if h[0] == "fake_unseen.py"]
    check("已知抓不到的形态确实抓不到（清单不是许愿）", not unseen_hits,
          "被报出：%s" % unseen_hits[:4])

    # 白名单机制本身也要打：豁免「常量宽度表」不得连带豁免 EAW 调用。
    fake_hits = [
        ("x.py", 1, "常量宽度表（glyph+width 成对）：字形宽度写成字面量"),
        ("x.py", 2, "直接调用 east_asian_width（宽度只允许 widths.py 提供）"),
    ]
    wl = {"x.py": ("测试豁免", "issue#1", ("常量宽度表",))}
    kept, exempt = _split_whitelisted(fake_hits, wl)
    check("白名单只豁免声明类别（不整份文件免检）",
          len(exempt) == 1 and len(kept) == 1 and "east_asian_width" in kept[0][2],
          "kept=%s" % (kept,))

    gone = not os.path.exists(tmp)
    check("负向对照无残留临时目录", gone, "" if gone else "残留：%s" % tmp)


def t_coverage_negative_control() -> None:
    """扫描面恒等式的**常驻**负向对照：换 root / 多 skip / 少 walk 一层必须判红。

    只验绿的判据不算判据——这三条注入就是把「扫描面被改窄」的三种真实手法
    各做一遍，证明恒等式当场能看见。
    """
    tmp = tempfile.mkdtemp(prefix="xlly-cov-")
    try:
        for name in ("a.py", "b.py", "c.py"):
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write("X = 1\n")
        _hits, scanned, unparsed, skipped = _scan(tmp, base=tmp)
        green, why = _coverage_problem(tmp, tmp, tmp, (), scanned, unparsed, skipped)
        check("负向对照基线：未注入时恒等式判绿", green, why)

        # 1) 换 root：拿另一个目录冒充被守卫对象
        sub = os.path.join(tmp, "sub")
        os.makedirs(sub)
        with open(os.path.join(sub, "d.py"), "w", encoding="utf-8") as f:
            f.write("X = 1\n")
        ok_root, why_root = _coverage_problem(sub, tmp, tmp, (),
                                              scanned, unparsed, skipped)
        check("负向对照：换 root 判红", not ok_root, why_root)

        # 2) 多一个 skip：声明里没有它、实际跳过了它，等式两边不能一起变小
        ok_skip, why_skip = _coverage_problem(tmp, tmp, tmp, (),
                                              2, [], ["a.py"])
        check("负向对照：多一个 skip 判红（防自平衡）", not ok_skip, why_skip)

        # 3) 少 walk 一层：scanned 少 1，差额必须暴露
        ok_walk, why_walk = _coverage_problem(tmp, tmp, tmp, (),
                                              scanned - 1, [], [])
        check("负向对照：少 walk 一层判红", not ok_walk, why_walk)
    finally:
        for dirpath, dirnames, filenames in os.walk(tmp, topdown=False):
            for fn in filenames:
                try:
                    os.remove(os.path.join(dirpath, fn))
                except OSError:
                    pass
            for dn in dirnames:
                try:
                    os.rmdir(os.path.join(dirpath, dn))
                except OSError:
                    pass
        try:
            os.rmdir(tmp)
        except OSError:
            pass
    gone = not os.path.exists(tmp)
    check("负向对照（恒等式）无残留临时目录", gone, "" if gone else "残留：%s" % tmp)


def main() -> int:
    print("=" * 66)
    print("宽度单事实源 · 常驻断言（L04）")
    print("=" * 66)
    print()
    print("[1. cli/ 严格单源（ast）]")
    t_cli_single_source()
    print()
    print("[2. 全包存量（只许变少）]")
    t_package_no_growth()
    print()
    print("[3. 语料：唯一簇规则]")
    t_corpus()
    print()
    print("[4. 负向对照：扫描器不是恒绿]")
    t_negative_control()
    t_coverage_negative_control()
    print()
    if fails:
        print("结果：失败 %d 项 -> %s" % (len(fails), "；".join(fails)))
        return 1
    print("结果：全部通过——宽度只有 widths.py 一个事实源，簇宽 = 逐簇之和")
    return 0


if __name__ == "__main__":
    sys.exit(main())
