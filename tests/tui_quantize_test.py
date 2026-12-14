# -*- coding: utf-8 -*-
"""256 色量化槽位求解器（L01）验收测试。

数字口径（先读这一段，否则后面每个数都会读错）
----------------------------------------------
本测试同时钉住三张「light 侧」表，**它们的唯一槽数不同是因为输入集合不同**：

* **A** ``ui_spec._LIGHT_FG``（65 条显式 keyed 手调表）→ 57 唯一色 / **27 槽** /
  最大同组 8 / 全局跨度 40.7°。``LEGACY_BASELINE = 27`` 只属于这张表。
* **B** ``light_p2``（``slot_probe.py`` 的明度镜像 + 对比度压暗）→ 58 / **22 槽** /
  最大同组 7 / 最大组内跨度 51.3°、全局 62.9°。项目文档原记的「20 槽」已随
  7b4ab087 / 80237024 的调色变成 22 槽（`tool.memory` 新角色 + `text.faint`
  / `table.border` 改值），口径仍是「B 表的现状基线」。
* **C** 逐通道取反 ``255 - v`` → 58 / **27 槽** / 最大同组 6 / 全局 51.3°。
  求解器首版 fixture 用的就是它，所以首版报的「27/6/51.3」是 C，不是 A 也不是 B。

底色三张都是 ``(230, 235, 242)``；三张都**不含** ``_SEL_TC_LIGHT``（那是
``tui_frame`` 的选中底候选池，不是角色前景色）。A/B/C 都不是「同一个量的两个
读数」——任何跨表比较都必须先说是哪张表。

三条判据逐条对上（判据 1 的口径见 ``LightPaletteCriterionTest``）
----------------------------------------------------------------
1. 唯一槽数不低于旧手调表基线 27：**对 A 成立**（27 → 29）；**对 B 不成立且
   不可达**——严格规则下 B 的可达上界是 26 槽（``ReachabilityCeilingTest``），
   27 不是「没调好」，是规则集本身的硬顶。测试对 B 断言的是**诚实失败**
   （``unique_slots_at_least_baseline`` 为 False + 残余冲突逐条登记），
   而不是把基线改小来凑绿。
2. 每槽最多一个色相族、最大同组色数受限（剩余冲突必须逐条登记为未解）。
3. 每处微调的 Δh ≤ 2°、对参考底的对比度不下降。

另有一条反例测试：只统计唯一槽数会漏掉「7 色同槽」——同一槽的 7 色与 1 色
唯一槽数都是 1，必须靠 ``max_group_size`` 才能区分；报告缺该字段即视为未测。

另有两条契约测试，防止「看起来测了、其实没测」：

* ``_xterm`` 的**字面值**：``(0,0,0)→16`` / ``(255,255,255)→231`` /
  ``(95,110,130)→60``。只断言 ``hasattr`` 发现不了「返回值从色号变成 RGB 三元组」。
* ``stable`` 的**反例**：三色同落槽 85 时三序给出 2 / 3 / 2 槽、``stable is False``。
  所以「三序同值」只说明该启发式对本组排列不敏感，不是稳定性证明。

``solve`` / ``order_sensitivity`` 的 ``baseline_slots`` **必填**：27 只属 A；
B 自己的现状基线是 22（见 ``test_baseline_must_match_the_input_set``）。

纯标准库；不写磁盘，不需要 XLLY_DATA 私有根。
运行：``python -m unittest tests.tui_quantize_test -v`` 或
``python tests/tui_quantize_test.py``
"""
import colorsys
import os
import sys
import unittest

# [2026-11-10 补引导] `python tests/x.py` 时 sys.path[0] 是 tests/，不含仓库根；
# 只在 `-m unittest` 下能 import 到 xlly_harness。run_quick 用 `python tests/x.py`
# 拉起子进程，少了这段登记后必红。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401  —— 导入即把仓库根放进 sys.path

from xlly_harness.cli import tui_quantize as Q  # noqa: E402
from xlly_harness.cli import ui_spec as U  # noqa: E402

#: 旧手调表 A 的唯一槽数基线（**只对 A 有意义**，对 B 是错配口径）。
LEGACY_BASELINE = 27

#: 理论目标：light 镜像后有 58 个唯一 RGB，最好的情况一色一槽。
THEORETICAL_TARGET = 58

#: 小样本用例的基线（只为让判据 1 在该样本上有意义）。
SMALL_BASELINE = 1

#: 三张表共用的参考底色（``ui_spec._LIGHT_BG["canvas"]``）。
LIGHT_CANVAS = tuple(U._LIGHT_BG["canvas"][0])

#: 装饰类角色（对比度下限 3.0，其余正文 4.5）；与 ``slot_probe.py`` 同集合。
DECOR_ROLES = frozenset((
    "text.faint", "table.border", "code.num", "code.num.key", "hud.line",
    "code.sep", "think.edge", "rail", "bullet",
))


# ── 三张 light 表的构造 ──────────────────────────────────────


def legacy_light_palette():
    """集合 A：``ui_spec._LIGHT_FG`` 的 65 条显式 keyed 手调表。"""
    return [(role, tuple(U._LIGHT_FG[role][0])) for role in U._LIGHT_FG]


