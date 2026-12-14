# -*- coding: utf-8 -*-
"""TUI 配色引擎 v2（R136.91）验收测试。

覆盖：角色/主题结构、WCAG 对比度、复合场景、四级降级、符号冗余、
红绿色盲模拟、现有 ui_spec 用途色覆盖、i18n key 与代码预算。
纯标准库；不写磁盘，不需要 XLLY_DATA 私有根。
"""
import ast
import re
import sys
import unittest
from pathlib import Path

_ROOT = str(Path(__file__).resolve().parents[1])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from xlly_harness.cli import tui_palette as P  # noqa: E402
from xlly_harness.cli import ui_spec as U  # noqa: E402

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
MODULE_PATH = Path(__file__).resolve().parents[1] / "xlly_harness" / "cli" / "tui_palette.py"


def _strip(text):
    return ANSI_RE.sub("", text)


def _row_for(rows, marker):
    return [r for r in rows if marker in _strip(r)][0]


class PaletteStructureTest(unittest.TestCase):
    def test_roles_are_fifteen_unique(self):
        self.assertEqual(len(P.ROLES), 15)
        self.assertEqual(len(set(P.ROLES)), 15)

    def test_themes_are_three_fixed_names(self):
        self.assertEqual(P.theme_names(), ("dark", "light", "high-contrast"))

    def test_each_theme_has_exact_role_set(self):
        for name in P.theme_names():
            self.assertEqual(set(P.palette(name)), set(P.ROLES), name)

    def test_validate_palette_is_clean(self):
        self.assertEqual(P.validate_palette(), [])

    def test_validate_detects_missing_role(self):
        bad = {k: dict(v) for k, v in P.THEMES.items()}
        del bad["light"]["ok"]
        errors = P.validate_palette(bad)
        self.assertTrue(any("missing roles" in e and "ok" in e for e in errors))

    def test_validate_detects_invalid_rgb(self):
        bad = {k: dict(v) for k, v in P.THEMES.items()}
        bad["dark"]["ok"] = (1, 2, 999)
        errors = P.validate_palette(bad)
        self.assertTrue(any("invalid rgb" in e for e in errors))

    def test_same_role_differs_across_themes(self):
        for role in P.ROLES:
            values = {P.role_rgb(name, role) for name in P.theme_names()}
            self.assertEqual(len(values), 3, role)

    def test_unknown_theme_raises(self):
        with self.assertRaises(KeyError):
            P.palette("solarized")

    def test_unknown_role_raises(self):
        with self.assertRaises(KeyError):
            P.role_rgb("dark", "success")

    def test_hex_format(self):
        self.assertEqual(P.to_hex((0x0B, 0x0F, 0x15)), "#0B0F15")

    def test_levels_order(self):
        self.assertEqual(P.LEVELS, ("truecolor", "256", "16", "none"))


class ContrastTest(unittest.TestCase):
    BODY = [r for r in P.ROLES if P.ROLE_RULE[r][0] == "body"]
    DECOR = [r for r in P.ROLES if P.ROLE_RULE[r][0] == "decor"]

    def test_matrix_covers_all_roles(self):
        for name in P.theme_names():
            rows = P.contrast_matrix(name)
            self.assertEqual(len(rows), 15)
            self.assertEqual([r["role"] for r in rows], list(P.ROLES))

    def test_body_roles_meet_aa(self):
        for name in P.theme_names():
            for row in P.contrast_matrix(name):
                if row["role"] in self.BODY:
                    self.assertGreaterEqual(row["ratio"], 4.5,
                                            (name, row["role"], row["ratio"]))

    def test_decor_roles_meet_large_text_aa(self):
        for name in P.theme_names():
            for row in P.contrast_matrix(name):
                if row["role"] in self.DECOR:
                    self.assertGreaterEqual(row["ratio"], 3.0,
                                            (name, row["role"], row["ratio"]))

    def test_surface_layers_are_separable(self):
        for name in P.theme_names():
            for row in P.contrast_matrix(name):
                if P.ROLE_RULE[row["role"]][0] == "surface":
                    self.assertTrue(row["ok"], (name, row["role"]))

    def test_no_failures_in_any_theme(self):
        for name in P.theme_names():
            self.assertEqual(P.contrast_failures(name), [], name)

    def test_composite_matrix_is_green(self):
        for name in P.theme_names():
            rows = P.composite_matrix(name)
            self.assertEqual(len(rows), len(P.COMPOSITES))
            self.assertTrue(all(r["ok"] for r in rows), name)

    def test_failures_are_named_when_injected(self):
        probe = dict(P.palette("dark"))
        probe["text"] = probe["dbg"]
        P.THEMES["probe"] = probe
        try:
            failures = P.contrast_failures("probe")
        finally:
            del P.THEMES["probe"]
        self.assertTrue(failures)
        names = [r.get("role") or r.get("fg") for r in failures]
        self.assertIn("text", names)

    def test_matrix_numbers_are_finite(self):
        for row in P.contrast_matrix("dark"):
            self.assertGreater(row["ratio"], 0.0)
            self.assertGreaterEqual(row["luminance"], 0.0)
            self.assertLessEqual(row["luminance"], 1.0)


