# -*- coding: utf-8 -*-
"""256 色量化槽位求解器（L01）：把「多角色挤同一 xterm 槽」变成可断言的报告。

定位：分析工具，不是门禁
------------------------
本模块是**分析工具，不参与门禁**。``solve()`` 报告里的 ``ok`` / ``criteria``
只供人工判读，``ok=false`` **不阻塞任何流程**：没有 manifest 项、没有 gate
棘轮读它，也不会让任何测试套件因此变红。想接门禁请另开一条线加棘轮（例如
「light 残余冲突槽 ≤ N」），**不要**在本模块里偷偷放宽阈值去换 ``ok=true``。

为什么需要这一层
----------------
``cli/ui_spec._xterm`` / ``cli/color._rgb2xterm`` 只回答「一个 RGB 落到哪个
槽」，不回答「整张调色板落完之后，哪些角色在屏幕上已经分不出来」。light 主题
经明度镜像后，64 个前景角色只有 56 个唯一 RGB，量化到 xterm-256 后大量近黑
色被合并；只看「唯一槽数」会把「同一槽里挤了 7 个不同色相」这种信息损失
完全漏掉（7 色同槽与 1 色单槽的唯一槽数都是 1）。本模块给出一份同时含
**唯一槽数**、**冲突槽清单**、**最大同组色数**与**组内色相跨度**的结构化报告，
并在允许的微调范围内尝试消解冲突。

数字口径：两张 light 表不是同一个量
----------------------------------
本模块不生产颜色，只分析调用方给的集合。仓库里同时存在三张「light 侧」表，
唯一槽数是 27 还是 20 **取决于输入是哪一张**，不是同一个量的两种读数：

* **A** ``ui_spec._LIGHT_FG``（64 条显式 keyed 手调表）→ 56 唯一色 / **27 槽** /
  最大同组 8 / 全局跨度 40.7°。``LEGACY_BASELINE_SLOTS = 27`` 指的是这张表，
  ``BASELINE_PROVENANCE`` 也钉在这里。
* **B** ``runtime/tmp/slot_probe.py::light_p2``（``ui_spec.ROLES`` 的 64 个 dark
  基色 → HSL ``L' = 1 - L`` 明度镜像 → 按角色对比度下限 4.5 / 3.0 用
  ``light_floor`` 等比压暗）→ 56 唯一色 / **20 槽** / 最大同组 7 / 最大组内
  跨度 51.3°、全局跨度 62.9°。项目文档记的「light 56 唯一色 → 20 槽 / 最大组 7
  / 跨度 51.3°」是这张表（51.3° 是最大组内跨度，不是全局）。
* **C** 逐通道取反 ``255 - v``（本模块首版测试 fixture 的近似做法）→ 56 唯一色
  / **27 槽** / 最大同组 6 / 全局跨度 51.3°。

所以：**27 与 20 不同，因为输入集合不同**（A/C 对 B），不是同一个量的两个值；
A 的 27 与 C 的 27 也不是同一个量（最大同组 8 vs 6、跨度 40.7° vs 51.3°）。
「拿 A 的 27 当基线去要求 B」是口径错配：B 的 20 不是回归。

底色：A/B/C 的参考底都是 ``(230, 235, 242)``（``ui_spec._LIGHT_BG["canvas"]``，
与 ``tui_palette.THEMES["light"]["dbg"]`` 同值）。三张表**均不含**
``_SEL_TC_LIGHT``——那是 ``tui_frame`` 的选中底候选池（4 个浅色底），不是角色
前景色，不进入本模块的输入。

结果是启发式下界，不是最优解
----------------------------
``solve`` 是「按 |ΔL| 升序、逐槽逐个搬」的贪心。``order_sensitivity()`` 把
|ΔL| 升序、|ΔL| 降序、输入反转各跑一次并列输出——**这个并列是证据，不是装饰**：
三者同值只说明该启发式对本组排列不敏感，**不等于**这个数就是最优，也**不等于**
``stable`` 恒为 True。反例（常驻测试
``OrderSensitivityCounterexampleTest``）：三色同落槽 85，锚点 ``#5CF4B0``，
``m1=#60F4B0`` 可达 {48, 85, 231}、``m2=#58F4B0`` 只可达 {48, 85}；升序时
``m1`` 先取最近的 48，``m2`` 无槽可去 → 2 槽；降序时 ``m1`` 先取最远的 231，
``m2`` 取 48 → 3 槽。``stable=False``。可见「换排序」确实可能腾出槽，也可能
占掉槽，方向不定。

因此：**本模块给出的槽数是「该排序下的解」，是启发式下界，不是最优解。**
判断「还差多少」跑 ``order_sensitivity`` 与匹配上界；判断「还值不值得调排序」，
看残余冲突是不是「同一组近黑在生成端就已经并掉」——B 集合的答案就是后者。

可达上界的边集假设（25 这个数不带假设无法复核）
------------------------------------------------
要复算 B 集合的 25，必须同时说清「用哪个模型」。三种模型的答案差很多：

* **M1**：只允许同槽内两色互换（不改槽位）→ 上界 **20**，等于原始唯一槽数，
  互换本身不增槽，所以这个模型问不出「还能不能更多」。
* **M2**：每色只许去「原槽 ∪ 自身单步明度微调可达的槽」→ 上界 **25**。
  **本模块采用的模型**，也是 25 这个数的唯一口径。
* **M3**：任意色可去任意空槽 → 上界 **56**，退化成颜色数，无信息量。

M2 的构造：设 56 个唯一色集合 C、槽集合 S。对每色 ``c`` 定义 ``R(c) = {槽(c)} ∪
{槽(with_lightness(c, L±δ)) | δ ∈ lightness_steps，满足显示色相偏移 ≤2°、
对参考底对比度不下降}``；在二分图 ``G = (C, S, E)``、``E = {(c, s) | s ∈ R(c)}``
上求最大匹配，匹配数就是「C 能占多少不同槽」的上界。验证方法：在测试里复算
``|E|``、``|R(c)|`` 直方图与匹配数（``ReachabilityCeilingTest``），三个模型
分别断言 20 / 25 / 56，任何一项不符就说明口径变了。

为什么 M2 是上界而不是解：匹配允许**交换**（A 占 B 的原槽、B 移到别处），而
``solve`` 的 ``used`` 一开始就预置了全部原槽，任何色都不许落回任一原槽。所以
``solve`` ≤ 匹配上界恒成立；实测 B 是 24 ≤ 25（差 1），A 是 29 == 29（已最优）。
M2 不含「连锁搬运」——一色只走一步，与 ``solve`` 的单步规则一致；若允许连锁，
上界只会更高，27 仍然够不到（槽 16 的 7 色 ``|R(c)| == 1``，一步都走不了）。

``baseline_slots`` 必填，且 27 只属 A
-------------------------------------
``solve`` / ``order_sensitivity`` 的 ``baseline_slots`` 是**必填关键字参数**，
没有默认值。原因：27 是 ``ui_spec._LIGHT_FG``（集合 A）的唯一槽数，而
``light_p2``（集合 B）只有 20 槽；调用方拿 B 的色表套 A 的基线，
``criteria.unique_slots_at_least_baseline`` 必然判错，且这种错**不会报错**，
只会安静地给出一个假的 False。本模块也无法从裸 RGB 集合反推它来自哪张表，
所以不自动推导——**要哪个基线，调用方自己写**，报告里由
``criteria.baseline_provenance`` 记下它指的是哪张表。

只读复用
--------
槽号与槽 RGB 一律复用 ``ui_spec._xterm`` / ``ui_spec._xterm_rgb``（它们背后是
``cli/color`` 的唯一实现），对比度复用 ``ui_spec.contrast``；本模块不修改任何
既有模块，也不接管渲染。纯标准库、零第三方依赖。

微调规则
--------
两色落同一槽且色相族不同，或同槽色数超过上限时，保留离槽 RGB 最近的一个做
锚点，其余颜色**沿自身 HSL 色相轴**上下移动明度（H/S 不变，只改 L），重新量化，
取 |ΔL| 最小且满足下列条件的空闲槽：

* 显示色相偏移 ≤ ``max_hue_shift``（默认 2.0°）；
* 对参考底的对比度不下降（不拿可读性换槽位）；
* 目标槽未被任何颜色占用。

任一条件不满足就回退，并在 ``unresolved`` 里写明原因与各拒绝计数；绝不静默
合并，也不把「没解」报成「已解」。

报告全部是机器可读字段（角色名是数据、原因码是常量），不含面向用户的自然
语言，因此本模块不新增 i18n key；需要展示时由调用方按自己的多语言表翻译
``reason`` 等枚举值。
"""
from __future__ import annotations