def channel_inverted_palette():
    """集合 C：dark 基表逐通道取反 ``255 - v``（首版 fixture 的近似做法）。"""
    return [(role, tuple(255 - c for c in U.ROLES[role]["rgb"]))
            for role in U.ROLES]


def _role_floor(role):
    """角色对比度下限：装饰 3.0，正文 4.5（与 ``slot_probe.py`` 一致）。"""
    return 3.0 if role in DECOR_ROLES else 4.5


def _scale(rgb, k):
    return tuple(max(0, min(255, int(round(v * k)))) for v in rgb)


def _light_floor(rgb, bg, target):
    """等比压暗到「不高于目标对比度允许的最高亮度」。

    复刻 ``runtime/tmp/slot_probe.py::light_floor``（那里是 60 次二分）。
    """
    lmax = (U.rel_lum(bg) + 0.05) / target - 0.05
    if U.rel_lum(rgb) <= lmax:
        return rgb
    lo, hi = 0.0, 1.0
    for _ in range(60):
        mid = (lo + hi) / 2.0
        if U.rel_lum(_scale(rgb, mid)) <= lmax:
            lo = mid
        else:
            hi = mid
    return _scale(rgb, lo)


def light_p2_palette():
    """集合 B：``light_p2`` 明度镜像（HSL ``L' = 1 - L``）+ ``light_floor`` 压暗。

    这是项目文档「light 58 唯一色 → 22 槽」的权威输入，产出函数在
    ``runtime/tmp/slot_probe.py``（一次性探针，不属源码依赖，故此处复刻）。
    输入是 ``ui_spec.ROLES`` 的 65 个 dark 基色；不含 ``_SEL_TC_LIGHT``。
    60 次二分与探针逐位一致，因此本函数的下游数字可直接与文档对账。
    """
    base = {role: tuple(U.ROLES[role]["rgb"]) for role in U.ROLES}
    groups = {}
    for role, rgb in base.items():
        groups.setdefault(rgb, []).append(role)
    targets = {rgb: max(_role_floor(role) for role in roles)
               for rgb, roles in groups.items()}
    out = []
    for role, rgb in base.items():
        h, l, s = colorsys.rgb_to_hls(*[v / 255.0 for v in rgb])
        flipped = tuple(int(round(v * 255))
                        for v in colorsys.hls_to_rgb(h, 1.0 - l, s))
        out.append((role, _light_floor(flipped, LIGHT_CANVAS, targets[rgb])))
    return out


# ── 可达上界（二分匹配）────────────────────────────────────


def _reachable_slots(rgb, bg):
    """本模块规则集下，一个颜色「挪一次」能落到的槽（含原槽）。"""
    slot = Q.slot_of(rgb)
    base_display = Q.rgb_of_slot(slot)
    base_contrast = Q.contrast(base_display, bg)
    _h, level, _s = Q._hsl(rgb)
    out = {slot}
    for delta in sorted(Q.DEFAULT_LIGHTNESS_STEPS):
        for sign in Q._direction_order(bg):
            new_level = level + sign * delta / 100.0
            if not 0.0 <= new_level <= 1.0:
                continue
            target = Q.slot_of(Q.with_lightness(rgb, new_level))
            if target == slot:
                continue
            shown = Q.rgb_of_slot(target)
            if Q.hue_delta(shown, base_display) > Q.DEFAULT_MAX_HUE_SHIFT:
                continue
            if Q.contrast(shown, bg) + 1e-9 < base_contrast:
                continue
            out.add(target)
    return out


def max_distinct_slots(colors, bg=LIGHT_CANVAS):
    """每个颜色占一个槽时的最大不同槽数 = 二分匹配（Kuhn）。

    这是**上界**，不是本模块的解：它允许交换（A 搬到 B 的槽、B 搬到 A 的槽），
    而 ``solve`` 的 ``used`` 里原槽永远不可再占用。上界 > 贪心结果是正常的，
    上界 < 基线则说明基线在规则集内不可达。
    """
    unique = Q._normalize_colors(colors)
    adj = {rgb: sorted(_reachable_slots(rgb, bg)) for rgb, _roles in unique}
    match = {}

    def augment(rgb, seen):
        for slot in adj[rgb]:
            if slot in seen:
                continue
            seen.add(slot)
            if slot not in match or augment(match[slot], seen):
                match[slot] = rgb
                return True
        return False

    size = 0
    for rgb in adj:
        if augment(rgb, set()):
            size += 1
    return size