class DegradeTest(unittest.TestCase):
    def test_truecolor_params(self):
        self.assertEqual(P.degrade((255, 0, 0), "truecolor"),
                         ["38", "2", "255", "0", "0"])

    def test_256_params(self):
        params = P.degrade((255, 0, 0), "256")
        self.assertEqual(params[:2], ["38", "5"])
        self.assertTrue(0 <= int(params[2]) <= 255)

    def test_16_params_foreground_and_background(self):
        self.assertEqual(P.degrade((255, 0, 0), "16"), ["91"])
        self.assertEqual(P.degrade((255, 0, 0), "16", bg=True), ["101"])

    def test_none_params_empty(self):
        self.assertEqual(P.degrade((1, 2, 3), "none"), [])
        self.assertEqual(P.sgr((1, 2, 3), "none"), "")

    def test_unknown_level_raises(self):
        with self.assertRaises(ValueError):
            P.degrade((1, 2, 3), "8bit")

    def test_sgr_wraps_params(self):
        self.assertEqual(P.sgr((1, 2, 3), "truecolor"), "\x1b[38;2;1;2;3m")

    def test_rgb_at_level(self):
        self.assertEqual(P.rgb_at_level((1, 2, 3), "truecolor"), (1, 2, 3))
        self.assertIsNone(P.rgb_at_level((1, 2, 3), "none"))
        self.assertEqual(len(P.rgb_at_level((200, 120, 40), "256")), 3)
        self.assertEqual(P.rgb_at_level((255, 0, 0), "16"), (255, 0, 0))

    def test_nearest_16_is_deterministic(self):
        first = P.nearest_16((10, 200, 30))
        second = P.nearest_16((10, 200, 30))
        self.assertEqual(first, second)
        self.assertIn(first, [code for code, _ in P.ANSI16])


class SymbolAndSampleTest(unittest.TestCase):
    def test_status_symbols_are_distinct(self):
        symbols = {role: P.symbol(role) for role in ("ok", "warn", "error")}
        self.assertEqual(len(set(symbols.values())), 3)
        ascii_symbols = {role: P.symbol(role, ascii_only=True)
                         for role in ("ok", "warn", "error")}
        self.assertEqual(len(set(ascii_symbols.values())), 3)

    def test_ascii_symbols_are_ascii(self):
        for role in P.SYMBOL_ROLES:
            self.assertTrue(P.symbol(role, ascii_only=True).isascii(), role)

    def test_all_levels_render_fifteen_rows(self):
        for level in P.LEVELS:
            self.assertEqual(len(P.render_sample("dark", level)), 15, level)

    def test_none_sample_has_no_escape_and_keeps_status_glyphs(self):
        text = P.render_sample_text("dark", "none")
        self.assertNotIn("\x1b", text)
        for glyph in (P.symbol("ok"), P.symbol("warn"), P.symbol("error")):
            self.assertIn(glyph, text)

    def test_16_sample_keeps_status_distinguishable_after_strip(self):
        rows = P.render_sample("dark", "16")
        plain = [_strip(r) for r in rows]
        self.assertEqual(len(set(plain)), len(plain))
        markers = [P.symbol("ok"), P.symbol("warn"), P.symbol("error")]
        picked = [_row_for(rows, m) for m in markers]
        self.assertEqual(len({_strip(r) for r in picked}), 3)

    def test_truecolor_sample_uses_24bit_sgr(self):
        text = P.render_sample_text("dark", "truecolor")
        self.assertIn("\x1b[38;2;", text)

    def test_background_role_gets_background_sgr(self):
        line = P.paint("layer=panel", "text", "dark", "truecolor",
                       bg_role="surface", with_symbol=False)
        self.assertIn("\x1b[38;2;", line)
        self.assertIn("48;2;", line)


