# -*- coding: utf-8 -*-
"""裸数字自检：列出报告里没有口径后缀的数字。

用法::

    cd xlly-harness
    python outputs/sel-invariant/number_audit.py            # 只列，不阻断
    python outputs/sel-invariant/number_audit.py --check    # 有裸数字则退出码 1
    python outputs/sel-invariant/number_audit.py --self-test # 资格自测：注入样本必须全报
    python outputs/sel-invariant/number_audit.py other.md   # 指定文件

口径的定义
----------
一个数字算「有口径」，当且仅当它所在的行（表格行则加上表头与紧邻的说明行）
出现以下三类标记之一：

* **测量函数**：``测量函数`` / ``口径`` / ``判据`` / ``阈值`` / ``下限`` /
  ``实测`` / ``复测`` / ``亮度`` / ``可见度``
* **输入集合**：``BIND=0`` / ``BIND=1`` / ``前景`` / ``全角色`` / ``正文`` /
  ``装饰`` / ``个工具`` / ``注册工具`` / ``合成`` / ``用例`` / ``场景`` /
  ``cell``
* **底色 / 背景**：``canvas`` / ``surface`` / ``elevated`` / ``sunken`` /
  ``紫底`` / ``灰底`` / ``选中底`` / ``拖选`` / ``聚焦`` / ``底色`` /
  ``背景`` / ``底``

豁免类别（这些不是「口径未定」，不参与检查）
--------------------------------------------
1. 围栏代码块 ``` ... ``` 内的全部内容；
2. 行内代码 ``...`` 内的字面量（十六进制、文件名:行号、SGR 参数等）；
3. 章节号（``§3.9``）、验收编号 ``C1``–``C6``、任务号 ``T740``、
   规则号 ``R136.99`` / ``AC136.99.27``、日期 ``2026-11-10``、
   三段式版本号 ``0.44.5``；
4. 标题行（``#`` 开头）：标题里的编号是结构标识，不是测量值；
5. 自描述单位：``个用例`` / ``个工具`` / ``个场景`` / ``个 key`` /
   ``个槽`` / ``处`` / ``个 cell`` 等，单位本身已经限定了集合。

局限
----
本脚本只认「同行/同表出现口径词」，不做语义理解：它能把**裸数字**列出来，
但不能证明已限定的数字就写对了口径。口径本身仍由 §3.9–§3.14 的实测表负责。

资格自测
--------
只在事故现场能命中、修好后归零的检测器才算检测器。``--self-test`` 做两组证明：

* **必报**：注入一段**已知无口径**的文本，断言四个数字被全部报出；
* **不误报**：三个好样本各自 0 误报——A 整行带口径、B 口径混排（只许报裸的那行）、
  C 边界豁免（行内代码 / 章节号 / 验收号 / 任务号 / 日期 / 版本 / 围栏块）。

误报是最容易被 ``# noqa`` 关掉的东西，所以好样本必须多于一个。全通过才退出 0。
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PATH = os.path.join(HERE, "report.md")

#: 三类口径标记，任一出现即视为本行已限定。
CALIBER = (
    # 测量函数
    "测量函数", "口径", "判据", "阈值", "下限", "实测", "复测",
    "亮度", "可见度",
    # 输入集合
    "BIND=0", "BIND=1", "前景", "全角色", "正文", "装饰",
    "个工具", "注册工具", "合成", "用例", "场景", "cell",
    # 底色 / 背景
    "canvas", "surface", "elevated", "sunken", "紫底", "灰底",
    "选中底", "拖选", "聚焦", "底色", "背景", "底",
)

#: 自描述单位：数字紧跟这些单位时，集合已被单位本身说明。
SELF_UNITS = (
    "个用例", "个工具", "个场景", "个 cell", "个cell", "个 key", "个key",
    "个槽", "处", "个文件", "个提交", "个字符", "个像素", "个字节",
)

#: 需要口径的数字形态（只挑「有歧义」的，不查裸整数）。
NUMBER_PATTERNS = (
    # 百分比、对比度比值
    re.compile(r"\d+(?:\.\d+)?\s*%"),
    re.compile(r"\d+(?:\.\d+)?\s*:\s*1"),
    # 小数（对比度 / 亮度）；三段式版本号会先被剔除
    re.compile(r"\d+\.\d+"),
    # 带歧义单位的计数：色 / 角色 / 组 / 条 / 唯一色
    re.compile(r"\d+\s*[–-]?\s*\d*\s*(?:色|个[^\s，。；、]{0,6}角色|组|条|个唯一(?:色|图标))"),
    # 「N 个」后没有自描述名词
    re.compile(r"\d+\s*个(?![\s，。；、])"),
)

#: 结构标识 / 字面量，先剔除再找数字。
EXEMPT = (
    re.compile(r"`[^`]*`"),                       # 行内代码
    re.compile(r"#[0-9A-Fa-f]{3,8}\b"),            # 十六进制色
    re.compile(r"§\s*\d+(?:\.\d+)*"),              # 章节引用
    re.compile(r"\bC[1-6]\b"),                     # 验收编号
    re.compile(r"\bT\d{3}\b"),                     # 任务号
    re.compile(r"\b(?:R|AC)\d+(?:\.\d+)+\b"),      # 规则 / 验收编号
    re.compile(r"\b\d{4}-\d{2}-\d{2}\b"),          # 日期
    re.compile(r"\b\d+\.\d+\.\d+\b"),              # 三段式版本号
    re.compile(r"\b[\w./-]+\.(?:py|md|json|log|txt):\d+\b"),  # 文件:行
    re.compile(r"\b(?:[0-9a-f]{7,40})\b"),         # commit sha
)


def _strip(text):
    for pat in EXEMPT:
        text = pat.sub(" ", text)
    return text


def _has_caliber(text):
    return any(mark in text for mark in CALIBER)


def _self_unit(text, start, end):
    tail = text[end:end + 12]
    return any(tail.startswith(u) for u in SELF_UNITS)


def _numbers(text):
    """返回该行需要口径但可能未限定的数字片段。"""
    out = []
    for pat in NUMBER_PATTERNS:
        for m in pat.finditer(text):
            if _self_unit(text, m.start(), m.end()):
                continue
            out.append(m.group(0).strip())
    return out


def scan(path):
    with open(path, encoding="utf-8") as fh:
        return scan_lines(fh.read().split("\n"))


def scan_lines(lines):
    in_fence = False
    header = ""            # 当前表头
    caption = ""           # 表头紧邻的上一非空行（可带口径）
    prev_nonempty = ""
    hits = []

    for i, raw in enumerate(lines):
        stripped = raw.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            prev_nonempty = ""
            continue
        if in_fence:
            continue

        # 表格：记录表头；表头由「下一行是 |---|---|」识别。
        if stripped.startswith("|"):
            is_header = (i + 1 < len(lines)
                         and re.match(r"^\s*\|?[\s:|-]+\|?\s*$", lines[i + 1] or "")
                         and "---" in (lines[i + 1] or ""))
            if is_header:
                header = stripped
                caption = prev_nonempty
                prev_nonempty = stripped
                continue
        else:
            if stripped:
                header = ""
                caption = ""

        if stripped.startswith("#"):
            prev_nonempty = stripped
            continue

        clean = _strip(raw)
        nums = _numbers(clean)
        if not nums:
            if stripped:
                prev_nonempty = stripped
            continue

        qualified = (
            _has_caliber(raw)
            or (header and (_has_caliber(header) or _has_caliber(caption)))
        )
        if not qualified:
            seen = []
            for n in nums:
                if n not in seen:
                    seen.append(n)
            hits.append((i + 1, "、".join(seen), raw.strip()))

        if stripped:
            prev_nonempty = stripped

    return hits


#: 注入样本 1：已知**无口径**，四个数字都必须报出。
INJECT_BAD = "本版本命中 39个角色，基线 32 色，覆盖 12 组，比例 79.2%。"
#: 好样本 A：同一批数字，但整行带口径词，必须 0 误报。
INJECT_GOOD = "口径：BIND=0 前景 39个角色，基线 32 色，覆盖 12 组，比例 79.2%。"
#: 好样本 B：口径混排——第一行带口径、第二行裸写，必须**只**报第二行。
INJECT_MIXED = ("口径：BIND=0 前景 39个角色，基线 32 色。\n"
                "本版本命中 41个角色，比例 63.5%。")
#: 好样本 C：边界豁免——行内代码 / 章节号 / 验收号 / 任务号 / 日期 / 版本 / 围栏块。
#: 这一行刻意不含任何口径词，只有豁免规则能救它；救不下来就是误报。
INJECT_EXEMPT = ("## 3.9 口径表（2026-11-10）\n"
                 "见 `ui_spec.py:122`，`#7CC4FF` 与 `C1`–`C6`、`T740`、`v0.44.5`。\n"
                 "```\n"
                 "命中 39个角色，比例 79.2%\n"
                 "```")


def self_test():
    """资格自测：坏样本必须全报；三个好样本必须各自 0 误报（混排样本只报裸行）。"""
    bad_hits = scan_lines(INJECT_BAD.split("\n"))
    bad_nums = sum(len(h[1].split("、")) for h in bad_hits)
    good_hits = scan_lines(INJECT_GOOD.split("\n"))
    mixed_hits = scan_lines(INJECT_MIXED.split("\n"))
    exempt_hits = scan_lines(INJECT_EXEMPT.split("\n"))
    cases = [
        ("A 全带口径", not good_hits, "%d 行命中（应为 0）" % len(good_hits)),
        ("B 口径混排", len(mixed_hits) == 1 and mixed_hits[0][0] == 2,
         "%d 行命中（应为 1，且为第 2 行）" % len(mixed_hits)),
        ("C 边界豁免", not exempt_hits, "%d 行命中（应为 0）" % len(exempt_hits)),
    ]
    ok = bad_nums >= 4 and all(c[1] for c in cases)
    print("注入样本（无口径）：%s" % INJECT_BAD)
    for lineno, nums, line in bad_hits:
        print("  命中第 %d 行：%s" % (lineno, nums))
    for name, passed, detail in cases:
        print("好样本 %s：%s（%s）" % (name, "通过" if passed else "**失败**", detail))
    print("自测 %s：无口径样本报出 %d 个数字；三个好样本误报分别为 %d / %d / %d 行"
          % ("PASS" if ok else "FAIL", bad_nums, len(good_hits),
             len(mixed_hits), len(exempt_hits)))
    return 0 if ok else 1


def main(argv):
    if "--self-test" in argv:
        return self_test()
    args = [a for a in argv[1:] if not a.startswith("--")]
    check = "--check" in argv
    path = args[0] if args else DEFAULT_PATH
    if not os.path.exists(path):
        sys.stderr.write("找不到文件：%s\n" % path)
        return 2
    hits = scan(path)
    for lineno, nums, line in hits:
        print("%s:%d: %s :: %s" % (path, lineno, nums, line))
    print("\n裸数字 %d 行（口径规则见本文件顶部 docstring）" % len(hits))
    return 1 if (check and hits) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
