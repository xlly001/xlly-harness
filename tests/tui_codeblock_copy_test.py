# -*- coding: utf-8 -*-
"""[L06] 代码块独立复制：协议/分片/降级/焦点（HEAD 能力子集）。

2026-11-14 回退说明：本测试最初随 `36c83c1f` 一起入库，但当时只落了
`xlly_harness/cli/tui_codeblock.py`（协议实现）与本文件；`tui_msgview` 的
薄封装（`codeblock_blocks` / `codeblock_marker` / OSC52 再导出）与全部
`tui.codeblock.*` i18n 数据**从未入库**。因此这里改为只依赖 HEAD 已有的名字：

  · 协议函数从 `tui_codeblock` 导入（它在 HEAD）；
  · 代码块摊平用本文件内的 `blocks_of`（与未入库的 `codeblock_blocks` 同语义，
    基于 HEAD 已有的 `_fenced_blocks`）；
  · 渲染编号（`codeblock_marker`）与 10 key × 10 语种的 i18n 走查属于未入库能力，
    本文件不再断言，等该线实现入库时由该线补回。

保留的覆盖点：
  1. OSC52 base64 编码、单条序列；
  2. 分片可独立解码、拼回原文；
  3. 超长显式降级、不写半截；
  4. 终端不支持时降级为纯文本；
  5. 写入失败 / 空块；
  6. 多行保留换行/缩进/行尾空白；
  7. 键盘焦点按块序切换、可回绕；
  9. 块级胶囊仍限定在自己的首行；
 11. 体积三口径（原始字节 / base64 字符 / 序列字节）。

运行：python tests/tui_codeblock_copy_test.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

os.environ["XLLY_FORCE_COLOR"] = "1"
os.environ.setdefault("COLORTERM", "truecolor")

import base64                                    # noqa: E402
import shutil                                    # noqa: E402
import tempfile                                  # noqa: E402

from xlly_harness.cli import tui_app as V        # noqa: E402
from xlly_harness.cli.tui_codeblock import (      # noqa: E402
    OSC52_MAX_CHARS, copy_codeblock_text, copy_focused_codeblock,
    cycle_codeblock_focus, focused_codeblock, osc52_capability,
    osc52_sequences,
)
from xlly_harness.cli.tui_msgview import (        # noqa: E402
    _dw, _fenced_blocks, copy_pill_geometry,
)
from tui_app_test import _app                     # noqa: E402

FAILS = []
FENCE = "`" * 3
OSC_PREFIX = "\x1b]52;c;"
OSC_END = "\x07"


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def blocks_of(st):
    """整段对话的代码块摊平（与未入库的 `codeblock_blocks` 同语义）。

    ``idx`` 是消息下标，``local`` 是该消息内第几块（1 起）；只收 assistant。
    """
    out = []
    for idx, m in enumerate(getattr(st, "msgs", ()) or ()):
        if str(getattr(m, "kind", "") or "") != "assistant":
            continue
        text = str(getattr(m, "text", "") or "")
        if "```" not in text:
            continue
        for local, (_lang, code) in enumerate(_fenced_blocks(text), 1):
            out.append({"idx": idx, "local": local, "code": code})
    return out


class Collector(object):
    """内存剪贴板收集器：替代真实写入接口，测试全程不碰系统剪贴板。"""

    def __init__(self, ok=True):
        self.seqs = []
        self.ok = ok

    def __call__(self, seq):
        self.seqs.append(seq)
        return self.ok

    def payloads(self):
        return [_payload(s) for s in self.seqs]

    def text(self):
        return base64.b64decode("".join(self.payloads())).decode("utf-8")


def _payload(seq):
    return seq[len(OSC_PREFIX):-len(OSC_END)]


def _ok_env():
    # Windows Terminal：有 WT_SESSION，即便 TERM 为空也认 OSC52。
    return {"WT_SESSION": "1", "TERM": ""}


def main():
    tmp = tempfile.mkdtemp(prefix="xlly-codeblock-")
    old_data = os.environ.get("XLLY_DATA")
    os.environ["XLLY_DATA"] = tmp

    def _clean():
        if old_data is None:
            os.environ.pop("XLLY_DATA", None)
        else:
            os.environ["XLLY_DATA"] = old_data
        shutil.rmtree(tmp, ignore_errors=True)

    try:
        run()
    finally:
        _clean()

    print()
    if FAILS:
        print("FAILED %d: %s" % (len(FAILS), ", ".join(FAILS)))
        return 1
    print("ALL OK")
    return 0


def run():
    print("== ① OSC52：base64 编码、单条序列 ==")
    text = "def f():\n    return '中文'   \n"
    c = Collector()
    res = copy_codeblock_text(text, emit=c, env=_ok_env())
    check("状态 ok", res["status"] == "ok", res["status"])
    check("只发一条序列", len(c.seqs) == 1, len(c.seqs))
    check("序列以 OSC52 头开始、BEL 收尾",
          c.seqs[0].startswith(OSC_PREFIX) and c.seqs[0].endswith(OSC_END),
          c.seqs[0][:12])
    check("base64 载荷可解回原文（含行尾空格）", c.text() == text, c.text())
    check("载荷是标准 base64",
          base64.b64encode(text.encode("utf-8")).decode("ascii")
          == _payload(c.seqs[0]))

    print("== ② 分片：每片可独立解码，拼回仍是原文 ==")
    long_text = "".join("line_%03d  \n" % i for i in range(120))
    enc = osc52_sequences(long_text, chunk_chars=64, max_chars=OSC52_MAX_CHARS)
    check("分片数 > 1", enc["chunks"] > 1, enc["chunks"])
    check("分片对齐 4 字符（可独立解码）",
          all(len(p) % 4 == 0 for p in [_payload(s) for s in enc["sequences"]]))
    joined = base64.b64decode(
        "".join(_payload(s) for s in enc["sequences"])).decode("utf-8")
    check("拼接后与原文逐字节相同", joined == long_text,
          (len(joined), len(long_text)))
    c2 = Collector()
    res2 = copy_codeblock_text(long_text, emit=c2, env=_ok_env(),
                               chunk_chars=64)
    check("多片状态标记为 chunked", res2["status"] == "chunked",
          res2["status"])
    check("多片全量写出，不丢片", len(c2.seqs) == enc["chunks"], len(c2.seqs))

    print("== ③ 超长：显式降级，绝不静默截断 ==")
    huge = "x" * 5000
    c3 = Collector()
    res3 = copy_codeblock_text(huge, emit=c3, env=_ok_env(), max_chars=100)
    check("状态 too_long", res3["status"] == "too_long", res3["status"])
    check("一条序列都不写（不写半截）", c3.seqs == [], len(c3.seqs))
    check("原文原样带回，供降级显示", res3["text"] == huge, len(res3["text"]))

    print("== ④ 终端不支持：降级为纯文本 + 提示 ==")
    cap = osc52_capability({"TERM": "dumb"})
    check("dumb 终端判定不支持", cap["ok"] is False, cap)
    c4 = Collector()
    res4 = copy_codeblock_text("print(1)", emit=c4, env={"TERM": "dumb"})
    check("状态 unsupported", res4["status"] == "unsupported", res4["status"])
    check("不写任何序列", c4.seqs == [], len(c4.seqs))
    check("纯文本降级内容可用", res4["text"] == "print(1)", res4["text"])
    check("WT_SESSION 能识别为支持",
          osc52_capability({"WT_SESSION": "1", "TERM": ""})["ok"] is True)

    print("== ⑤ 写入失败 / 空块 ==")
    res5 = copy_codeblock_text("a=1", emit=Collector(ok=False), env=_ok_env())
    check("写出返回 False → failed", res5["status"] == "failed", res5["status"])
    res6 = copy_codeblock_text("", emit=Collector(), env=_ok_env())
    check("空内容 → empty", res6["status"] == "empty", res6["status"])

    print("== ⑥ 多行：换行/缩进/行尾空白原样保留 ==")
    src = ("说明\n\n" + FENCE + "python\n"
           "  indented = 1   \n\ttabbed\t\n" + FENCE + "\n")
    st0 = type("S", (), {})()
    st0.msgs = [V.Msg("assistant", src)]
    blks = blocks_of(st0)
    check("识别到 1 个代码块", len(blks) == 1, len(blks))
    code = blks[0]["code"] if blks else ""
    check("行首缩进保留", code.startswith("  indented = 1   "), repr(code))
    check("行尾空格保留", code.split("\n")[0].endswith("   "), repr(code))
    check("制表符与行尾制表符保留", "\n\ttabbed\t" in code, repr(code))
    check("围栏本身不进入复制源", FENCE not in code, repr(code))

    print("== ⑦ 键盘焦点：跨消息按顺序编号、可回绕 ==")
    two = ("A\n\n" + FENCE + "python\nx = 1\n" + FENCE + "\n\n"
           + FENCE + "diff\n-a\n+b\n" + FENCE + "\n")
    one = "B\n\n" + FENCE + "python\ny = 2\n" + FENCE + "\n"
    st = type("S", (), {})()
    st.msgs = [V.Msg("assistant", two), V.Msg("user", "hi"),
               V.Msg("assistant", one)]
    blocks = blocks_of(st)
    check("共识别 3 块（用户消息不计）", len(blocks) == 3,
          [(b["idx"], b["local"]) for b in blocks])
    order = []
    for _ in range(4):
        b = cycle_codeblock_focus(st, blocks)
        order.append((b["idx"], b["local"]) if b else None)
    check("焦点顺序正确并回绕",
          order == [(0, 1), (0, 2), (2, 1), (0, 1)], order)
    check("导航态被打开", getattr(st, "_codeblock_nav", False) is True)
    cur = focused_codeblock(st, blocks)
    check("focused 与当前焦点一致", cur["code"] == blocks[0]["code"],
          cur["code"])

    c7 = Collector()
    res7 = copy_focused_codeblock(st, blocks, emit=c7, env=_ok_env())
    check("复制的是聚焦块正文", res7["status"] == "ok"
          and c7.text() == blocks[0]["code"], c7.text())

    empty_st = type("S", (), {})()
    empty_st.msgs = [V.Msg("user", "hi")]
    res8 = copy_focused_codeblock(empty_st, [], emit=Collector(), env=_ok_env())
    check("无代码块 → no_block", res8["status"] == "no_block", res8["status"])

    print("== ⑨ 块级胶囊仍限定在自己的首行 ==")
    app2, _c2, _t2 = _app()
    app2.st.msgs = [V.Msg("assistant", two)]
    g = app2._conversation_geom()
    app2.st._conv_hover = (0, "assistant")
    copy_pill_geometry(app2.st, g["w"], 0, g["top"], g["conv_h"])
    pills = [p for p in app2.st._code_pills if p.get("row") and p.get("code")]
    check("两块各有一枚块级胶囊", len(pills) == 2, len(pills))
    if len(pills) == 2:
        check("两块胶囊行不同", pills[0]["row"] != pills[1]["row"],
              (pills[0]["row"], pills[1]["row"]))
        check("块 1 命中自己", pills[0]["code"] == "x = 1", pills[0]["code"])
        check("块 2 命中自己", pills[1]["code"] == "-a\n+b", pills[1]["code"])

    print("== ⑪ 体积三口径：①原始字节 ②base64 字符 ③序列字节 ==")
    cn = "中" * 20000
    e = osc52_sequences(cn)
    check("① 原始字节数按 UTF-8 计：60000", e["raw_bytes"] == 60000,
          e["raw_bytes"])
    check("② base64 字符数 = ceil(①/3)*4：80000",
          e["payload_chars"] == 80000, e["payload_chars"])
    check("6 万字节不判 too_long（上限卡的是②）", e["status"] == "ok",
          e["status"])
    check("分片数 40（80000/2048 向上取整）", e["chunks"] == 40, e["chunks"])
    seq_bytes = sum(len(s.encode("ascii")) for s in e["sequences"])
    check("③ 序列字节 = ② + 8×片数",
          seq_bytes == e["payload_chars"] + 8 * e["chunks"], seq_bytes)
    c11 = Collector()
    r11 = copy_codeblock_text(cn, emit=c11, env=_ok_env())
    check("同一块复制走 chunked", r11["status"] == "chunked", r11["status"])
    check("分片拼回仍是 20000 个中文字", c11.text() == cn, len(c11.text()))


if __name__ == "__main__":
    sys.exit(main())