import colorsys
import math
from collections.abc import Mapping

# ── 跨模块私有名依赖（改名先红）──────────────────────────────
# 本模块只经由下面这行依赖 ``ui_spec`` 的**私有名** ``_xterm``（槽号）与
# ``_xterm_rgb``（槽 RGB）。``ui_spec`` 一旦给它们改名，本模块会在 import 期 /
# 测试收集期直接坏（ImportError 或 AttributeError），不是静默错值。
# ``tests/tui_quantize_test.py::PrivateNameDependencyTest`` 用 ``hasattr`` 把这两个
# 名字钉住，改名时先于本模块变红。改名必须同步本文件：``slot_of`` 一处引用
# ``_xterm``、``rgb_of_slot`` 一处引用 ``_xterm_rgb``。
from . import ui_spec as U

# ═══════════════════════════════════════════════════════
# 一、常量
# ═══════════════════════════════════════════════════════

#: light 主题画布底（与 ``ui_spec._LIGHT_BG["canvas"]`` 同值），默认参考底。
LIGHT_CANVAS = (0xE6, 0xEB, 0xF2)

#: 旧手调表（light 明度镜像）的唯一槽数基线。求解结果不得低于它。
LEGACY_BASELINE_SLOTS = 27

#: 上面那个 27 属于哪张表。报告会原样带出，避免「同一个 27 被当成另一张表的读数」。
BASELINE_PROVENANCE = "ui_spec._LIGHT_FG"