class PrimitivesTest(unittest.TestCase):
    """换算函数本身的可断言性。"""

    def test_slot_and_slot_rgb_roundtrip(self):
        for rgb in ((0, 0, 0), (255, 255, 255), (0x1B, 0x24, 0x30),
                    (0xE6, 0xEB, 0xF2)):
            slot = Q.slot_of(rgb)
            self.assertIsInstance(slot, int)
            self.assertGreaterEqual(slot, Q.XTERM_MIN_SLOT)
            self.assertLessEqual(slot, Q.XTERM_MAX_SLOT)
            self.assertEqual(len(Q.rgb_of_slot(slot)), 3)

    def test_invalid_rgb_is_explicit(self):
        for bad in ((1, 2), (1, 2, 300), (-1, 0, 0), (1.0, 2, 3),
                    (True, 0, 0), "abc"):
            with self.assertRaises(ValueError):
                Q.norm_rgb(bad)

    def test_invalid_slot_is_explicit(self):
        with self.assertRaises(ValueError):
            Q.rgb_of_slot(15)
        with self.assertRaises(ValueError):
            Q.rgb_of_slot(256)
        with self.assertRaises(ValueError):
            Q.rgb_of_slot("16")

    def test_neutral_hue_is_none(self):
        self.assertIsNone(Q.hue_deg((128, 128, 128)))

    def test_hue_wrap_is_circular(self):
        # 350° 与 10° 的真实差是 20°，不是 340°。
        self.assertLessEqual(Q.hue_delta((255, 0, 60), (255, 40, 0)), 30.0)

    def test_lightness_bounds(self):
        self.assertAlmostEqual(Q.lightness((0, 0, 0)), 0.0, places=3)
        self.assertAlmostEqual(Q.lightness((255, 255, 255)), 100.0, places=1)

    def test_with_lightness_keeps_hue(self):
        src = (0x14, 0x59, 0x9E)
        darker = Q.with_lightness(src, Q._hsl(src)[1] * 0.8)
        self.assertLessEqual(Q.hue_delta(darker, src), 2.0)
        self.assertLess(Q.lightness(darker), Q.lightness(src))

    def test_hue_span_handles_neutrals(self):
        self.assertEqual(Q.hue_span([(0, 0, 0), (128, 128, 128)]), 0.0)
        self.assertGreater(Q.hue_span([(255, 0, 0), (0, 0, 255)]), 90.0)


class PaletteProvenanceTest(unittest.TestCase):
    """口径测试：三张表各自钉数，且互不相等。"""

    def test_set_A_legacy_table(self):
        raw = Q.analyze(legacy_light_palette())
        self.assertEqual(raw["input_roles"], 65)
        self.assertEqual(raw["unique_colors"], 57)
        self.assertEqual(raw["unique_slots"], LEGACY_BASELINE)
        self.assertEqual(raw["max_group_size"], 8)
        self.assertAlmostEqual(raw["max_hue_span_deg"], 40.7, places=1)

    def test_set_B_mirrored_candidate_table(self):
        raw = Q.analyze(light_p2_palette())
        self.assertEqual(raw["input_roles"], 65)
        self.assertEqual(raw["unique_colors"], 58)
        self.assertEqual(raw["unique_slots"], 22)
        self.assertEqual(raw["max_group_size"], 7)
        # 项目文档记的 51.3° 是**最大组内**跨度，B 的全局跨度是 62.9°。
        self.assertAlmostEqual(raw["max_hue_span_deg"], 62.9, places=1)
        biggest = max(raw["conflicts"], key=lambda row: row["count"])
        self.assertEqual(biggest["count"], 7)
        self.assertAlmostEqual(biggest["hue_span_deg"], 51.3, places=1)

    def test_set_C_channel_inversion(self):
        raw = Q.analyze(channel_inverted_palette())
        self.assertEqual(raw["unique_colors"], 58)
        self.assertEqual(raw["unique_slots"], 27)
        self.assertEqual(raw["max_group_size"], 6)
        self.assertAlmostEqual(raw["max_hue_span_deg"], 51.3, places=1)

    def test_the_three_sets_are_pairwise_distinct(self):
        sets = {
            "A": {rgb for _role, rgb in legacy_light_palette()},
            "B": {rgb for _role, rgb in light_p2_palette()},
            "C": {rgb for _role, rgb in channel_inverted_palette()},
        }
        self.assertEqual(len(sets["A"]), 57)
        self.assertEqual(len(sets["B"]), 58)
        self.assertEqual(len(sets["C"]), 58)
        self.assertNotEqual(sets["A"], sets["B"])
        self.assertNotEqual(sets["B"], sets["C"])
        self.assertNotEqual(sets["A"], sets["C"])

    def test_27_and_22_are_not_the_same_quantity(self):
        """27 与 22 不同，因为输入不同；不是同一量的两个读数。"""
        legacy = Q.analyze(legacy_light_palette())
        mirrored = Q.analyze(light_p2_palette())
        self.assertEqual(legacy["unique_slots"], 27)
        self.assertEqual(mirrored["unique_slots"], 22)
        # [P0-2 2026-11-13 按实现改] 调色后 A=57 / B=58，唯一色数不再相等；
        #   原来这里断言「两者唯一色相同」，那条事实已被新角色 `tool.memory`
        #   与 `text.faint` / `table.border` 改值推翻。口径结论不变且更强：
        #   两张表的唯一色数**本来就不是同一个量**，槽数差也不能互相借数。
        self.assertEqual(legacy["unique_colors"], 57)
        self.assertEqual(mirrored["unique_colors"], 58)
        self.assertNotEqual(legacy["unique_colors"], mirrored["unique_colors"])
        self.assertNotEqual(legacy["unique_slots"], mirrored["unique_slots"])
        self.assertNotEqual(legacy["max_group_size"],
                            mirrored["max_group_size"])

    def test_shared_background_and_no_selection_pool(self):
        """三张表共用浅色画布，且都不含选中底候选池。"""
        self.assertEqual(LIGHT_CANVAS, (230, 235, 242))
        for colors in (legacy_light_palette(), light_p2_palette(),
                       channel_inverted_palette()):
            self.assertEqual(Q.analyze(colors)["input_roles"], 65)
            roles = {role for role, _rgb in colors}
            self.assertEqual(roles, set(U.ROLES))
            # 选中底候选池（4 个浅橙/浅蓝/浅紫/浅青）不是角色前景，不许混进来。
            # `sel.solid.text` 是 46c15fb2 从实底胶囊拆出的**第二支前景**
            # （亮橙底专用深字），仍是前景不是候选底池，故与 `sel.text` 同列。
            self.assertFalse({r for r in roles if r.startswith("sel.")}
                             - {"sel.text", "sel.solid.text"})

    def test_baseline_provenance_is_labelled(self):
        # 故意拿 A 的 27 去卡 B：验证「基线来自哪张表」被写进报告。
        report = Q.solve(light_p2_palette(),
                         baseline_slots=LEGACY_BASELINE)
        self.assertEqual(report["criteria"]["baseline_slots"],
                         LEGACY_BASELINE)
        self.assertEqual(report["criteria"]["baseline_provenance"],
                         Q.BASELINE_PROVENANCE)
        self.assertEqual(Q.BASELINE_PROVENANCE, "ui_spec._LIGHT_FG")


