# -*- coding: utf-8 -*-
"""[2026-11-10 渲染接线] 新模块 → 主渲染入口的薄适配层。

背景：``theme_tokens`` / ``tui_palette`` / ``tui_box`` / ``tui_widgets``
此前都是「独立但未接线」的模块，界面实际取色与几何仍走旧路径。本模块把
它们接到真实调用点，并且只做**翻译**，不复制算法：

1. 取色：``tui_palette`` 的 15 个语义角色 → ``ui_spec`` 的旧角色名。
   ``bind_theme()`` 把结果写进 ``ui_spec`` 的主题覆盖表，于是
   ``U.style()`` / ``U.role_spec()`` / ``tui_widgets`` 全部同源，
   真实渲染路径不再有第二套色表。
2. 几何：``tui_box`` 的 flex 行布局 → 正文/分隔带/侧栏三段列宽，
   与 ``tui_layout.body_cols`` 使用同一套算式（字节对照证明等值）。
3. 组件：``tui_widgets.Dialog`` / ``Button`` → 提问卡片与选项行。

开关**拆成两半**（2026-11-10 裁决，不再是一个 ``XLLY_TUI_BIND``）：

- ``XLLY_TUI_BIND_COLOR``（默认 ``1``，2026-11-10 由 ``0`` 翻转）：前景取色接线。
  关闭时回落到旧 ``ui_spec`` 主题表。
- ``XLLY_TUI_BIND_GEOM``（默认 ``1``）：几何 / 组件接线。关闭时
  ``split_columns`` 回到 ``cols - side - gap``、提问卡片回到 ``_legacy_ask``。

拆分的理由：颜色接线**曾经**是可见降级（65 角色经 ``LEGACY_FG_MAP`` 塌到
15 个语义槽），几何接线一直是**正确性改进**（flex 布局替手写减法）。绑在一个
开关上等于强迫在「颜色退化」与「几何不回退」之间二选一。换表后颜色不再是降级，
两个默认值才都落在 "1"。

约束：纯标准库；不引入第三方依赖；新增的唯一用户可见文本是旧开关废弃提示，
走 ``i18n`` 的 ``tui.bind.legacy_env``（10 个预设语种）。
"""
from __future__ import annotations

import colorsys
import os
import sys

from ..i18n import t
from . import tui_box as B
from . import tui_palette as P
from . import tui_widgets as W
from . import ui_spec as U

#: 取色接线开关的环境变量名：置 0/off/no/false/disabled 时关闭（默认**开**）。
COLOR_ENV = "XLLY_TUI_BIND_COLOR"

#: 取色接线的**唯一默认值出口**，默认 "1"（2026-11-10 由 "0" 翻转）。
#:
#: 为什么现在可以开——判据**不是**「§27.4 四条全绿」，而是开关两端的可测差：
#:
#: ============================  ============  ============
#: 口径                            COLOR=0（关）  COLOR=1（开）
#: ============================  ============  ============
#: dark   truecolor / 256 去重     58 / 42       58 / 42
#: light  truecolor / 256 去重     57 / 27       58 / 29
#: HC     truecolor / 256 去重     58 / 42       58 / 45
#: ============================  ============  ============
#:
#: * 开：三主题各自可达——高对比不再回落 dark，浅色 truecolor 多 1 个唯一色。
#: * 256 档那两格**不再是代价**：翻转当时的读数（light 27→21、HC 42→40）已由
#:   §28.4 的 256 槽位去重还清——现读数 light 29、HC 45，**两侧都高于关闭态
#:   基线**（27 / 42）。读法上要分清：「代价被接受」与「施工已完成一半」是
#:   两回事，这一格是后者已经做完的那一半（见 §28.4「残余」）。
#: * 残余不是 0：light 仍有 7 个近黑角色同落 256 槽 (0,0,0)。16 号槽之下没有
#:   更低格，离开它必须让某通道越过 75 即提亮，浅底上必然掉对比度——这是
#:   xterm-256 的格距问题，不是调参没调够，逐条登记在 §28.4「残余」。
#: * 关闭态**不是安全态**：换表后它读旧 ``ui_spec`` 主题表，同一张表在四底色
#:   矩阵下本就有违例（§27.3），「等全绿再开」在关闭态同样兑现不了。
#:
#: 可重跑读法（xlly-harness 下）::
#:
#:     python ../2026-11-10/tui-style-rollback/work/probe_flip_status.py
#:     python tests/tui_render_bind_test.py DedupSlotTest -v   # 本表三行
#:
#: 仍红的部分：退出条件 1（A6 近同对未建断言）、3（矩阵 9 条，第五笔 HC 基表）。
#: 退出条件 4 从本条移出：它已被 §28.4 去重还清（上表），剩下的 light slot 16
#: 七色 / slot 18 绿 / slot 17 蓝是**独立登记的改进项**，不再挂在本开关名下。
COLOR_DEFAULT = "1"

