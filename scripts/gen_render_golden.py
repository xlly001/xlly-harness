#!/usr/bin/env python3
"""生成 / 比对 `rich.render_block` 的 golden 输出（WP5 重构基线）。

[2026-10-26 WP5] `cli/rich.py` 现在用 6 层猴补丁重定义 `render_block`，要把它们
收成 `BLOCK_RENDERERS` 注册表。重构前必须有一份**逐字**基线，重构后 diff 为空
才算行为不变。本脚本复用 `tests/block_audit.py` 的样本与宽度，避免第二份清单。

用法：
    python scripts/gen_render_golden.py                 # 写 docs/evidence/render-golden-before.txt
    python scripts/gen_render_golden.py <out>           # 指定输出
    python scripts/gen_render_golden.py compare <base>  # 重新生成并比对，有差异退出 1

约定：每档宽度先设 COLUMNS（与 block_audit 同口径），再渲染 49 个样本块。

[2026-11-06 WP5] 基线覆盖度补强：block_audit 的 49 个样本只证明「不溢出」，
对「字节不变」来说输入面太窄（没有空输入、没有不可断的超长行、没有控制
序列、没有非 dict 输入）。这里追加一批 **仅用于 golden** 的样本，不修改
block_audit 的语义（它的判据是显示宽度，控制序列在它那里属于噪声）。
扩展样本只跑 40/80/160 三档，避免基线文件无意义膨胀。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from xlly_harness.cli import rich as R                      # noqa: E402
import block_audit as BA                                     # noqa: E402

# ── 扩展样本（golden 专用，不并入 block_audit）────────────────────────
EXTRA_WIDTHS = (40, 80, 160)
_LONGP = "/" + "/".join(["segment"] * 60)
_ZWJ = "\U0001F468\u200d\U0001F469\u200d\U0001F467\u200d\U0001F466"

EXTRA_SAMPLES = {
    # —— 空输入：字段存在但内容为空 ——
    "x_empty_dict": {},
    "x_empty_text": {"type": "text", "text": ""},
    "x_empty_title": {"type": "title", "text": ""},
    "x_empty_quote": {"type": "quote", "text": ""},
    "x_empty_code": {"type": "code", "text": ""},
    "x_empty_list": {"type": "list", "items": []},
    "x_empty_numbered": {"type": "numbered", "items": []},
    "x_empty_kv": {"type": "kv", "pairs": {}},
    "x_empty_kv_grid": {"type": "kv_grid", "pairs": {}},
    "x_empty_table": {"type": "table", "headers": [], "rows": []},
    "x_empty_data_table": {"type": "data_table", "columns": [], "rows": []},
    "x_empty_tree": {"type": "tree", "children": {}},
    "x_empty_columns": {"type": "columns", "cols": []},
    "x_empty_steps": {"type": "steps", "items": []},
    "x_empty_progress": {"type": "progress", "value": 0},
    "x_empty_next_steps": {"type": "next_steps", "items": []},
    "x_empty_refs": {"type": "refs", "items": []},
    "x_empty_section": {"type": "section"},
    "x_empty_card": {"type": "card"},
    "x_empty_gantt": {"type": "gantt", "tasks": []},
    # —— 超长行 / 不可断词 / 深路径 ——
    "x_long_ascii": {"type": "text", "text": "x" * 500},
    "x_long_words": {"type": "text", "text": " ".join(["word"] * 120)},
    "x_long_path": {"type": "text", "text": _LONGP},
    "x_long_cjk": {"type": "text", "text": "汉" * 240},
    "x_long_list_item": {"type": "list", "items": ["y" * 300]},
    "x_long_numbered_item": {"type": "numbered", "items": ["z" * 300]},
    "x_long_kv": {"type": "kv", "pairs": {"k": "v" * 300}},
    "x_long_code": {"type": "code", "lang": "python",
                    "text": "v = '" + "w" * 240 + "'"},
    "x_long_table_cell": {"type": "table", "headers": ["k"],
                          "rows": [["c" * 200]]},
    # —— 宽字符 / 组合字符 / 歧义宽度 ——
    "x_cjk_mix": {"type": "text",
                  "text": "中文ＡＢＣ，全角标点！？；：（）【】"},
    "x_emoji": {"type": "text",
                "text": _ZWJ + " \U0001F44D\U0001F3FD \U0001F1E8\U0001F1F3 "
                        "\u2705\u274C\u26A0\uFE0F"},
    "x_combining": {"type": "text",
                    "text": "e\u0301a\u0300n\u0303 o\u0308 \u0301"},
    "x_ambiguous": {"type": "text",
                    "text": "\u2605\u2606\u25CB\u25CF\u25CE\u25C7\u25C6"
                            "\u25A1\u25A0\u25B3\u25B2\u203B\u2192\u2190"},
    "x_katakana": {"type": "text", "text": "\uFF71\uFF72\uFF73 \u30A2\u30A4\u30A6"},
    # —— 控制序列 / 零宽字符 ——
    "x_embedded_sgr": {"type": "text",
                       "text": "\x1b[31mred\x1b[0m plain \x1b[1mbold\x1b[0m"},
    "x_osc8": {"type": "text",
               "text": "\x1b]8;;https://example.com\x1b\\link\x1b]8;;\x1b\\"},
    "x_crlf_tabs": {"type": "text", "text": "a\r\nb\tc\rd"},
    "x_nul_bel": {"type": "text", "text": "a\x00b\x07c"},
    "x_cursor_seq": {"type": "text", "text": "\x1b[2J\x1b[Hclear"},
    "x_backspace": {"type": "text", "text": "abc\b\bX"},
    "x_zwsp_bom": {"type": "text", "text": "\ufeffa\u200bb\u200dc"},
    # —— 结构边界：分栏 / 深树 / 宽表 ——
    "x_list_many": {"type": "list", "items": ["条目%d" % i for i in range(12)]},
    "x_numbered_many": {"type": "numbered",
                        "items": ["步骤%d" % i for i in range(12)]},
    "x_deep_tree": {"type": "tree", "root": "根/",
                    "children": {"一级": {"二级": {"三级": {"四级": "叶子"}}}}},
    "x_wide_table": {"type": "table",
                     "headers": ["a", "b", "c", "d", "e", "f"],
                     "rows": [["1", "2", "3", "4", "5", "6"],
                              ["较长内容", "x", "yy", "zzz", "wwww", "vvvvv"]]},
    "x_kv_grid3": {"type": "kv_grid", "cols": 3,
                   "pairs": {"k%d" % i: "v%d" % i for i in range(6)}},
    "x_steps_many": {"type": "steps",
                     "items": [{"title": "步骤%d" % i, "status": "done"}
                               for i in range(8)]},
    # —— 非法输入：入口守卫 ——
    "x_invalid_str": "just a string",
    "x_invalid_none": None,
    "x_invalid_int": 123,
    "x_invalid_list": ["a", "b"],
    "x_unknown_type": {"type": "definitely_unknown", "text": "x"},
}


def _samples():
    merged = dict(BA.SAMPLES)
    for name, blk in EXTRA_SAMPLES.items():
        if name in merged:
            raise SystemExit("[!!] 扩展样本与 block_audit 重名：%s" % name)
        merged[name] = blk
    return merged


def _cases():
    """(宽度, 样本名) 清单：基础样本全档，扩展样本三档。"""
    out = [(w, name) for w in BA.WIDTHS for name in sorted(BA.SAMPLES)]
    out += [(w, name) for w in EXTRA_WIDTHS for name in sorted(EXTRA_SAMPLES)]
    return out


def render_all():
    """按 (宽度, 样本名) 顺序渲染，返回 [(header, text)]。"""
    merged = _samples()
    out = []
    for w, name in _cases():
        os.environ["COLUMNS"] = str(w)
        blk = merged[name]
        try:
            text = R.render_block(blk)
        except Exception as e:                                # noqa: BLE001
            text = "<<EXC %s: %s>>" % (type(e).__name__, e)
        out.append(("### %s @ %d" % (name, w), text if isinstance(text, str)
                    else repr(text)))
    return out


def write_golden(path):
    pairs = render_all()
    _dir = os.path.dirname(path)
    if _dir:
        os.makedirs(_dir, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for header, text in pairs:
            f.write(header + "\n")
            f.write(text.rstrip("\n") + "\n")
    print("[ok] %d 组 -> %s" % (len(pairs), path))
    return 0


def compare(base):
    if not os.path.isfile(base):
        print("[!!] 基线不存在：%s" % base)
        return 2
    # newline=""：基线里刻意包含 \r / \r\n（控制序列样本），
    # 用默认的通用换行会把它们读成 \n，等于把这类样本静默洗掉。
    with open(base, encoding="utf-8", newline="") as f:
        want = f.read()
    pairs = render_all()
    got = "".join(h + "\n" + t.rstrip("\n") + "\n" for h, t in pairs)
    if got == want:
        print("[ok] %d 组逐字一致：%s" % (len(pairs), base))
        return 0
    import difflib
    diff = list(difflib.unified_diff(
        want.splitlines(True), got.splitlines(True),
        fromfile="golden-before", tofile="golden-now", n=2))
    print("".join(diff[:200]))
    print("[!!] 有差异：%d 组输入，共 %d 行 diff（只显示前 200 行）"
          % (len(pairs), len(diff)))
    return 1


def main(argv):
    if len(argv) >= 2 and argv[1] == "compare":
        if len(argv) < 3:
            print("用法：python scripts/gen_render_golden.py compare <base-file>")
            return 2
        return compare(argv[2])
    out = argv[1] if len(argv) >= 2 else os.path.join(
        ROOT, "docs", "evidence", "render-golden-before.txt")
    return write_golden(out)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