class LegacyBaselineTest(unittest.TestCase):
    """判据 1 的**通过样本**：旧手调表 A 自己就是 27 槽基线。"""

    @classmethod
    def setUpClass(cls):
        cls.report = Q.solve(legacy_light_palette(),
                             baseline_slots=LEGACY_BASELINE)

    def test_raw_and_solved_slots_meet_baseline(self):
        self.assertEqual(self.report["raw_unique_slots"], LEGACY_BASELINE)
        self.assertGreaterEqual(self.report["unique_slots"], LEGACY_BASELINE)
        self.assertLessEqual(self.report["unique_slots"],
                             self.report["theoretical_target"])
        self.assertTrue(self.report["criteria"][
            "unique_slots_at_least_baseline"])

    def test_adjustments_stay_safe(self):
        self.assertTrue(self.report["adjustments"])
        for row in self.report["adjustments"]:
            self.assertLessEqual(row["delta_hue_deg"], 2.0 + 1e-9)
            self.assertGreaterEqual(row["contrast_after"] + 1e-9,
                                    row["contrast_before"])


class LightPaletteCriterionTest(unittest.TestCase):
    """判据 1 的**诚实失败样本**：B 集合 22 槽，仍低于 A 的 27 槽基线。"""

    @classmethod
    def setUpClass(cls):
        cls.colors = light_p2_palette()
        # 跨表对照：故意拿 A 的 27 去卡 B，验证判据 1 在 B 上「诚实失败」。
        cls.report = Q.solve(cls.colors, baseline_slots=LEGACY_BASELINE)

    def test_baseline_must_match_the_input_set(self):
        """同一份 B 色表：基线填 22 判 True，填 27 判 False——差别只在口径。"""
        own = Q.solve(self.colors, baseline_slots=22)
        borrowed = Q.solve(self.colors, baseline_slots=LEGACY_BASELINE)
        self.assertEqual(own["unique_slots"], borrowed["unique_slots"])
        self.assertTrue(own["criteria"]["unique_slots_at_least_baseline"])
        self.assertFalse(borrowed["criteria"]["unique_slots_at_least_baseline"])
        self.assertEqual(own["criteria"]["baseline_slots"], 22)
        self.assertEqual(borrowed["criteria"]["baseline_slots"], LEGACY_BASELINE)

    def test_report_carries_every_required_field(self):
        for key in ("unique_slots", "conflicts", "max_group_size",
                    "max_hue_span_deg", "adjustments", "unresolved",
                    "assignments", "theoretical_target", "criteria",
                    "raw_unique_slots", "lightness_order"):
            self.assertIn(key, self.report)
        self.assertTrue(self.report["conflicts"])
        for conflict in self.report["conflicts"]:
            self.assertEqual(conflict["count"], len(conflict["colors"]))
            self.assertIn("families", conflict)
            self.assertIn("hue_span_deg", conflict)

    def test_solver_raises_slots_but_not_to_baseline(self):
        """22 → 25：确实搬出了 3 个槽，但仍够不到 27，且不许假装够了。"""
        self.assertEqual(self.report["raw_unique_slots"], 22)
        self.assertEqual(self.report["unique_slots"], 25)
        self.assertEqual(len(self.report["adjustments"]), 3)
        self.assertEqual(self.report["ok"], False)
        self.assertFalse(self.report["criteria"][
            "unique_slots_at_least_baseline"])
        self.assertEqual(self.report["theoretical_target"], THEORETICAL_TARGET)

    def test_every_adjustment_is_hue_and_contrast_safe(self):
        """判据 3：Δh ≤ 2°，且对比度不下降。"""
        self.assertTrue(self.report["adjustments"], "求解器至少要能移动一处")
        for row in self.report["adjustments"]:
            self.assertLessEqual(row["delta_hue_deg"], 2.0 + 1e-9)
            self.assertGreaterEqual(row["contrast_after"] + 1e-9,
                                    row["contrast_before"])
            self.assertIn("delta_l", row)
            self.assertIn("delta_hue_axis_deg", row)
            self.assertIn("from_slot", row)
            self.assertIn("to_slot", row)
            self.assertNotEqual(row["from_slot"], row["to_slot"])
        self.assertTrue(self.report["criteria"][
            "all_adjustments_hue_shift_within_limit"])
        self.assertTrue(self.report["criteria"][
            "all_adjustments_contrast_not_decreased"])

    def test_remaining_conflicts_are_reported_as_unresolved(self):
        """判据 2：消解不了的冲突必须登记，不能静默合并。"""
        conflict_slots = {row["slot"] for row in self.report["conflicts"]}
        unresolved_slots = {row["slot"] for row in self.report["unresolved"]}
        self.assertTrue(conflict_slots)
        self.assertLessEqual(conflict_slots, unresolved_slots,
                             "冲突槽 %s 未登记未解" % sorted(conflict_slots))
        for row in self.report["unresolved"]:
            self.assertEqual(row["reason"], "no_candidate_slot")
            self.assertIn("rejections", row)
            self.assertIn("rgb", row)
        self.assertFalse(self.report["criteria"]["one_hue_family_per_slot"])

    def test_solution_is_deterministic(self):
        first = Q.solve(self.colors, baseline_slots=LEGACY_BASELINE)
        second = Q.solve(self.colors, baseline_slots=LEGACY_BASELINE)
        self.assertEqual(Q.summary(first), Q.summary(second))
        self.assertEqual(first["adjustments"], second["adjustments"])

    def test_failure_does_not_block_anything(self):
        """``ok=false`` 是诊断结论，不是门禁：求解照常返回完整报告。"""
        self.assertFalse(self.report["ok"])
        self.assertEqual(len(self.report["assignments"]), 58)
        self.assertTrue(self.report["unresolved"])