#: 几何 / 组件接线开关的环境变量名：置 0/off/no/false 时关闭（默认**开**）。
GEOM_ENV = "XLLY_TUI_BIND_GEOM"

#: 几何接线的**唯一默认值出口**，默认 "1"。
#: 几何接线是正确性改进（``tui_box`` 的 flex 布局替手写减法，逐档等值），
#: 与取色的可见降级不是同一类改动，因此不跟随 ``COLOR_DEFAULT``。
GEOM_DEFAULT = "1"

#: 视为「关闭」的显式字面量（大小写不敏感，两侧空白忽略）。
_OFF_WORDS = ("0", "off", "no", "false", "disabled")

#: 已移除的整包开关名。**只用于检测并提示，不读取它的值**。
#:
#: 为什么必须提示而不是静默忽略：旧名失效后，任何还在设置它的启动脚本/
#: shell profile 都会变成「设了等于没设」——变量存在、进程无感、用户以为
#: 生效。这与「缺失基线被当成空基线」是同一类静默失败。
LEGACY_ENV = "XLLY_TUI_BIND"

#: 只提示一次；重复渲染每帧都写 stderr 会打花屏幕。
_LEGACY_WARNED = False


def legacy_env_notice() -> str:
    """旧开关的废弃提示；未设置时返回空串。纯查询，不写任何流。"""
    if LEGACY_ENV not in os.environ:
        return ""
    return t("tui.bind.legacy_env", old=LEGACY_ENV,
             color=COLOR_ENV, geom=GEOM_ENV)


def warn_legacy_env(stream=None) -> str:
    """旧开关存在时向 ``stream``（默认 stderr）提示一次，不报错、不改求值。

    调用点必须在进入 TUI 主循环**之前**（``tui_entry.main``）：全屏/原始
    模式里写 stderr 会把当前帧打花。因此不放在 ``bind_theme`` 里。
    """
    global _LEGACY_WARNED
    text = legacy_env_notice()
    if not text or _LEGACY_WARNED:
        return ""
    _LEGACY_WARNED = True
    (stream or sys.stderr).write(text + "\n")
    return text

#: 外部主题名 → 调色板主题名。``high_contrast`` 是设置页的历史写法。
THEME_ALIASES = {
    "dark": "dark",
    "light": "light",
    "high-contrast": "high-contrast",
    "highcontrast": "high-contrast",
    "hc": "high-contrast",
    "contrast": "high-contrast",
}

#: 调色板 15 个语义角色 → 旧 ``ui_spec`` 角色名。
#: 背景角色的名字放在 ``_BG_SEMANTIC``，避免同一 key 两义。
_FG_SEMANTIC = {
    "text": "text",
    "dfg": "text.strong",
    "text_dim": "text.dim",
    "muted": "text.faint",
    "ok": "ok",
    "warn": "warn",
    "error": "error",
    "info": "info",
    "link": "link",
    "focus": "accent",
    "border": "table.border",
}
_BG_SEMANTIC = {
    "dbg": "canvas",
    "surface": "surface",
    "surface_alt": "elevated",
    "selected": "sel",
}

SEMANTIC_ROLES = tuple(P.role_names())

#: 分隔带宽度，必须与 tui_layout 的 SIDEBAR_GAP 同值（由单测对账）。
SIDEBAR_GAP = 7


def _env_on(env, default) -> bool:
    """开关求值：默认值只从常量出口出；显式 0/off/no/false/disabled 关闭。"""
    raw = os.environ.get(env, default).strip().lower()
    return raw not in _OFF_WORDS


def color_enabled() -> bool:
    """取色接线是否开启；默认值见 ``COLOR_DEFAULT``（唯一出口）。"""
    return _env_on(COLOR_ENV, COLOR_DEFAULT)


def geom_enabled() -> bool:
    """几何 / 组件接线是否开启；默认值见 ``GEOM_DEFAULT``（唯一出口）。"""
    return _env_on(GEOM_ENV, GEOM_DEFAULT)


def palette_theme(name) -> str:
    """把外部主题名收敛到调色板主题名，未知值回落 dark。"""
    key = str(name or "dark").strip().lower().replace("_", "-")
    return THEME_ALIASES.get(key, "dark")


def is_light(name) -> bool:
    """该主题是否浅底；供选择色候选表回退使用。"""
    return palette_theme(name) == "light"


