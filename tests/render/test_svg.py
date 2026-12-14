"""SVG 子集解析与栅格化测试。"""

import unittest

from xlly_harness.render.graphics.canvas import BRAILLE, HALF, Color, ColorMode
from xlly_harness.render.graphics.svg import (
    SvgError,
    SvgUnsupportedError,
    Shape,
    apply_matrix,
    parse_color,
    parse_path_data,
    parse_svg,
    parse_transform,
    render_svg,
)


def wrap(body: str, viewbox: str = "0 0 100 100") -> str:
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{viewbox}">{body}</svg>'


class TransformTest(unittest.TestCase):
    def test_translate_then_scale_order(self):
        matrix = parse_transform("translate(10 20) scale(2)")
        self.assertEqual(apply_matrix(matrix, 1, 1), (12, 22))

    def test_rotate_90(self):
        matrix = parse_transform("rotate(90)")
        x, y = apply_matrix(matrix, 1, 0)
        self.assertAlmostEqual(x, 0.0, places=6)
        self.assertAlmostEqual(y, 1.0, places=6)

    def test_rotate_around_center_keeps_center(self):
        matrix = parse_transform("rotate(90 10 10)")
        x, y = apply_matrix(matrix, 10, 10)
        self.assertAlmostEqual(x, 10.0, places=6)
        self.assertAlmostEqual(y, 10.0, places=6)

    def test_matrix_six_params(self):
        matrix = parse_transform("matrix(2 0 0 2 5 5)")
        self.assertEqual(apply_matrix(matrix, 1, 2), (7, 9))

    def test_unsupported_transform(self):
        with self.assertRaises(SvgUnsupportedError):
            parse_transform("skewX(10)")


class PathParseTest(unittest.TestCase):
    def test_absolute_commands(self):
        commands = parse_path_data("M0 0 H10 V10 H0 Z")
        self.assertEqual(
            commands,
            [("M", (0.0, 0.0)), ("H", (10.0,)), ("V", (10.0,)), ("H", (0.0,)), ("Z", ())],
        )

    def test_relative_commands(self):
        commands = parse_path_data("m 5 5 l 10 0")
        self.assertEqual(commands, [("M", (5.0, 5.0)), ("L", (15.0, 5.0))])

    def test_repeated_moveto_becomes_lineto(self):
        commands = parse_path_data("M0 0 10 0 20 0")
        self.assertEqual(commands, [("M", (0.0, 0.0)), ("L", (10.0, 0.0)), ("L", (20.0, 0.0))])

    def test_missing_parameters_raises(self):
        with self.assertRaises(SvgError):
            parse_path_data("M0 0 L10")

    def test_garbage_raises(self):
        with self.assertRaises(SvgError):
            parse_path_data("M0 0 ?? 10 10")


class FlattenTest(unittest.TestCase):
    def test_cubic_samples_and_endpoints(self):
        shape = Shape([("M", (0.0, 0.0)), ("C", (0.0, 50.0, 100.0, 50.0, 100.0, 0.0))])
        subpaths = shape.flatten(1.0)
        self.assertEqual(len(subpaths), 1)
        points, closed = subpaths[0]
        self.assertFalse(closed)
        self.assertEqual(points[0], (0.0, 0.0))
        self.assertEqual(points[-1], (100.0, 0.0))
        self.assertGreater(len(points), 10)
        self.assertGreater(max(y for _, y in points), 30.0)

    def test_quadratic_samples(self):
        shape = Shape([("M", (0.0, 0.0)), ("Q", (50.0, 100.0, 100.0, 0.0))])
        points, _ = shape.flatten(1.0)[0]
        self.assertEqual(points[-1], (100.0, 0.0))
        self.assertAlmostEqual(max(y for _, y in points), 50.0, delta=2.0)

    def test_arc_half_circle_goes_up_for_sweep_one(self):
        shape = Shape([("M", (0.0, 0.0)), ("A", (10.0, 10.0, 0.0, 0.0, 1.0, 20.0, 0.0))])
        points, _ = shape.flatten(1.0)[0]
        self.assertAlmostEqual(points[-1][0], 20.0, places=6)
        self.assertAlmostEqual(points[-1][1], 0.0, places=6)
        self.assertLess(min(y for _, y in points), -5.0)

    def test_zero_radius_arc_falls_back_to_line(self):
        shape = Shape([("M", (0.0, 0.0)), ("A", (0.0, 0.0, 0.0, 0.0, 1.0, 20.0, 0.0))])
        points, _ = shape.flatten(1.0)[0]
        self.assertEqual(points[-1], (20.0, 0.0))

    def test_close_marks_closed(self):
        shape = Shape([("M", (0.0, 0.0)), ("L", (10.0, 0.0)), ("L", (10.0, 10.0)), ("Z", ())])
        points, closed = shape.flatten(1.0)[0]
        self.assertTrue(closed)
        self.assertEqual(points[-1], (0.0, 0.0))