class ColorBlindTest(unittest.TestCase):
    def test_simulation_returns_valid_rgb(self):
        for kind in P.CVD_MATRICES:
            rgb = P.simulate_cvd((0x34, 0xD3, 0x99), kind)
            self.assertEqual(len(rgb), 3)
            self.assertTrue(all(isinstance(c, int) and 0 <= c <= 255
                                for c in rgb))

    def test_unknown_cvd_kind_raises(self):
        with self.assertRaises(KeyError):
            P.simulate_cvd((1, 2, 3), "tritanopia")

    def test_cvd_report_is_green_for_all_themes(self):
        for name in P.theme_names():
            report = P.cvd_report(name)
            self.assertEqual(len(report["pairs"]), 3)
            self.assertTrue(report["all_ok"], name)

    def test_cvd_report_exposes_numeric_basis(self):
        for row in P.cvd_report("light")["pairs"]:
            for kind in P.CVD_MATRICES:
                entry = row["kinds"][kind]
                self.assertGreater(entry["ratio"], 0.0)
                self.assertGreaterEqual(entry["luma_delta"], 0.0)
                self.assertIn("color_ok", entry)

    def test_cvd_symbols_redundant(self):
        for name in P.theme_names():
            for row in P.cvd_report(name)["pairs"]:
                self.assertTrue(row["symbols_distinct"])


class LegacyCoverageAndI18nTest(unittest.TestCase):
    def test_every_existing_ui_spec_role_is_mapped(self):
        coverage = P.legacy_coverage()
        self.assertTrue(coverage["complete"], coverage)
        # 具名集合相等，不用纯计数：`65/16` 这种数删一个角色、加另一个照样成立，
        # 是个会骗人的分母。只有「角色名集合 == 映射键集合」才钉住身份。
        # 2026-11-10 新增 sel.solid.text / sel.solid 两个实底胶囊角色，
        # 两侧同步 +1，集合相等仍成立。
        self.assertEqual(set(P.LEGACY_FG_MAP), set(U.ROLES),
                         P.legacy_coverage())
        self.assertEqual(set(P.LEGACY_BG_MAP), set(U.BG_ROLES),
                         P.legacy_coverage())
        # 反向缺项：映射键里混进 ui_spec 没有的用途色，同样是漂移。
        self.assertEqual(sorted(set(P.LEGACY_FG_MAP) - set(U.ROLES)), [])
        self.assertEqual(sorted(set(P.LEGACY_BG_MAP) - set(U.BG_ROLES)), [])

    def test_mapping_targets_are_valid_roles(self):
        for role in list(P.LEGACY_FG_MAP.values()) + list(P.LEGACY_BG_MAP.values()):
            self.assertIn(role, P.ROLES)

    def test_legacy_color_resolves(self):
        role, rgb = P.legacy_color("dark", "table.border")
        self.assertEqual(role, "border")
        self.assertEqual(rgb, P.role_rgb("dark", "border"))

    def test_i18n_keys_cover_all_roles(self):
        keys = P.i18n_keys()
        self.assertEqual(len(keys), 15)
        self.assertEqual(len(set(keys)), 15)
        for role in P.ROLES:
            self.assertEqual(P.ROLE_LABEL_KEYS[role], "palette.role." + role)

    def test_label_uses_injected_translator(self):
        self.assertEqual(P.label("ok", lambda key: "T:" + key),
                         "T:palette.role.ok")

    def test_label_without_translator_is_explicit_not_empty(self):
        self.assertEqual(P.label("warn"), "palette.role.warn")
        self.assertEqual(P.label("nope"), "palette.role.nope")


class BudgetTest(unittest.TestCase):
    def test_module_within_line_and_function_budget(self):
        source = MODULE_PATH.read_text(encoding="utf-8")
        self.assertLessEqual(len(source.splitlines()), 1200)
        tree = ast.parse(source)
        longest = max(node.end_lineno - node.lineno + 1
                      for node in ast.walk(tree)
                      if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)))
        self.assertLessEqual(longest, 120)

    def test_describe_is_consistent(self):
        summary = P.describe("dark")
        self.assertEqual(summary["theme"], "dark")
        self.assertEqual(summary["failures"], 0)
        self.assertEqual(set(summary["colors"]), set(P.ROLES))
        self.assertEqual(summary["validation"], [])
        self.assertTrue(summary["cvd"]["all_ok"])
        self.assertTrue(summary["legacy"]["complete"])
        self.assertEqual(len(summary["i18n_keys"]), 15)
        self.assertNotIn("\x1b", summary["sample_none"])


if __name__ == "__main__":
    unittest.main()