# ── 取色 ────────────────────────────────────────────────────────────
#: 变换式的装饰级角色（阈值 3.0；其余按正文 4.5）。
#: 口径与 ``runtime/tmp/keyed_transform_probe.py`` 一致——它是 §27.4 里
#: light 20 / HC 41（256 档）那组数字的来源。改这张集合等于改口径，
#: 必须同步文档与三个 Truth 表，不能只改代码。
#: 注意 ``text.faint`` **不在**此集合：它承接调色板 ``muted``（正文级 4.5），
#: 曾经按装饰级 3.0 处理，正是 light 主题 muted 掉到 3.01 的直接原因。层级
#: 靠压暗买等于拿可读性换层级感，已按正文级处理（2026-11-10）。
_DECOR_ROLES = frozenset((
    "table.border", "code.num", "code.num.key",
    "hud.line", "code.sep", "think.edge", "rail", "bullet",
))
_FLOOR_BODY = 4.5
_FLOOR_DECOR = 3.0


def _floor_of(role: str) -> float:
    return _FLOOR_DECOR if role in _DECOR_ROLES else _FLOOR_BODY


def _scale(rgb, k):
    """等比缩放并夹到 0..255（二分搜索用的唯一取整口径）。"""
    return tuple(max(0, min(255, int(round(v * k)))) for v in rgb)


def _light_mirror(rgb, bg, target):
    """light：HSL 明度镜像（H/S 不动、L→1-L），未达标时按 (0,1] 最大等比压暗。

    镜像保住暗底亮字→亮底暗字的色相关系；压暗只在必要时发生，
    避免 P1 那种「所有亮色挤到同一条阈值边界」制造大量近同色（§26.5.1）。
    """
    h, l, s = colorsys.rgb_to_hls(*[v / 255.0 for v in rgb])
    flip = tuple(int(round(v * 255))
                 for v in colorsys.hls_to_rgb(h, 1.0 - l, s))
    lmax = (U.rel_lum(bg) + 0.05) / target - 0.05
    if U.rel_lum(flip) <= lmax:
        return flip
    lo, hi = 0.0, 1.0
    for _ in range(60):
        mid = (lo + hi) / 2.0
        if U.rel_lum(_scale(flip, mid)) <= lmax:
            lo = mid
        else:
            hi = mid
    return _scale(flip, lo)


def _hc_lift(rgb, bg, target):
    """high-contrast：按阈值等比增益；发生裁剪时改向白混合兜底。"""
    lmin = target * (U.rel_lum(bg) + 0.05) - 0.05
    if U.rel_lum(rgb) >= lmin:
        return rgb
    lo, hi = 1.0, 64.0
    for _ in range(60):
        mid = (lo + hi) / 2.0
        if U.rel_lum(_scale(rgb, mid)) >= lmin:
            hi = mid
        else:
            lo = mid
    if all(int(round(v * hi)) <= 255 for v in rgb):
        return _scale(rgb, hi)
    lo, hi = 0.0, 1.0
    for _ in range(60):
        mid = (lo + hi) / 2.0
        mix = tuple(int(round(v + (255 - v) * mid)) for v in rgb)
        if U.rel_lum(mix) >= lmin:
            hi = mid
        else:
            lo = mid
    return tuple(int(round(v + (255 - v) * hi)) for v in rgb)


