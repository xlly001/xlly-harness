# -*- coding: utf-8 -*-
"""TUI 设计令牌（R136.87 / T629–T633）回归。

覆盖四类事实，任何一条变红都说明"设计统一"第一次有了机器可查的源：

1. 令牌形状：13 个语义角色、7 档间距、2 套 8 槽边框、19 个图标；
2. 校验器：合法表为零问题，三类注入（重名 / 非刻度间距 / 边框缺槽）
   必须**各自点名**，不是笼统失败；
3. 旧值对照：41 个 token 全覆盖，``ui_spec`` / ``ui_glyph`` / ``tui_icons``
   按「文件 + 符号名」复核定义位置与旧值快照，符号下沉或缺失会立刻变红；
4. 差异显形：旧模块之间的冲突（错误图标 ✗/×、结果图标 ⎿/├、
   ``muted`` 别名层级）必须作为数据返回，不允许被静默抹平。

运行::

    python tests/theme_tokens_test.py -v
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402,F401  副作用：把仓库根插入 sys.path

from xlly_harness.cli import theme_tokens as T  # noqa: E402

REQUIRED_ROLES = {
    "ok", "warn", "error", "info", "muted", "link", "selected",
    "focus", "border", "surface", "surface_alt", "text", "text_dim",
}


def _copy():
    return T.default_theme()


def _codes(issues):
    return [i["code"] for i in issues]


def _names(issues):
    return [i["name"] for i in issues]


class RoleTokenTest(unittest.TestCase):
    def test_role_set_covers_required_semantics(self):
        self.assertTrue(REQUIRED_ROLES.issubset(set(T.ROLE_NAMES)),
                        sorted(REQUIRED_ROLES - set(T.ROLE_NAMES)))

    def test_every_role_has_name_value_usage(self):
        for role in T.ROLE_TOKENS:
            self.assertTrue(role["name"], role)
            self.assertRegex(role["value"], r"^#[0-9A-F]{6}$", role)
            self.assertTrue(role["usage"].strip(), role)

    def test_role_values_match_ui_spec(self):
        rows = [r for r in T.from_legacy()["rows"] if r["key"].startswith("role.")]
        self.assertEqual(len(rows), len(T.ROLE_TOKENS))
        for row in rows:
            if row["status"] == "new":
                self.assertEqual(row["key"], "role.focus")
                continue
            self.assertEqual(row["status"], "same", row)

    def test_role_names_unique(self):
        self.assertEqual(len(T.ROLE_NAMES), len(set(T.ROLE_NAMES)))

    def test_unknown_role_raises(self):
        with self.assertRaises(KeyError):
            T.role_value("no.such.role")


class SpacingTokenTest(unittest.TestCase):
    def test_scale_is_discrete_and_sorted(self):
        self.assertEqual(T.SPACING_SCALE, tuple(sorted(T.SPACING_SCALE)))
        self.assertEqual(len(T.SPACING_SCALE), len(set(T.SPACING_SCALE)))

    def test_spacing_tokens_are_exactly_the_scale(self):
        self.assertEqual([s["value"] for s in T.SPACING_TOKENS],
                         list(T.SPACING_SCALE))
        self.assertEqual([s["name"] for s in T.SPACING_TOKENS],
                         [str(v) for v in T.SPACING_SCALE])

    def test_off_scale_step_raises(self):
        with self.assertRaises(KeyError):
            T.space_value(5)

    def test_legacy_layout_constants_land_on_scale(self):
        rows = [r for r in T.from_legacy()["rows"] if r["key"].startswith("space.")]
        self.assertEqual(len(rows), len(T.SPACING_SCALE))
        self.assertEqual([r["status"] for r in rows if r["status"] == "same"],
                         ["same", "same"])


class BorderTokenTest(unittest.TestCase):
    def test_two_styles_cover_eight_edges(self):
        for style, chars in T.BORDER_STYLES.items():
            self.assertEqual(set(chars), set(T.BORDER_EDGES), style)
            self.assertEqual(len(chars), 8, style)
            for edge, ch in chars.items():
                self.assertEqual(len(ch), 1, (style, edge, ch))

    def test_ascii_style_is_pure_ascii(self):
        for edge, ch in T.BORDER_STYLES["ascii"].items():
            self.assertLess(ord(ch), 128, edge)

    def test_border_accessor_returns_copy(self):
        chars = T.border_chars("ascii")
        chars["tl"] = "X"
        self.assertEqual(T.BORDER_STYLES["ascii"]["tl"], "+")

    def test_unknown_style_raises(self):
        with self.assertRaises(KeyError):
            T.border_chars("double")


class IconTokenTest(unittest.TestCase):
    def test_every_icon_has_both_variants(self):
        for icon in T.ICON_TOKENS:
            self.assertTrue(icon["unicode"], icon)
            self.assertTrue(icon["ascii"], icon)

    def test_ascii_variants_are_ascii(self):
        for icon in T.ICON_TOKENS:
            for ch in icon["ascii"]:
                self.assertLess(ord(ch), 128, icon["name"])

    def test_icon_roles_unique(self):
        self.assertEqual(len(T.REQUIRED_ICON_ROLES),
                         len(set(T.REQUIRED_ICON_ROLES)))

    def test_icon_pair(self):
        self.assertEqual(T.icon_pair("ok"), ("✓", "+"))
        with self.assertRaises(KeyError):
            T.icon_pair("no.such.icon")


class ValidateCleanTest(unittest.TestCase):
    def test_default_theme_is_valid(self):
        self.assertEqual(T.validate(), [])

    def test_default_theme_is_isolated_copy(self):
        theme = _copy()
        theme["roles"][0]["value"] = "#000000"
        theme["borders"]["ascii"]["tl"] = "X"
        self.assertNotEqual(T.role_value("text"), "#000000")
        self.assertEqual(T.BORDER_STYLES["ascii"]["tl"], "+")

    def test_custom_clean_theme_is_valid(self):
        self.assertEqual(T.validate(_copy()), [])


class ValidateInjectionTest(unittest.TestCase):
    """三类注入必须各自报错并点名 —— 这是验收 AC136.87.2 的核心。"""

    def _inject_duplicate(self):
        theme = _copy()
        theme["roles"] = theme["roles"] + (
            {"name": "ok", "value": "#000000", "usage": "重复注入"},
        )
        return theme

    def _inject_off_scale(self):
        theme = _copy()
        theme["spacing"] = tuple(
            dict(s, value=5) if s["name"] == "3" else s for s in theme["spacing"]
        )
        return theme

    def _inject_short_border(self):
        theme = _copy()
        del theme["borders"]["unicode"]["tr"]
        return theme

    def test_duplicate_name_is_named(self):
        issues = T.validate(self._inject_duplicate())
        self.assertIn("token.duplicate", _codes(issues))
        self.assertIn("ok", _names(issues))

    def test_off_scale_spacing_is_named(self):
        issues = T.validate(self._inject_off_scale())
        self.assertIn("spacing.off_scale", _codes(issues))
        self.assertIn("space.3", _names(issues))
        hit = [i for i in issues if i["code"] == "spacing.off_scale"][0]
        self.assertIn("不在刻度", hit["detail"])

    def test_short_border_is_named(self):
        issues = T.validate(self._inject_short_border())
        self.assertIn("border.char_count", _codes(issues))
        self.assertIn("border.unicode", _names(issues))
        hit = [i for i in issues if i["code"] == "border.char_count"]
        self.assertTrue(any("tr" in i["detail"] for i in hit), hit)

    def test_three_injections_are_reported_independently(self):
        theme = self._inject_duplicate()
        theme["spacing"] = tuple(
            dict(s, value=5) if s["name"] == "3" else s for s in theme["spacing"]
        )
        del theme["borders"]["unicode"]["tr"]
        issues = T.validate(theme)
        self.assertTrue({"token.duplicate", "spacing.off_scale",
                         "border.char_count"}.issubset(set(_codes(issues))))
        self.assertTrue({"ok", "space.3", "border.unicode"}.issubset(set(_names(issues))))

    def test_empty_icon_variant_is_named(self):
        theme = _copy()
        theme["icons"][0]["unicode"] = ""
        issues = T.validate(theme)
        self.assertIn("icon.missing_variant", _codes(issues))
        self.assertIn("icon.ok", _names(issues))

    def test_non_ascii_ascii_variant_is_named(self):
        theme = _copy()
        theme["icons"][1]["ascii"] = "√"
        issues = T.validate(theme)
        self.assertIn("icon.ascii", _codes(issues))
        self.assertIn("icon.warn", _names(issues))

    def test_missing_icon_role_is_named(self):
        theme = _copy()
        theme["icons"] = tuple(i for i in theme["icons"] if i["name"] != "plan")
        issues = T.validate(theme)
        self.assertIn("icon.missing_role", _codes(issues))
        self.assertIn("icon.plan", _names(issues))

    def test_bad_color_is_named(self):
        theme = _copy()
        theme["roles"][0]["value"] = "blue"
        issues = T.validate(theme)
        self.assertIn("role.color", _codes(issues))
        self.assertIn("text", _names(issues))


class LegacyMappingTest(unittest.TestCase):
    def test_covers_every_token(self):
        result = T.from_legacy()
        keys = [r["key"] for r in result["rows"]]
        expected = (len(T.ROLE_TOKENS) + len(T.SPACING_TOKENS)
                    + len(T.BORDER_STYLES) + len(T.ICON_TOKENS))
        self.assertEqual(len(keys), expected)
        self.assertEqual(len(set(keys)), expected)
        self.assertEqual(result["counts"]["total"], expected)

    def test_counts_add_up(self):
        counts = T.from_legacy()["counts"]
        self.assertEqual(counts["same"] + counts["differs"] + counts["new"],
                         counts["total"])

    def test_legacy_line_refs_are_real(self):
        """历史名保留；锚已从 (文件,行号) 改为 (文件,符号名)。

        符号必须在声明文件的顶层真实定义（``from ... import`` 的重导出
        别名不算），且 ``_legacy_values`` 当前取到的值必须与绑定表记录的
        ``legacy`` 快照一致；符号找不到或值对不上都红。
        """
        problems = T._anchor_problems()
        rendered = ["%s %s: %s" % (p.get("code"), p.get("name"), p.get("detail"))
                    for p in problems]
        self.assertEqual(problems, [], "\n".join(rendered))

    def test_divergences_are_explicit(self):
        result = T.from_legacy()
        keys = [r["key"] for r in result["divergences"]]
        self.assertEqual(sorted(keys), ["icon.error", "icon.result"])
        self.assertEqual(result["counts"]["differs"], 2)
        for row in result["divergences"]:
            self.assertNotEqual(row["legacy"], row["value"], row)
            self.assertIn("tui_icons.py", row["source"])
            self.assertIn("旧值", row["note"])

    def test_muted_alias_divergence_is_reported(self):
        findings = T.from_legacy()["alias_findings"]
        self.assertEqual([f["token"] for f in findings], ["muted"])
        self.assertEqual(findings[0]["legacy_alias"], "text.dim")
        self.assertFalse(findings[0]["consistent"])

    def test_spacing_bindings_are_consistent(self):
        rows = [r for r in T.from_legacy()["rows"] if r["key"].startswith("space.")]
        self.assertEqual([r["key"] for r in rows if r["status"] == "same"],
                         ["space.2", "space.8"])

    def test_new_tokens_explain_absence(self):
        for row in T.from_legacy()["rows"]:
            if row["status"] != "new":
                continue
            self.assertTrue(row["source"], row)


if __name__ == "__main__":
    unittest.main(verbosity=2)