#: 启发式候选步长的排序方式；``order_sensitivity`` 会两种都跑一遍。
LIGHTNESS_ORDERS = ("ascending", "descending")

#: xterm-256 中实际可用的索引范围（``_rgb2xterm`` 只输出 16..255）。
XTERM_MIN_SLOT = 16
XTERM_MAX_SLOT = 255

#: 一个槽最多容纳多少个唯一 RGB（默认 2；第 3 个起视为信息损失）。
DEFAULT_MAX_PER_SLOT = 2

#: 色相族宽度（度）；30° = 12 个族。
DEFAULT_FAMILY_WIDTH = 30.0

#: 单次微调允许的显示色相偏移上限（度）。
DEFAULT_MAX_HUE_SHIFT = 2.0

#: 明度轴候选步长（HSL 的 L，单位 %），按 |ΔL| 从小到大试。
DEFAULT_LIGHTNESS_STEPS = (2, 3, 4, 5, 6, 8, 10, 12, 16, 20, 24, 30, 36, 42)

#: 对比度比较的浮点容差。
CONTRAST_EPS = 1e-9

#: 无彩色判定阈值（HSL 饱和度低于它时色相无意义）。
NEUTRAL_SATURATION = 0.05


# ═══════════════════════════════════════════════════════
# 二、基础换算
# ═══════════════════════════════════════════════════════


def norm_rgb(rgb, what="rgb"):
    """校验并归一化 ``(r, g, b)``；非法值显式报错，不静默夹取。"""
    try:
        vals = tuple(rgb)
    except TypeError:
        raise ValueError("%s: expected an (r, g, b) tuple, got %r"
                         % (what, rgb)) from None
    if len(vals) != 3:
        raise ValueError("%s: expected 3 channels, got %d (%r)"
                         % (what, len(vals), rgb))
    out = []
    for ch in vals:
        if isinstance(ch, bool) or not isinstance(ch, int):
            raise ValueError("%s: channel must be int 0..255, got %r"
                             % (what, ch))
        if not 0 <= ch <= 255:
            raise ValueError("%s: channel out of range 0..255: %r"
                             % (what, ch))
        out.append(int(ch))
    return tuple(out)


def to_hex(rgb):
    """``(r, g, b)`` → ``#RRGGBB``（与 ``tui_palette.to_hex`` 同格式）。"""
    return "#%02X%02X%02X" % norm_rgb(rgb)


def slot_of(rgb):
    """RGB → xterm-256 槽号（复用 ``ui_spec._xterm`` 的唯一实现）。"""
    return int(U._xterm(norm_rgb(rgb)))