# ── HC 基表字面值（§29）──────────────────────────────────────────
#: 高对比度主题的**基色覆盖**：基色 RGB → HC 基色 RGB。
#:
#: 逐个说清「为什么低」，不是照着目标调数。HC 的前景只有一条提亮规则——
#: 按 canvas（纯黑）提到正文 4.5，门槛 Y ≥ 0.175。它保证「黑底上读得出」，
#: 但停在 0.175 以上的中暗色（Y 0.213–0.282）再也不会被抬：**换了底色、
#: 前景没跟着抬**，这就是「底色与前景同向偏」在 HC 的具体形态。
#:
#: 三个承载面都比 canvas 亮，各自的 4.5 门槛：
#:
#:   surface (22,22,22)  Y 0.0080  需 Y ≥ 0.211
#:   焦点底 #2A2A2A       Y 0.0231  需 Y ≥ 0.279
#:   拖选底 (59,42,94)    Y 0.0339  需 Y ≥ 0.3276
#:
#: 焦点底取 ``#2A2A2A`` 而不是 ``#4D4D4D``：HC 的焦点块是正文承载面，目标
#: 按正文 4.5 取（``ui_spec._FOCUS_TARGET_HC``）。对 Y 0.34 的前景，
#: ``#4D4D4D`` 只有 3.6、``#2A2A2A`` 是 5.3。目标还是 3.0 时池子在
#: ``#4D4D4D`` 就满足了、根本不会试下一档——这是 HC 30 条 focus-body 违例
#: 里 26 条的直接来源（Y 0.345–0.504 的亮色被配了 77 灰）。
#:
#: 于是只剩两类色要补：
#:
#: * 6 个正文色 Y 0.213–0.282：过不了拖选底的 0.3276（其中 4 个连焦点底的
#:   0.279 也过不了），补到 Y 0.340–0.342（拖选 4.65、焦点 5.2+、canvas 7.8）；
#: * 2 个装饰色 Y 0.121 / 0.160：装饰级 3.0 在拖选底要 Y ≥ 0.202，补到 0.217。
#:
#: 为什么不把 30 条全提到 0.51+：那样 256 档唯一槽 45 → 35（实测；目标扫
#: 0.51–0.78 得 30–36）。原因是 ``_dedupe_slots`` 对 HC 的 ``keep_gain``
#: 只许提亮，30 个色一起挤进立方体高位区——而立方体里 Y ≥ 0.509 的格子有
#: 76 个，所以那是去重的贪心能力问题，不是格子不够。45 是硬门槛，不能用
#: 基表全提亮去换。
#:
#: 键是**基色**不是角色名：``_fg_table`` 以基色分组做一次变换，按角色写会
#: 拆散同色组（block.meta / text.faint、error / block.error 等）。
#: ``sel.solid.text`` 不在表内——它的底是实底胶囊，不参与四个通用底，按同一
#: 条规则调它会改坏胶囊字（见 ui_spec 注）。
#:
#: 可重跑判据：``tests/tui_render_bind_test.py HcBaseTableTest``；把任一右值
#: 改回左值（或删掉该键），``contrast_matrix`` 的 focus-body fixture 与
#: ``HcBaseTableTest`` 必须同时红。
_HC_BASE_FIX = {
    (0x6F, 0x81, 0x99): (0x89, 0xA0, 0xBD),  # block.meta    Y .214 -> .341
    (0x9E, 0x7D, 0xF0): (0xAA, 0x8D, 0xF2),  # mode.plan     Y .282 -> .340
    (0x8A, 0x7F, 0xA8): (0xA4, 0x97, 0xC7),  # mode.chat     Y .234 -> .341
    (0x6F, 0x86, 0xA8): (0x84, 0xA0, 0xC8),  # hud.key       Y .233 -> .342
    (0xE8, 0x5D, 0x9E): (0xEC, 0x77, 0xAD),  # diff.del      Y .275 -> .340
    (0x6F, 0x81, 0x98): (0x89, 0xA0, 0xBC),  # text.faint    Y .213 -> .341
    (0x5F, 0x71, 0x89): (0x6D, 0x82, 0x9D),  # code.num      Y .160 -> .217
    (0x3F, 0x66, 0x80): (0x52, 0x86, 0xA8),  # code.sep      Y .121 -> .217
}


def _transform_one(pname, rgb, target):
    """单色变换：dark 恒等 / light 镜像压暗 / high-contrast 提亮。"""
    if pname == "light":
        return _light_mirror(rgb, tuple(P.THEMES["light"]["dbg"]), target)
    if pname == "high-contrast":
        return _hc_lift(rgb, tuple(P.THEMES["high-contrast"]["dbg"]), target)
    return rgb


# ── 256 档同槽去重（§28.4）────────────────────────────────────────
#: xterm-256 的分档边界，与 ``cli.color._rgb2xterm`` 的 ``int((v-35)/40)``
#: 同源：通道取 75/115/155/195/235 时恰好跨到下一格。去重只沿这些边界走，
#: 不做逐像素挪动，色相代价最小。
_DEDUP_EDGES = (75, 115, 155, 195, 235)

#: 允许的最大等比偏移（60%）。定量依据见 §28.4：light 在该上界内 8 处迁移、
#: 256 唯一槽 21→29；收紧到 20% 只能到 25，够不到 27 的基线。
_DEDUP_MAXDEV = 0.60

#: 微调后相对角色下限至少保留的余量。下限是硬约束，去重不许把角色顶到
#: 边缘——宁可留在原槽（登记为残余）也不吃掉安全余量。
_DEDUP_MARGIN = 1.10

#: 允许的色相偏移（度）。超过这个数就不是「同一个颜色微调」而是换色。
_DEDUP_HUE = 2.0

#: 轮数上限，防御性：正常情况下轮数 = 迁移数。
_DEDUP_ROUNDS = 64


def _hue_of(rgb):
    return colorsys.rgb_to_hls(*[v / 255.0 for v in rgb])[0] * 360.0


def _hue_gap(a, b):
    d = abs(a - b) % 360.0
    return min(d, 360.0 - d)


def _cell_moves(rgb):
    """单通道跨边界：每个通道只动一格，取刚好跨过/退回阈值的那一侧。"""
    out = []
    for i in range(3):
        for t in _DEDUP_EDGES:
            for v in (t - 1, t, t + 1):
                if 0 <= v <= 255 and v != rgb[i]:
                    cand = list(rgb)
                    cand[i] = v
                    out.append(tuple(cand))
    return out