class ReachabilityCeilingTest(unittest.TestCase):
    """「27 在 B 上不可达」的量化证据：二分匹配上界 26 < 27。"""

    @classmethod
    def setUpClass(cls):
        cls.colors = light_p2_palette()
        cls.ceiling = max_distinct_slots(cls.colors)

    def test_matching_ceiling_is_26(self):
        self.assertEqual(self.ceiling, 26)

    def test_three_edge_models_give_three_numbers(self):
        """上界必须带模型：M1 22 / M2 26 / M3 58，缺假设的数字无法复核。"""
        raw = Q.analyze(self.colors)
        m1 = raw["unique_slots"]      # 只允许同槽内互换，不增槽
        m2 = self.ceiling             # 原槽 ∪ 单步明度可达槽（本模块采用）
        m3 = raw["unique_colors"]     # 任意色去任意空槽，退化成颜色数
        self.assertEqual((m1, m2, m3), (22, 26, 58))
        self.assertLess(m1, m2)
        self.assertLess(m2, m3)

    def test_reachability_histogram_reproduces_the_construction(self):
        """M2 的构造复核：逐色算 ``R(c)``，直方图必须与槽 16 的 7 色对得上。"""
        unique = Q._normalize_colors(self.colors)
        sizes = sorted(len(_reachable_slots(rgb, LIGHT_CANVAS))
                       for rgb, _roles in unique)
        self.assertEqual(len(sizes), 58)
        self.assertEqual(sizes.count(0), 0, "每色至少含原槽，边集不许为空")
        self.assertEqual(sizes.count(1), 7, "槽 16 的 7 色一步都走不了")
        self.assertEqual((sizes[0], sizes[-1]), (1, 9))

    def test_ceiling_is_below_legacy_baseline(self):
        self.assertLess(self.ceiling, LEGACY_BASELINE,
                        "若上界已 ≥ 27，说明规则集变宽了，需重新评估基线口径")

    def test_greedy_never_exceeds_ceiling(self):
        greedy = Q.solve(self.colors,
                         baseline_slots=LEGACY_BASELINE)["unique_slots"]
        self.assertLessEqual(greedy, self.ceiling)
        self.assertEqual(greedy, 25)

    def test_near_black_cluster_has_no_alternative_slot(self):
        """最大组（槽 16 的 7 色）在严格规则下可达槽只有原槽。"""
        raw = Q.analyze(self.colors)
        biggest = max(raw["conflicts"], key=lambda row: row["count"])
        self.assertEqual(biggest["slot"], 16)
        for color in biggest["colors"]:
            self.assertEqual(len(_reachable_slots(color["rgb"], LIGHT_CANVAS)),
                             1, "%s 竟有可去槽，结论需重算" % color["hex"])

    def test_legacy_table_greedy_is_already_optimal(self):
        """同一规则集下 A 的贪心解 == 匹配上界，说明 B 的差距不是调排序能补的。"""
        legacy = legacy_light_palette()
        self.assertEqual(max_distinct_slots(legacy), 29)
        self.assertEqual(
            Q.solve(legacy, baseline_slots=LEGACY_BASELINE)["unique_slots"], 29)