def rgb_of_slot(slot):
    """xterm-256 槽号 → 该槽实际显示的 RGB。"""
    slot = _norm_slot(slot)
    return tuple(int(c) for c in U._xterm_rgb(slot))


def _norm_slot(slot):
    if isinstance(slot, bool) or not isinstance(slot, int):
        raise ValueError("slot must be int %d..%d, got %r"
                         % (XTERM_MIN_SLOT, XTERM_MAX_SLOT, slot))
    if not XTERM_MIN_SLOT <= slot <= XTERM_MAX_SLOT:
        raise ValueError("slot out of range %d..%d: %d"
                         % (XTERM_MIN_SLOT, XTERM_MAX_SLOT, slot))
    return slot


def _hsl(rgb):
    return colorsys.rgb_to_hls(rgb[0] / 255.0, rgb[1] / 255.0, rgb[2] / 255.0)


def hue_deg(rgb):
    """HSL 色相（0..360）；饱和度低于阈值时返回 ``None``（色相无意义）。"""
    h, _l, s = _hsl(norm_rgb(rgb))
    if s < NEUTRAL_SATURATION:
        return None
    return float(h) * 360.0


def hue_family(rgb, width=DEFAULT_FAMILY_WIDTH):
    """色相族；无彩色返回 ``None``。"""
    width = _norm_width(width)
    hue = hue_deg(rgb)
    if hue is None:
        return None
    return int(hue // width)


def _norm_width(width):
    try:
        w = float(width)
    except (TypeError, ValueError):
        raise ValueError("hue family width must be a positive number, got %r"
                         % (width,)) from None
    if not math.isfinite(w) or w <= 0 or w > 360:
        raise ValueError("hue family width must be in (0, 360], got %r"
                         % (width,))
    return w


def hue_delta(a, b):
    """两色的循环色相差（度）；任一为无彩色时返回 0.0。"""
    ha, hb = hue_deg(a), hue_deg(b)
    if ha is None or hb is None:
        return 0.0
    d = abs(ha - hb) % 360.0
    return float(min(d, 360.0 - d))


def lightness(rgb):
    """CIELAB L\\*（0..100），复用 ``ui_spec.rel_lum`` 的相对亮度。"""
    y = U.rel_lum(norm_rgb(rgb))
    if y <= 0.008856:
        return 903.3 * y
    return 116.0 * (y ** (1.0 / 3.0)) - 16.0


def with_lightness(rgb, level):
    """保持 H/S 不变，把 HSL 明度换成 ``level``（0..1），返回新的 8bit RGB。"""
    rgb = norm_rgb(rgb)
    level = max(0.0, min(1.0, float(level)))
    h, _l, s = _hsl(rgb)
    r, g, b = colorsys.hls_to_rgb(h, level, s)
    return (int(round(r * 255)), int(round(g * 255)), int(round(b * 255)))


def contrast(a, b):
    """WCAG 对比度（复用 ``ui_spec.contrast``）。"""
    return U.contrast(norm_rgb(a), norm_rgb(b))


def hue_span(rgbs):
    """一组颜色的最大成对循环色相差；少于两个有彩色时返回 0.0。"""
    hues = [h for h in (hue_deg(rgb) for rgb in rgbs) if h is not None]
    if len(hues) < 2:
        return 0.0
    return max(min(abs(a - b) % 360.0, 360.0 - abs(a - b) % 360.0)
               for i, a in enumerate(hues) for b in hues[i + 1:])


# ═══════════════════════════════════════════════════════
# 三、输入归一化
# ═══════════════════════════════════════════════════════


def _normalize_colors(colors):
    """``{role: rgb}`` 或 ``[(role, rgb), ...]`` → 有序唯色表。

    返回 ``[(rgb, roles), ...]``，同一 RGB 的角色合并；输入顺序决定锚点顺序，
    保证同一输入两次求解结果一致。
    """
    if isinstance(colors, Mapping):
        items = list(colors.items())
    elif isinstance(colors, (str, bytes)):
        raise TypeError("colors must be a mapping or an iterable of "
                        "(role, rgb) pairs, not a string")
    else:
        try:
            items = list(colors)
        except TypeError:
            raise TypeError("colors must be iterable, got %r"
                            % (type(colors).__name__,)) from None
    merged = {}
    for item in items:
        try:
            role, rgb = item
        except (TypeError, ValueError):
            raise TypeError("each color must be a (role, rgb) pair, got %r"
                            % (item,)) from None
        if not isinstance(role, str) or not role:
            raise TypeError("role must be a non-empty string, got %r" % (role,))
        rgb = norm_rgb(rgb, "color %r" % role)
        merged.setdefault(rgb, []).append(role)
    return list(merged.items())


# ═══════════════════════════════════════════════════════
# 四、静态分析（不移动任何颜色）
# ═══════════════════════════════════════════════════════


def analyze(colors, max_per_slot=DEFAULT_MAX_PER_SLOT,
            family_width=DEFAULT_FAMILY_WIDTH):
    """只统计原始量化结果，不做任何微调。

    返回字段：``input_roles`` / ``unique_colors`` / ``unique_slots`` /
    ``theoretical_target`` / ``max_group_size`` / ``max_hue_span_deg`` /
    ``conflicts`` / ``assignments``。
    """
    max_per_slot = _norm_max_per_slot(max_per_slot)
    unique = _normalize_colors(colors)
    groups = _group_by_slot(unique)
    conflicts = _conflicts(groups, max_per_slot, family_width)
    return {
        "input_roles": sum(len(roles) for _rgb, roles in unique),
        "unique_colors": len(unique),
        "unique_slots": len(groups),
        "theoretical_target": _theoretical_target(len(unique)),
        "max_group_size": _max_group_size(groups),
        "max_hue_span_deg": _max_hue_span(groups),
        "conflicts": conflicts,
        "assignments": _assignments(unique, {}),
    }


def _norm_max_per_slot(value):
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError("max_per_slot must be an int >= 1, got %r" % (value,))
    return value


def _group_by_slot(unique):
    """``[(rgb, roles)]`` → ``{slot: [(rgb, roles)]}``（槽号升序）。"""
    groups = {}
    for rgb, roles in unique:
        groups.setdefault(slot_of(rgb), []).append((rgb, roles))
    return {slot: groups[slot] for slot in sorted(groups)}


def _conflicts(groups, max_per_slot, family_width):
    out = []
    for slot, members in groups.items():
        families = sorted({_family_key(rgb, family_width)
                           for rgb, _roles in members})
        if len(families) <= 1 and len(members) <= max_per_slot:
            continue
        out.append({
            "slot": slot,
            "count": len(members),
            "families": families,
            "hue_span_deg": round(hue_span([rgb for rgb, _r in members]), 1),
            "colors": [{
                "rgb": rgb,
                "hex": to_hex(rgb),
                "roles": list(roles),
                "hue_deg": _round_or_none(hue_deg(rgb)),
                "family": _family_key(rgb, family_width),
            } for rgb, roles in members],
        })
    return out


def _family_key(rgb, width):
    fam = hue_family(rgb, width)
    return -1 if fam is None else fam


def _round_or_none(value, digits=1):
    return None if value is None else round(float(value), digits)


def _max_group_size(groups):
    return max((len(members) for members in groups.values()), default=0)


def _max_hue_span(groups):
    if not groups:
        return 0.0
    return round(max(hue_span([rgb for rgb, _r in members])
                     for members in groups.values()), 1)


def _theoretical_target(unique_count):
    capacity = XTERM_MAX_SLOT - XTERM_MIN_SLOT + 1
    return min(int(unique_count), capacity)


def _assignments(unique, moved):
    rows = []
    for rgb, roles in unique:
        slot = moved.get(rgb, slot_of(rgb))
        rows.append({
            "rgb": rgb,
            "hex": to_hex(rgb),
            "roles": list(roles),
            "slot": slot,
            "slot_hex": to_hex(rgb_of_slot(slot)),
            "moved": rgb in moved,
        })
    return rows


# ═══════════════════════════════════════════════════════
# 五、求解
# ═══════════════════════════════════════════════════════


def solve(colors, bg=LIGHT_CANVAS, max_per_slot=DEFAULT_MAX_PER_SLOT,
          family_width=DEFAULT_FAMILY_WIDTH, max_hue_shift=DEFAULT_MAX_HUE_SHIFT,
          lightness_steps=DEFAULT_LIGHTNESS_STEPS, *,
          baseline_slots, lightness_order="ascending"):
    """量化 + 冲突消解，返回结构化报告。

    ``colors`` 形如 ``{role: rgb}`` 或 ``[(role, rgb), ...]``。
    ``bg`` 是计算对比度用的参考底色，默认 light 画布。

    ``baseline_slots`` **必填且无默认值**：27 只属 ``ui_spec._LIGHT_FG``（集合 A），
    ``light_p2``（集合 B）只有 20 槽。传错基线不会报错，只会让
    ``criteria.unique_slots_at_least_baseline`` 安静地给出一个假结果，所以这里
    强制调用方写明。

    这是**贪心启发式**：结果依赖 ``lightness_order`` 指定的候选步长顺序，因此
    报告里的 ``unique_slots`` 是「该排序下的解」，是启发式下界，不是最优解；
    ``lightness_order`` 会原样写进报告，供人判断这个数是在什么排序下得到的。
    同一输入 + 同一排序的结果完全确定（槽号升序、组内按到槽 RGB 的距离排序）。
    """
    bg = norm_rgb(bg, "bg")
    max_per_slot = _norm_max_per_slot(max_per_slot)
    family_width = _norm_width(family_width)
    max_hue_shift = _norm_max_hue_shift(max_hue_shift)
    steps = _norm_steps(lightness_steps)
    baseline_slots = _norm_baseline(baseline_slots)
    lightness_order = _norm_lightness_order(lightness_order)

    unique = _normalize_colors(colors)
    raw_groups = _group_by_slot(unique)
    used = set(raw_groups)
    moved = {}
    adjustments = []
    unresolved = []

    for slot, members in raw_groups.items():
        if not _needs_resolution(members, max_per_slot, family_width):
            continue
        anchor, movers = _pick_anchor(slot, members)
        for rgb, roles in movers:
            outcome, rejections = _try_move(
                rgb, slot, used, bg, max_hue_shift, steps, lightness_order)
            if outcome is None:
                unresolved.append({
                    "slot": slot,
                    "rgb": rgb,
                    "hex": to_hex(rgb),
                    "roles": list(roles),
                    "reason": "no_candidate_slot",
                    "rejections": rejections,
                })
                continue
            target, variant, metrics = outcome
            used.add(target)
            moved[rgb] = target
            adjustments.append(_adjustment_row(
                rgb, roles, slot, target, variant, metrics))

    final_groups = _final_groups(unique, moved)
    conflicts = _conflicts(final_groups, max_per_slot, family_width)
    report = {
        "ok": not conflicts,
        "background": to_hex(bg),
        "lightness_order": lightness_order,
        "input_roles": sum(len(roles) for _rgb, roles in unique),
        "unique_colors": len(unique),
        "raw_unique_slots": len(raw_groups),
        "unique_slots": len(final_groups),
        "theoretical_target": _theoretical_target(len(unique)),
        "max_group_size": _max_group_size(final_groups),
        "max_hue_span_deg": _max_hue_span(final_groups),
        "raw": analyze([(role, rgb) for rgb, roles in unique for role in roles],
                       max_per_slot, family_width),
        "conflicts": conflicts,
        "adjustments": adjustments,
        "unresolved": unresolved,
        "assignments": _assignments(unique, moved),
    }
    report["criteria"] = _criteria(report, adjustments, baseline_slots,
                                   max_per_slot, max_hue_shift)
    return report


def _norm_max_hue_shift(value):
    try:
        v = float(value)
    except (TypeError, ValueError):
        raise ValueError("max_hue_shift must be a number, got %r"
                         % (value,)) from None
    if not math.isfinite(v) or v < 0:
        raise ValueError("max_hue_shift must be >= 0, got %r" % (value,))
    return v


def _norm_baseline(value):
    if value is None:
        raise ValueError("baseline_slots is required: 27 belongs to "
                         "ui_spec._LIGHT_FG (set A), not to light_p2 (set B)")
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("baseline_slots must be an int >= 0, got %r"
                         % (value,))
    return value


def _norm_lightness_order(value):
    if value not in LIGHTNESS_ORDERS:
        raise ValueError("lightness_order must be one of %r, got %r"
                         % (LIGHTNESS_ORDERS, value))
    return value


def _norm_steps(steps):
    try:
        vals = tuple(float(s) for s in steps)
    except (TypeError, ValueError):
        raise ValueError("lightness_steps must be numbers, got %r"
                         % (steps,)) from None
    if not vals or any(not math.isfinite(s) or s <= 0 or s > 100 for s in vals):
        raise ValueError("lightness_steps must be in (0, 100], got %r"
                         % (steps,))
    return vals


def _needs_resolution(members, max_per_slot, family_width):
    families = {_family_key(rgb, family_width) for rgb, _roles in members}
    return len(families) > 1 or len(members) > max_per_slot


def _pick_anchor(slot, members):
    """锚点 = 离槽 RGB 最近的唯一色；其余按距离稳定排序（同距离按 RGB 字典序）。"""
    center = rgb_of_slot(slot)

    def distance(item):
        rgb = item[0]
        return sum((a - b) ** 2 for a, b in zip(rgb, center))

    ordered = sorted(members, key=lambda item: (distance(item), item[0]))
    return ordered[0], ordered[1:]


def _try_move(rgb, slot, used, bg, max_hue_shift, steps, order="ascending"):
    """沿同色相明度轴找最近的空闲槽；返回 ``(结果, 拒绝计数)``。

    结果 = ``(target_slot, variant_rgb, metrics)``；全部候选超限时返回
    ``(None, rejections)``，由调用方登记为未解。``order`` 决定 |ΔL| 的尝试
    方向：``ascending`` 由近到远，``descending`` 由远到近。这是**启发式**——
    换序可能腾出不同的槽，所以结果必须连同 ``order`` 一起读。
    """
    base_display = rgb_of_slot(slot)
    base_contrast = contrast(base_display, bg)
    _h, base_level, _s = _hsl(rgb)
    rejections = {"occupied": 0, "hue": 0, "contrast": 0, "out_of_range": 0}
    for delta in sorted(steps, reverse=(order == "descending")):
        for sign in _direction_order(bg):
            level = base_level + sign * delta / 100.0
            if not 0.0 <= level <= 1.0:
                rejections["out_of_range"] += 1
                continue
            variant = with_lightness(rgb, level)
            target = slot_of(variant)
            if target == slot or target in used:
                rejections["occupied"] += 1
                continue
            shown = rgb_of_slot(target)
            shift = hue_delta(shown, base_display)
            if shift > max_hue_shift:
                rejections["hue"] += 1
                continue
            ratio = contrast(shown, bg)
            if ratio + CONTRAST_EPS < base_contrast:
                rejections["contrast"] += 1
                continue
            return (target, variant, {
                "delta_l": lightness(variant) - lightness(rgb),
                "delta_hue_deg": shift,
                "delta_hue_axis_deg": hue_delta(variant, rgb),
                "contrast_before": base_contrast,
                "contrast_after": ratio,
                "lightness_offset": sign * delta,
            }), rejections
    return None, rejections


def _direction_order(bg):
    """先远离参考底（浅底先压暗、深底先提亮），再试反方向。"""
    if U.rel_lum(bg) > 0.5:
        return (-1, 1)
    return (1, -1)


def _adjustment_row(rgb, roles, slot, target, variant, metrics):
    row = {
        "rgb": rgb,
        "hex": to_hex(rgb),
        "roles": list(roles),
        "from_slot": slot,
        "to_slot": target,
        "from_hex": to_hex(rgb_of_slot(slot)),
        "to_hex": to_hex(rgb_of_slot(target)),
        "variant_hex": to_hex(variant),
    }
    row.update({k: round(float(v), 3) for k, v in metrics.items()})
    return row


def _final_groups(unique, moved):
    groups = {}
    for rgb, roles in unique:
        slot = moved.get(rgb, slot_of(rgb))
        groups.setdefault(slot, []).append((rgb, roles))
    return {slot: groups[slot] for slot in sorted(groups)}


def _criteria(report, adjustments, baseline_slots, max_per_slot, max_hue_shift):
    return {
        "baseline_slots": baseline_slots,
        "baseline_provenance": BASELINE_PROVENANCE,
        "theoretical_target": report["theoretical_target"],
        "unique_slots_at_least_baseline": (
            not report["unique_colors"]
            or report["unique_slots"] >= baseline_slots),
        "one_hue_family_per_slot": not any(
            len(conflict["families"]) > 1 for conflict in report["conflicts"]),
        "max_group_size_limited": report["max_group_size"] <= max_per_slot,
        "all_adjustments_hue_shift_within_limit": all(
            row["delta_hue_deg"] <= max_hue_shift + CONTRAST_EPS
            for row in adjustments),
        "all_adjustments_contrast_not_decreased": all(
            row["contrast_after"] + CONTRAST_EPS >= row["contrast_before"]
            for row in adjustments),
    }


# ═══════════════════════════════════════════════════════
# 六、顺序敏感实验（证明「这个槽数是这个排序下的槽数」）
# ═══════════════════════════════════════════════════════


def order_sensitivity(colors, bg=LIGHT_CANVAS,
                      max_per_slot=DEFAULT_MAX_PER_SLOT,
                      family_width=DEFAULT_FAMILY_WIDTH,
                      max_hue_shift=DEFAULT_MAX_HUE_SHIFT,
                      lightness_steps=DEFAULT_LIGHTNESS_STEPS, *,
                      baseline_slots):
    """正序 / 逆序各跑一次，把两个 ``unique_slots`` 并列输出。

    三个变体：

    * ``ascending`` —— 候选步长 |ΔL| 升序（``solve`` 的默认序）；
    * ``descending`` —— 候选步长 |ΔL| 降序；
    * ``input_reversed`` —— 输入角色顺序反转（候选序仍为升序）。

    返回 ``{"ascending": 摘要, "descending": 摘要, "input_reversed": 摘要,
    "stable": bool}``；每个摘要是 ``summary()`` 的数字摘要。``stable`` 只在
    三个变体的 ``unique_slots`` 完全相同时为 True。

    语义：``stable=True`` 只说明**该启发式对这组排列不敏感**，不说明这个槽数
    是最优，也不说明它对别的集合也稳定。反例：三色同落槽 85 时升序 2 槽、
    降序 3 槽、输入反转 2 槽，``stable=False``（见 ``OrderSensitivityCounterexampleTest``）。
    贪心停在同一处，也可能一起停在最优以下；要判最优需另算匹配上界。

    ``baseline_slots`` 必填（同 ``solve``）：27 只属集合 A，对集合 B 是错配口径。
    """
    kwargs = {
        "bg": bg,
        "max_per_slot": max_per_slot,
        "family_width": family_width,
        "max_hue_shift": max_hue_shift,
        "lightness_steps": lightness_steps,
        "baseline_slots": baseline_slots,
    }
    # 先物化再跑三次：否则迭代器/生成器会被第一次 solve 消费掉，后两次静默变空。
    if isinstance(colors, Mapping):
        pairs = list(colors.items())
    elif isinstance(colors, (str, bytes)):
        raise TypeError("colors must be a mapping or an iterable of "
                        "(role, rgb) pairs, not a string")
    else:
        try:
            pairs = list(colors)
        except TypeError:
            raise TypeError("colors must be iterable, got %r"
                            % (type(colors).__name__,)) from None
    forward = solve(pairs, lightness_order="ascending", **kwargs)
    backward = solve(pairs, lightness_order="descending", **kwargs)
    reversed_report = solve(list(reversed(pairs)), lightness_order="ascending",
                            **kwargs)
    out = {
        "ascending": summary(forward),
        "descending": summary(backward),
        "input_reversed": summary(reversed_report),
    }
    out["stable"] = len({row["unique_slots"] for row in out.values()
                         if isinstance(row, dict)}) == 1
    return out


# ═══════════════════════════════════════════════════════
# 七、辅助：把报告压成一行摘要（不含自然语言）
# ═══════════════════════════════════════════════════════


def summary(report):
    """报告的数字摘要：唯一槽/基线/理论目标/最大同组/冲突/调整数。"""
    return {
        "unique_slots": report["unique_slots"],
        "baseline_slots": report["criteria"]["baseline_slots"],
        "theoretical_target": report["theoretical_target"],
        "max_group_size": report["max_group_size"],
        "conflicts": len(report["conflicts"]),
        "adjustments": len(report["adjustments"]),
        "unresolved": len(report["unresolved"]),
    }