def _scale_moves(rgb):
    """沿同色相的等比缩放：只改明度、不动 H/S。"""
    out = []
    n = 1
    while n * 0.01 <= _DEDUP_MAXDEV + 1e-9:
        for k in (1 + n * 0.01, 1 - n * 0.01):
            out.append(_scale(rgb, k))
        n += 1
    return out


def _breaks_16(orig_color, cand, roles, bg16):
    """16 档原本达标的角色，不许因为这次微调掉到不达标。

    「16 档原本达标」一律对**变换后的原始色**判定，不是上一次微调后的色：
    否则连续挪两次会比一次挪得更松（棘轮效应）。这条防的是「为了 256 档
    去重把 16 档弄坏」——两档共用同一批前景，不能修一处坏一处。
    """
    before = P.contrast(P.rgb_at_level(orig_color, "16"), bg16)
    after = P.contrast(P.rgb_at_level(cand, "16"), bg16)
    for role in roles:
        floor = _floor_of(role)
        if before >= floor - 1e-9 and after < floor - 1e-9:
            return True
    return False


def _pick_move(color, used, occupied, bg, bg16, floor_of, roles_of, orig,
               keep_gain):
    """为一个落单颜色找最近的可达空槽；找不到返回 ``None``（原地保留）。"""
    target = floor_of[color] * _DEDUP_MARGIN
    before = U.contrast(color, bg)
    hue = _hue_of(color)
    best = None
    for cand in _cell_moves(color) + _scale_moves(color):
        if cand in used or P.rgb_at_level(cand, "256") in occupied:
            continue
        gap = _hue_gap(_hue_of(cand), hue)
        if gap > _DEDUP_HUE:
            continue
        after = U.contrast(cand, bg)
        if after < target - 1e-9:
            continue
        if keep_gain and after < before - 1e-9:
            continue
        if _breaks_16(orig[color], cand, roles_of[color], bg16):
            continue
        drop = max(0.0, before - after) / max(before, 1e-6)
        key = (round(drop, 3), round(gap, 3),
               max(abs(a - b) for a, b in zip(cand, color)))
        if best is None or key < best[0]:
            best = (key, cand)
    return None if best is None else best[1]


def _dedupe_slots(pname, conv, groups, floors):
    """把落在同一个 xterm-256 槽里的**不同**颜色微调开（§28.4）。

    ``conv``: 基表色 → 变换后色；``groups``: 基表色 → 角色名；
    ``floors``: 基表色 → 组内最严阈值。返回更新后的 ``conv``。

    只对 light / high-contrast 做：dark 是恒等映射，它的同槽组全是同一
    色相族（最大组 4、跨度 <3°），按 A256-2 不需要动；动它还会破坏
    「dark 逐字节等于基表」这条硬约束。

    规则（每条都可测，口径见 §28.4）：

    1. 一个槽只留一个**不同**颜色；留下的取对比度最高者（最可读的那个）。
    2. 候选位置只能靠**跨量化边界**或**同色相同比缩放**到达，色相偏移 ≤2°。
    3. 微调后对比度仍不低于角色下限的 1.10 倍；16 档原本达标的角色，微调后
       不许掉到不达标。
    4. high-contrast 额外要求对比度**不下降**——它的主题目的就是高对比，
       为消歧而牺牲对比度是反主题的。

    到达不了的（例如 light 的 7 个近黑色：都落在 (0,0,0) 格，相邻格已被
    占，跨出去必须提亮并越过 75 —— 在浅底上必然降对比度）原地保留，
    登记为残余，不做假动作。
    """
    bg = tuple(P.role_rgb(pname, "dbg"))
    bg16 = P.rgb_at_level(bg, "16")
    keep_gain = pname == "high-contrast"

    roles_of = {}
    floor_of = {}
    orig = {}
    for base, color in conv.items():
        roles_of.setdefault(color, []).extend(groups[base])
        floor_of[color] = max(floor_of.get(color, 0.0), floors[base])
        orig[color] = color
    used = set(conv.values())
    slot = {color: P.rgb_at_level(color, "256") for color in used}
    blocked = set()

    for _ in range(_DEDUP_ROUNDS):
        buckets = {}
        for color in used:
            buckets.setdefault(slot[color], []).append(color)
        occupied = set(buckets)
        moved = None
        for key in sorted(buckets, key=lambda s: (-len(buckets[s]), s)):
            members = buckets[key]
            if len(members) < 2 or key in blocked:
                continue
            members.sort(key=lambda c: (-U.contrast(c, bg), c))
            for color in members[1:]:
                cand = _pick_move(color, used, occupied, bg, bg16, floor_of,
                                  roles_of, orig, keep_gain)
                if cand is not None:
                    moved = (color, cand)
                    break
            if moved:
                break
            blocked.add(key)
        if moved is None:
            break
        color, cand = moved
        used.discard(color)
        used.add(cand)
        slot.pop(color)
        slot[cand] = P.rgb_at_level(cand, "256")
        roles_of[cand] = roles_of.pop(color)
        floor_of[cand] = floor_of.pop(color)
        orig[cand] = orig.pop(color)
        for base, cur in list(conv.items()):
            if cur == color:
                conv[base] = cand
    return conv