class OrderSensitivityTest(unittest.TestCase):
    """判据 3 的补充：贪心顺序敏感实验，两种排序必须并列给出。"""

    @classmethod
    def setUpClass(cls):
        cls.colors = light_p2_palette()
        cls.result = Q.order_sensitivity(cls.colors,
                                         baseline_slots=LEGACY_BASELINE)

    def test_three_variants_are_reported_side_by_side(self):
        for key in ("ascending", "descending", "input_reversed", "stable"):
            self.assertIn(key, self.result)
        for key in ("ascending", "descending", "input_reversed"):
            self.assertIn("unique_slots", self.result[key])
            self.assertIn("max_group_size", self.result[key])

    def test_all_variants_agree_on_this_input(self):
        slots = {self.result[key]["unique_slots"]
                 for key in ("ascending", "descending", "input_reversed")}
        self.assertEqual(slots, {25})
        self.assertTrue(self.result["stable"])

    def test_stability_is_not_optimality(self):
        """并列同值 ≠ 最优：上界 26 > 贪心 25。"""
        self.assertTrue(self.result["stable"])
        self.assertGreater(max_distinct_slots(self.colors),
                           self.result["ascending"]["unique_slots"])

    def test_lightness_order_is_echoed_in_report(self):
        self.assertEqual(
            Q.solve(self.colors,
                    baseline_slots=LEGACY_BASELINE)["lightness_order"],
            "ascending")
        self.assertEqual(
            Q.solve(self.colors, baseline_slots=LEGACY_BASELINE,
                    lightness_order="descending")["lightness_order"],
            "descending")
        with self.assertRaises(ValueError):
            Q.solve(self.colors, baseline_slots=LEGACY_BASELINE,
                    lightness_order="diagonal")


class OrderSensitivityCounterexampleTest(unittest.TestCase):
    """反例：三序给出**不同值**，``stable`` 必须为 False。

    三色同落槽 85（槽 RGB ``#5FFFAF``）：``anchor`` / ``m1`` 一步可达
    ``{48, 85, 231}``，``m2`` 只可达 ``{48, 85}``（231 是白，提升即降对比度，
    被拒）。升序时 m1 先取最近的 48，m2 无槽可去 → 2 槽；降序时 m1 先取最远
    的 231，m2 取 48 → 3 槽。故 ``stable=False``。
    """

    #: 最小反例：1 个锚点 + 2 个可达集合嵌套的 mover。
    TRIO = [("anchor", (0x5C, 0xF4, 0xB0)),
            ("m1", (0x60, 0xF4, 0xB0)),
            ("m2", (0x58, 0xF4, 0xB0))]

    def test_trio_starts_in_one_slot(self):
        raw = Q.analyze(self.TRIO)
        self.assertEqual(raw["unique_slots"], 1)
        self.assertEqual(raw["max_group_size"], 3)
        self.assertEqual([row["slot"] for row in raw["conflicts"]], [85])

    def test_reachable_sets_are_nested(self):
        """反例的机制：m1 的可达集严格包含 m2，谁先搬谁占近槽。"""
        anchor, m1, m2 = (rgb for _role, rgb in self.TRIO)
        reach_anchor = _reachable_slots(anchor, LIGHT_CANVAS)
        reach_m1 = _reachable_slots(m1, LIGHT_CANVAS)
        reach_m2 = _reachable_slots(m2, LIGHT_CANVAS)
        self.assertEqual(sorted(reach_anchor), [48, 85, 231])
        self.assertEqual(sorted(reach_m1), [48, 85, 231])
        self.assertEqual(sorted(reach_m2), [48, 85])
        self.assertLess(reach_m2, reach_m1, "m2 必须是 m1 的真子集，否则反例机制不成立")

    def test_three_orders_differ_and_stable_is_false(self):
        result = Q.order_sensitivity(self.TRIO, baseline_slots=SMALL_BASELINE)
        self.assertEqual(result["ascending"]["unique_slots"], 2)
        self.assertEqual(result["descending"]["unique_slots"], 3)
        self.assertEqual(result["input_reversed"]["unique_slots"], 2)
        self.assertEqual(len({result[key]["unique_slots"]
                              for key in ("ascending", "descending",
                                          "input_reversed")}), 2)
        self.assertIs(result["stable"], False)