class ParseDocumentTest(unittest.TestCase):
    def test_rect_and_viewbox(self):
        document = parse_svg(wrap('<rect x="10" y="20" width="30" height="40" fill="#ff0000"/>'))
        self.assertEqual(document.viewbox, (0.0, 0.0, 100.0, 100.0))
        self.assertEqual(len(document.shapes), 1)
        commands = document.shapes[0].commands
        self.assertEqual(commands[0], ("M", (10.0, 20.0)))
        self.assertEqual(commands[-1], ("Z", ()))

    def test_rounded_rect_contains_arcs(self):
        document = parse_svg(wrap('<rect x="0" y="0" width="50" height="50" rx="8" fill="red"/>'))
        commands = document.shapes[0].commands
        self.assertTrue(any(command == "A" for command, _ in commands))

    def test_circle_uses_cubics(self):
        document = parse_svg(wrap('<circle cx="50" cy="50" r="20" fill="blue"/>'))
        commands = document.shapes[0].commands
        self.assertEqual(sum(1 for command, _ in commands if command == "C"), 4)

    def test_group_transform_accumulates(self):
        document = parse_svg(
            wrap('<g transform="translate(10 10)"><g transform="scale(2)"><rect width="10" height="10" fill="red"/></g></g>')
        )
        shape = document.shapes[0]
        x, y = apply_matrix(shape.matrix, 5, 5)
        self.assertEqual((x, y), (20, 20))

    def test_style_inherits_from_group(self):
        document = parse_svg(wrap('<g fill="#00ff00"><rect width="10" height="10"/></g>'))
        self.assertEqual(document.shapes[0].style.fill, Color(0, 255, 0))

    def test_inline_style_overrides_attribute(self):
        document = parse_svg(wrap('<rect width="10" height="10" fill="red" style="fill:#0000ff"/>'))
        self.assertEqual(document.shapes[0].style.fill, Color(0, 0, 255))

    def test_defs_are_skipped(self):
        document = parse_svg(wrap('<defs><rect width="10" height="10"/></defs>'))
        self.assertEqual(document.shapes, [])

    def test_unsupported_element_raises(self):
        with self.assertRaises(SvgUnsupportedError) as context:
            parse_svg(wrap("<text x=\"0\" y=\"0\">hi</text>"))
        self.assertIn("text", str(context.exception))

    def test_gradient_reference_raises(self):
        with self.assertRaises(SvgUnsupportedError):
            parse_svg(wrap('<rect width="10" height="10" fill="url(#g)"/>'))

    def test_unknown_element_raises(self):
        with self.assertRaises(SvgUnsupportedError):
            parse_svg(wrap("<foo/>"))

    def test_invalid_xml_raises(self):
        with self.assertRaises(SvgError):
            parse_svg("not xml")

    def test_missing_viewbox_falls_back(self):
        document = parse_svg('<svg xmlns="http://www.w3.org/2000/svg"><rect width="1" height="1"/></svg>')
        self.assertEqual(document.viewbox, (0.0, 0.0, 300.0, 150.0))
        self.assertTrue(document.notes)


class ColorTest(unittest.TestCase):
    def test_hex_short(self):
        self.assertEqual(parse_color("#abc"), Color(170, 187, 204))

    def test_rgb_function(self):
        self.assertEqual(parse_color("rgb(1, 2, 3)"), Color(1, 2, 3))

    def test_named(self):
        self.assertEqual(parse_color("red"), Color(255, 0, 0))

    def test_none(self):
        self.assertIsNone(parse_color("none"))

    def test_unknown_raises(self):
        with self.assertRaises(SvgUnsupportedError):
            parse_color("chartreuse")


class RenderTest(unittest.TestCase):
    def test_rect_fills_center(self):
        canvas = render_svg(
            wrap('<rect x="25" y="25" width="50" height="50" fill="#ff0000"/>'),
            20,
            10,
            backend=BRAILLE,
            mode=ColorMode.TRUECOLOR,
        )
        cell = canvas.get(10, 5)
        self.assertNotEqual(cell.ch, " ")
        self.assertEqual(cell.fg, Color(255, 0, 0))

    def test_stroke_only_line(self):
        canvas = render_svg(
            wrap('<line x1="0" y1="50" x2="100" y2="50" stroke="#ffffff" stroke-width="2"/>'),
            20,
            10,
            backend=BRAILLE,
        )
        self.assertNotEqual(canvas.get(10, 5).ch, " ")
        self.assertEqual(canvas.get(10, 0).ch, " ")

    def test_full_background_becomes_canvas_bg(self):
        svg = wrap(
            '<rect width="100" height="100" fill="#0d1117"/>'
            '<circle cx="50" cy="50" r="15" fill="#ff0000"/>'
        )
        canvas = render_svg(svg, 20, 10, backend=BRAILLE)
        corner = canvas.get(0, 0)
        self.assertEqual(corner.bg, Color(13, 17, 23))
        self.assertEqual(corner.ch, " ")
        self.assertEqual(canvas.get(10, 5).fg, Color(255, 0, 0))

    def test_letterbox_margins_do_not_get_background(self):
        svg = wrap('<rect width="200" height="100" fill="#101010"/>', viewbox="0 0 200 100")
        canvas = render_svg(svg, 20, 10, backend=BRAILLE)
        self.assertIsNone(canvas.get(10, 0).bg)
        self.assertEqual(canvas.get(10, 5).bg, Color(16, 16, 16))

    def test_empty_svg_renders_blank(self):
        canvas = render_svg(wrap(""), 12, 4, backend=BRAILLE)
        self.assertEqual(canvas.to_plain().strip(), "")

    def test_half_backend_renders(self):
        canvas = render_svg(wrap('<circle cx="50" cy="50" r="30" fill="#ff0000"/>'), 10, 5, backend=HALF)
        text = canvas.to_plain()
        self.assertTrue(any(char in text for char in "▀▄█"))

    def test_polygon_is_closed_and_filled(self):
        canvas = render_svg(
            wrap('<polygon points="50,10 90,90 10,90" fill="#00ff00"/>'),
            20,
            10,
            backend=BRAILLE,
        )
        self.assertNotEqual(canvas.get(10, 7).ch, " ")


if __name__ == "__main__":
    unittest.main()