#: ``bind_theme`` 的缓存哨兵：绑定后 ``text`` 应有的 RGB。
#: 换表前哨兵是 ``P.role_rgb(pname, "text")``——塌陷口径；换表后 ``text``
#: 走基表 + 变换，两者不再相等，哨兵必须同步，否则每次绑定都重建（A7 失效）。
#: 哨兵改从 ``_fg_table`` 取：同槽去重会挪动 ``text`` 之外的色，但哨兵必须
#: 与「整表构建结果」同源，否则去重一旦覆盖 ``text`` 就会永久失效。
_SENTINEL = {}

#: 整表缓存：去重是 O(槽 × 候选 × 轮) 的搜索，逐帧重建不可接受。
#: 基表 ``U.ROLES`` 的不可变性由 ``BaseTableImmutableTest`` 钉住，
#: 因此按主题名缓存是安全的；对外一律返回逐项副本，防止调用方改坏缓存。
_FG_CACHE = {}


def _sentinel(pname):
    if pname not in _SENTINEL:
        _SENTINEL[pname] = _fg_table(pname)["text"]["rgb"]
    return _SENTINEL[pname]


def _fg_table(pname: str) -> dict:
    """按 §26.4 变换式构造 ``ui_spec._THEME_FG`` 同构的前景覆盖表。

    dark 恒等；light 明度镜像 + 达标压暗；high-contrast 先套用 ``_HC_BASE_FIX``
    基色覆盖、再按阈值提亮；light / high-contrast 再各做一次 256 同槽去重（§28.4）。
    输入永远是**不可变基表** ``U.ROLES``（不是 ``_THEME_FG``，否则二次变换）——
    HC 的覆盖是在基表之上的一次显式映射，不写回 ``U.ROLES``。
    同色角色按组共用一次变换、阈值取组内最严，保住 A2/A4：56 色 8 组、
    单射且重复分组同构。``LEGACY_FG_MAP`` 自此不再把块/代码/标题色塌到
    11 个语义槽——它只剩 chrome 别名（§26.4.1）。
    """
    if pname in _FG_CACHE:
        return {name: dict(spec) for name, spec in _FG_CACHE[pname].items()}
    base = {name: tuple(spec["rgb"]) for name, spec in U.ROLES.items()}
    if pname == "high-contrast":
        base = {name: _HC_BASE_FIX.get(rgb, rgb)
                for name, rgb in base.items()}
    groups = {}
    for name, rgb in base.items():
        groups.setdefault(rgb, []).append(name)
    floors = {rgb: max(_floor_of(r) for r in roles)
              for rgb, roles in groups.items()}
    conv = {rgb: _transform_one(pname, rgb, floors[rgb]) for rgb in groups}
    if pname != "dark":
        conv = _dedupe_slots(pname, conv, groups, floors)
    out = {}
    for name, rgb in base.items():
        c = conv[rgb]
        out[name] = {"rgb": c, "ansi16": P.nearest_16(c)}
    _FG_CACHE[pname] = out
    return {name: dict(spec) for name, spec in out.items()}


def _bg_table(pname: str) -> dict:
    """在当前主题覆盖表的基础上，用调色板值覆盖平面分层角色。

    必须**保留** ``set_theme`` 生成的其余背景覆盖（否则浅色主题的
    canvas 会回落到深色底表，整帧变黑——本轮快照实际抓到过这个回归）。
    ``surface`` 等与基色等价的角色不覆盖，保住 ``x256`` 档位修正。
    """
    base = {name: dict(spec) for name, spec in U._THEME_BG.items()}
    hc = pname == "high-contrast"
    core = ("canvas", "surface", "elevated", "sel")
    targets = list(core) + (["sunken"] if hc else [])
    for name in targets:
        sem = P.LEGACY_BG_MAP.get(name)
        if sem is None:
            continue
        rgb = P.role_rgb(pname, sem)
        current = base.get(name) or U.BG_ROLES[name]
        if not hc and tuple(current.get("rgb") or ()) == tuple(rgb):
            continue
        base[name] = {"rgb": rgb, "ansi16": P.nearest_16(rgb, bg=True)}
    return base