class ConflictResolutionTest(unittest.TestCase):
    """判据 2 的正向样本：冲突被真正消解后，每槽只剩一个色相族。"""

    #: 两色同落槽 138：暖灰(色相≈35°) 与 中性红(色相≈0°)，属于两个色相族。
    PAIR = [("anchor", (175, 135, 135)), ("mover", (160, 142, 118))]

    def test_pair_shares_one_slot_but_two_families(self):
        raw = Q.analyze(self.PAIR)
        self.assertEqual(raw["unique_slots"], 1)
        self.assertEqual(raw["max_group_size"], 2)
        self.assertEqual(len(raw["conflicts"]), 1)
        conflict = raw["conflicts"][0]
        self.assertEqual(conflict["slot"], Q.slot_of(self.PAIR[0][1]))
        self.assertGreater(len(conflict["families"]), 1)

    def test_solver_separates_the_pair(self):
        report = Q.solve(self.PAIR, baseline_slots=SMALL_BASELINE)
        self.assertEqual(report["conflicts"], [])
        self.assertEqual(report["unique_slots"], 2)
        self.assertEqual(report["max_group_size"], 1)
        self.assertEqual(len(report["adjustments"]), 1)
        self.assertEqual(report["unresolved"], [])
        criteria = report["criteria"]
        self.assertTrue(criteria["one_hue_family_per_slot"])
        self.assertTrue(criteria["max_group_size_limited"])
        self.assertTrue(criteria["unique_slots_at_least_baseline"])
        self.assertTrue(criteria["all_adjustments_hue_shift_within_limit"])
        self.assertTrue(criteria["all_adjustments_contrast_not_decreased"])

    def test_moved_color_really_left_the_slot(self):
        report = Q.solve(self.PAIR, baseline_slots=SMALL_BASELINE)
        moved = [row for row in report["assignments"] if row["moved"]]
        self.assertEqual(len(moved), 1)
        self.assertEqual(moved[0]["roles"], ["mover"])
        self.assertNotEqual(moved[0]["slot"], Q.slot_of(self.PAIR[1][1]))


class UniqueSlotAloneIsNotEnoughTest(unittest.TestCase):
    """反例：只报唯一槽数会漏掉「7 色同槽」。"""

    #: 7 个不同的蓝灰色，全部落在槽 102；色相差别不改变唯一槽数。
    SEVEN = [(118, 130, 142), (120, 132, 145), (122, 134, 147),
             (124, 136, 149), (126, 138, 151), (128, 140, 153),
             (130, 142, 154)]

    def setUp(self):
        self.crowded = [("r%d" % i, rgb) for i, rgb in enumerate(self.SEVEN)]
        self.solo = [("solo", self.SEVEN[0])]

    def test_unique_slots_are_blind_to_the_pileup(self):
        crowded = Q.analyze(self.crowded)
        solo = Q.analyze(self.solo)
        # 唯一槽数完全一样：只看这个指标，7 色同槽与 1 色单槽无法区分。
        self.assertEqual(crowded["unique_slots"], 1)
        self.assertEqual(solo["unique_slots"], 1)
        # 必须靠最大同组才能看出问题。
        self.assertEqual(crowded["max_group_size"], 7)
        self.assertEqual(solo["max_group_size"], 1)
        self.assertEqual(len(crowded["conflicts"]), 1)
        self.assertEqual(crowded["conflicts"][0]["slot"],
                         Q.slot_of(self.SEVEN[0]))
        self.assertEqual(crowded["conflicts"][0]["count"], 7)

    def test_report_must_carry_both_metrics(self):
        for report in (Q.analyze(self.crowded), Q.analyze(self.solo),
                       Q.solve(self.crowded, baseline_slots=SMALL_BASELINE)):
            self.assertIn("unique_slots", report, "缺唯一槽数 = 未测")
            self.assertIn("max_group_size", report, "缺最大同组 = 未测")
            self.assertIn("conflicts", report)
            self.assertIn("max_hue_span_deg", report)


class PrivateNameDependencyTest(unittest.TestCase):
    """跨模块私有名依赖：``ui_spec`` 改名时这里先红。"""

    def test_private_names_still_exist(self):
        self.assertTrue(hasattr(U, "_xterm"),
                        "ui_spec._xterm 改名了：tui_quantize.slot_of 需同步")
        self.assertTrue(hasattr(U, "_xterm_rgb"),
                        "ui_spec._xterm_rgb 改名了：tui_quantize.rgb_of_slot 需同步")

    def test_private_names_have_known_literal_semantics(self):
        """名字还在 ≠ 语义还在：只查 ``hasattr`` 抓不到量纲被换掉。

        ``_xterm`` 若改成返回 RGB 三元组，``hasattr`` 照样绿，而 ``slot_of``
        全错。这里钉死字面值，把「名字存在」升级成「契约存在」。
        """
        for rgb, slot in (((0, 0, 0), 16),
                          ((255, 255, 255), 231),
                          ((95, 110, 130), 60),
                          ((128, 128, 128), 243)):  # 灰阶档 232..255
            self.assertEqual(int(U._xterm(rgb)), slot)
            self.assertEqual(Q.slot_of(rgb), slot)
        self.assertEqual(tuple(U._xterm_rgb(16)), (0, 0, 0))
        self.assertEqual(tuple(U._xterm_rgb(231)), (255, 255, 255))

    def test_wrappers_delegate_to_private_names(self):
        for rgb in ((10, 20, 30), (0xE6, 0xEB, 0xF2)):
            slot = Q.slot_of(rgb)
            self.assertEqual(slot, int(U._xterm(rgb)))
            self.assertEqual(Q.rgb_of_slot(slot),
                             tuple(int(c) for c in U._xterm_rgb(slot)))