def bind_theme(name) -> dict:
    """把调色板主题绑定到 ``ui_spec`` 的真实取色表。

    幂等：已绑定同一主题时只做一次 O(1) 校验就返回，避免逐帧重建字典。
    ``XLLY_TUI_BIND_COLOR`` **显式**关闭时（默认已是 ``1``，见
    ``COLOR_DEFAULT`` 及其注文）回落到旧 ``ui_spec`` 主题表，
    保证「接线前」字节可复现；几何开关与本函数无关。
    """
    pname = palette_theme(name)
    if not color_enabled():
        U.set_theme("light" if pname == "light" else "dark")
        return {"theme": pname, "bound": False, "cached": False,
                "reason": "color-disabled"}
    sentinel = _sentinel(pname)
    if (U.theme_name() == pname
            and (U._THEME_FG.get("text") or {}).get("rgb") == sentinel):
        return {"theme": pname, "bound": True, "cached": True}
    # 先重置到旧主题，得到干净、确定的背景基线（含 light 的全量覆盖表）；
    # 高对比度没有旧等价物，用 dark 作为基表再全量补角色。
    U.set_theme("light" if pname == "light" else "dark")
    fg = _fg_table(pname)
    bg = _bg_table(pname)
    U._THEME_NAME = pname
    U._THEME_FG = fg
    U._THEME_BG = bg
    return {"theme": pname, "bound": True, "cached": False,
            "fg": len(fg), "bg": len(bg)}


def resolved_rgb(theme, role) -> tuple:
    """按**真实调用路径**取色：先绑定，再读 ``ui_spec.role_spec``。

    这不是调色板直读——它验证的正是渲染器最终拿到的那颗 RGB。
    """
    pname = palette_theme(theme)
    bind_theme(pname)
    if role in _BG_SEMANTIC:
        return U.role_spec(_BG_SEMANTIC[role], bg=True)[0]
    return U.role_spec(_FG_SEMANTIC[role])[0]


def contrast_at(theme, role) -> float:
    """真彩档对比度：role 对 dbg。"""
    return P.contrast(resolved_rgb(theme, role), resolved_rgb(theme, "dbg"))


def degraded_contrast(theme, role, level="16") -> float:
    """降级档对比度：两侧都先降级再算，复现真实终端观感。"""
    fg = P.rgb_at_level(resolved_rgb(theme, role), level)
    bg = P.rgb_at_level(resolved_rgb(theme, "dbg"), level)
    return P.contrast(fg, bg)


def contrast_rows(theme, level="truecolor") -> list:
    """按 ``tui_palette.ROLE_RULE`` 的口径检查 15 个语义角色。

    返回 ``[{role, ratio, threshold, ok}, ...]``。阈值与判定规则直接取
    调色板的权威定义，不在本模块另立一套；``level`` 传 ``"16"`` 时先
    降级再算，用于暴露降级链的真实观感。
    """
    rows = []
    base = resolved_rgb(theme, "dbg")
    if level != "truecolor":
        base = P.rgb_at_level(base, level)
    for role in P.ROLES:
        rgb = resolved_rgb(theme, role)
        if level != "truecolor":
            rgb = P.rgb_at_level(rgb, level)
        kind, threshold = P.ROLE_RULE[role]
        ratio = P.contrast(rgb, base)
        delta = max(abs(a - b) for a, b in zip(rgb, base))
        ok = ratio >= threshold
        if kind == "surface":
            ok = ok or delta >= P.SURFACE_DELTA
        rows.append({"role": role, "ratio": ratio,
                     "threshold": threshold, "ok": ok})
    return rows


def contrast_failures(theme, level="truecolor") -> list:
    """不达标角色明细；空列表 = 全绿。"""
    return [r for r in contrast_rows(theme, level) if not r["ok"]]


# ── 几何 ────────────────────────────────────────────────────────────
def split_columns(cols, side_width, gap=SIDEBAR_GAP):
    """用 ``tui_box`` 的行布局算正文列宽（受 ``XLLY_TUI_BIND_GEOM`` 控制）。

    盒子树固定为 ``[body flex:1][gap fixed][side fixed]``，与
    ``tui_layout`` 的 ``cols - gap - side`` 等价；返回正文列宽。
    几何接线关闭时**直接返回旧算式**，不建盒子树——保证关闭态逐值等于
    接线前的 ``body_cols``。
    """
    cols = max(0, int(cols))
    side = max(0, int(side_width))
    legacy = max(0, cols - side - int(gap))
    if not geom_enabled():
        return legacy
    root = B.Box(name="frame", axis="row", children=[
        B.Box(name="body", width="flex:1"),
        B.Box(name="gap", width="fixed:%d" % int(gap)),
        B.Box(name="side", width="fixed:%d" % side),
    ])
    tree = B.layout(root, cols, 1)
    body = tree.find("body")
    if body is None:
        return legacy
    return max(0, min(int(body.rect.w), legacy))


# ── 组件 ────────────────────────────────────────────────────────────
#: 提问卡片令牌：正文沿用旧的 warn 强调，按钮走 accent，边框走 border。
ASK_TOKENS = {"fg": "warn", "border": "border", "btn": "accent"}


def _legacy_ask(question, labels, sel, width, error, max_lines):
    """接线关闭时的旧提问面板实现（正文保持字节可复现）。

    按钮行例外：旧实现不看 ``width``，``"[ 标签 ]"`` 原样拼接必然溢出
    （实测 width=40 → 68 列 +28，width=80 → 82 列 +2）；2026-11-11 起改用
    :func:`tui_widgets.fit_button_segs` 把整行压进 ``width``。
    """
    from .tui_roles import focus as _focus
    from .tui_text import _dw, _p, _wrap_plain
    inner = max(12, int(width) - 3)
    para = _wrap_plain(str(question), inner) or [""]
    if max_lines and len(para) > max_lines:
        para = para[:max_lines - 1] + ["…（问题过长已折叠）"]
    rows = []
    for i, line in enumerate(para):
        if i == 0:
            rows.append(_p("? ", "warn", bold=True) + _p(line, "warn"))
        else:
            rows.append("  " + _p(line, "warn"))
    if error:
        rows.append("  " + _p(U.trunc("! " + str(error), inner),
                              "warn", bold=True))
    parts, spans, x = [], [], 2
    avail = max(3, int(width) - 2)          # 按钮行从第 2 列起（"  " 前缀）
    segs = W.fit_button_segs([str(lab) for lab in labels], avail, gap=2)
    for i, label in enumerate(labels):
        text = segs[i] if segs is not None else "[ " + str(label) + " ]"
        seg_w = _dw(text)
        if x - 2 + seg_w > avail:           # 极窄时尾部仍放不下：不画不命中
            break
        parts.append(_focus(text, role="accent") if i == sel
                     else _p(text, "accent"))
        # [2026-11-12 修·截断按钮可点] 压缩后被截断的按钮只作展示：点它提交的
        # 是用户看不全的那条命令。命中区按「完整标签」判，与 Dialog 同一口径。
        if W.seg_is_full(text, str(label)):
            spans.append((str(label), i, x, x + seg_w - 1))
        x += seg_w + 2
    rows.append("  " + "  ".join(parts))
    return rows, spans, len(rows) - 1


def ask_card(question, labels, sel, width, error=None, max_h=None,
             max_lines=None):
    """用 ``tui_widgets.Dialog`` 画提问卡片。

    返回 ``(rows, spans, btn_idx)``，与旧 ``ask_panel`` 契约一致：
    ``rows`` 每行不超过 ``width`` 列，``spans`` 是 0 基内容列区间，
    ``btn_idx`` 是按钮行在 ``rows`` 内的下标。接线关闭时回退旧实现，
    保证「接线前」字节可复现。
    """
    labels = list(labels or ())
    if not geom_enabled():
        return _legacy_ask(question, labels, sel, width, error, max_lines)
    width = max(20, int(width))
    inner = max(4, width - 4)
    try:
        from .tui_text import _wrap_plain
        para = _wrap_plain(str(question), max(8, inner - 1))
    except Exception:                      # 文本工具缺失时退化为单行
        para = [str(question)]
    if not para:
        para = [""]
    if max_lines and len(para) > max_lines:
        para = para[:max_lines - 1] + ["…（问题过长已折叠）"]
    body = ["? " + para[0]] + ["  " + line for line in para[1:]]
    if error:
        body.append("! " + str(error))
    body = [U.trunc(line, inner) for line in body]
    want_h = 2 + len(body) + (1 if labels else 0)
    cap = int(max_h) if max_h else want_h
    dlg = W.Dialog(
        title="",
        body="\n".join(body),
        buttons=[(str(i), str(lab)) for i, lab in enumerate(labels)],
        focused_button=int(sel or 0),
        tokens=ASK_TOKENS,
        width=width,
        button_fg="btn",
        # [2026-11-11 修·空按钮/尾部选项消失] 提问卡片的每个选项都必须
        # 「看得见 = 点得中」：9 个选项时旧版面只画前 7 枚，后两枚却仍能被
        # ←→ 选中并 Enter 提交；宽度差一点时还会画出 "[  ]" 空按钮。
        fit_buttons=True,
    )
    dw, dh = dlg.measure(width, max(3, min(cap, want_h)))
    rows = dlg.paint()
    btn_idx = dh - 2 if (labels and dh >= 3) else None
    spans = []
    if btn_idx is not None:
        # 与 Dialog 命中测试同源：内容区从列 2 起（竖线 + 空格）。
        # spans 首元素必须是**按钮文案**（tui_hit.ask_click_hit 按它取值）。
        spans = [(labels[int(cell["id"])], int(cell["id"]),
                  2 + cell["start"], 2 + cell["end"] - 1)
                 for cell in dlg._button_cells(dw)
                 if int(cell["id"]) < len(labels)
                 and cell.get("full", True)]
    return rows, spans, btn_idx