class ModuleContractTest(unittest.TestCase):
    """四条裁决里「必须写下来」的两条，用测试防止被删。"""

    def test_docstring_declares_no_gate(self):
        doc = Q.__doc__
        self.assertIn("不参与门禁", doc)
        self.assertIn("ok=false", doc)
        self.assertIn("不阻塞任何流程", doc)

    def test_docstring_declares_heuristic_lower_bound(self):
        doc = Q.__doc__
        self.assertIn("启发式下界", doc)
        self.assertIn("不是最优解", doc)

    def test_docstring_records_both_input_sets(self):
        doc = Q.__doc__
        self.assertIn("_LIGHT_FG", doc)
        self.assertIn("light_p2", doc)
        self.assertIn("_SEL_TC_LIGHT", doc)
        self.assertIn("因为输入集合不同", doc)

    def test_report_does_not_speak_natural_language(self):
        """报告字段无新增 i18n 文案；``reason`` 是机器枚举。"""
        report = Q.solve(light_p2_palette(), baseline_slots=LEGACY_BASELINE)
        self.assertIn("no_candidate_slot",
                      {row["reason"] for row in report["unresolved"]})
        for row in report["unresolved"]:
            self.assertNotIn(" ", row["reason"])


class InputContractTest(unittest.TestCase):
    """输入形态与参数校验。"""

    def test_mapping_and_pairs_are_equivalent(self):
        pairs = [("a", (10, 20, 30)), ("b", (200, 100, 50))]
        mapping = dict(pairs)
        left = Q.analyze(pairs)
        right = Q.analyze(mapping)
        self.assertEqual(left["unique_slots"], right["unique_slots"])
        self.assertEqual(left["max_group_size"], right["max_group_size"])

    def test_duplicate_rgb_merges_roles(self):
        report = Q.analyze([("a", (10, 20, 30)), ("b", (10, 20, 30))])
        self.assertEqual(report["input_roles"], 2)
        self.assertEqual(report["unique_colors"], 1)
        self.assertEqual(report["assignments"][0]["roles"], ["a", "b"])

    def test_empty_input_is_clean(self):
        report = Q.solve({}, baseline_slots=0)
        self.assertEqual(report["unique_slots"], 0)
        self.assertEqual(report["conflicts"], [])
        self.assertTrue(report["ok"])
        self.assertTrue(report["criteria"]["unique_slots_at_least_baseline"])

    def test_order_sensitivity_accepts_mapping(self):
        result = Q.order_sensitivity({"a": (10, 20, 30), "b": (200, 100, 50)},
                                     baseline_slots=SMALL_BASELINE)
        self.assertTrue(result["stable"])
        self.assertEqual(result["ascending"]["unique_slots"], 2)

    def test_order_sensitivity_materializes_generators(self):
        """生成器只跑一次就被消费；三次实验必须都看到同一批颜色。"""
        pairs = [("a", (10, 20, 30)), ("b", (200, 100, 50)),
                 ("c", (175, 135, 135)), ("d", (160, 142, 118))]
        result = Q.order_sensitivity((p for p in pairs),
                                     baseline_slots=SMALL_BASELINE)
        for key in ("ascending", "descending", "input_reversed"):
            self.assertGreater(result[key]["unique_slots"], 0)
            self.assertEqual(result[key]["max_group_size"],
                             Q.solve(pairs,
                                     baseline_slots=SMALL_BASELINE)["max_group_size"])

    def test_bad_inputs_are_explicit(self):
        with self.assertRaises(TypeError):
            Q.analyze("not-a-palette")
        with self.assertRaises(TypeError):
            Q.analyze([("only-role",)])
        with self.assertRaises(TypeError):
            Q.analyze([("", (1, 2, 3))])
        with self.assertRaises(ValueError):
            Q.analyze([("a", (1, 2, 300))])

    def test_bad_options_are_explicit(self):
        colors = [("a", (10, 20, 30))]
        with self.assertRaises(ValueError):
            Q.solve(colors, baseline_slots=SMALL_BASELINE, max_per_slot=0)
        with self.assertRaises(ValueError):
            Q.solve(colors, baseline_slots=SMALL_BASELINE, family_width=0)
        with self.assertRaises(ValueError):
            Q.solve(colors, baseline_slots=SMALL_BASELINE, max_hue_shift=-1)
        with self.assertRaises(ValueError):
            Q.solve(colors, baseline_slots=SMALL_BASELINE, lightness_steps=())
        with self.assertRaises(ValueError):
            Q.solve(colors, baseline_slots=-1)
        with self.assertRaises(ValueError):
            Q.solve(colors, baseline_slots=SMALL_BASELINE, bg=(0, 0))

    def test_baseline_is_required_keyword(self):
        """27 只属 A：省略基线必须当场 TypeError，不许静默套 A 的默认值。"""
        with self.assertRaises(TypeError):
            Q.solve([("a", (10, 20, 30))])
        with self.assertRaises(TypeError):
            Q.order_sensitivity([("a", (10, 20, 30))])
        with self.assertRaises(ValueError):
            Q.solve([("a", (10, 20, 30))], baseline_slots=None)


if __name__ == "__main__":
    unittest.main(verbosity=2)
