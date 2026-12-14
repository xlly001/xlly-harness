# -*- coding: utf-8 -*-
"""回归测试：read_file 的 offset/limit 必须按【行】而不是按字符。

[2026-10-22 新增] 起因是实测踩到：
  read_file(path, offset=1, limit=45) 返回的第一行是 "mport os"
  —— 开头的 "i" 被切掉，因为它按字符切而不是按行跳过。

这类错位特别阴险：内容看着像对的，只是少了几个字，光看输出很难发现。
所以钉死几条：
  · offset=0 读到的第一行必须完整（含首字符）
  · offset=n 必须正好跳过 n 行
  · 超范围返回 (空) 而不是报错
  · 负数 offset 夹到 0，limit<=0 夹到 1
  · 中文文件也按行切（多字节字符不能被劈开）
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.tools.registry import execute

ok = 0
bad = 0


def check(name, cond, extra=""):
    global ok, bad
    if cond:
        ok += 1
        print("  [ok] %s %s" % (name, extra))
    else:
        bad += 1
        print("  [!!] %s %s" % (name, extra))


def write_tmp(text):
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False,
                                     encoding="utf-8", newline="") as fh:
        fh.write(text)
        return fh.name


def rd(path, offset=None, limit=None):
    args = {"path": path}
    if offset is not None:
        args["offset"] = offset
    if limit is not None:
        args["limit"] = limit
    return execute("read_file", args)


def main():
    p = write_tmp("第一行\n第二行\n第三行\n第四行\n最后的 abcdefgh\n")

    print("== 1. offset 按行 ==")
    out = rd(p, 0, 2)
    check("offset=0,limit=2 -> 前两行", out == "第一行\n第二行\n", repr(out))
    out = rd(p, 1, 1)
    check("offset=1,limit=1 -> 只有第二行", out == "第二行\n", repr(out))
    out = rd(p, 4, 1)
    check("offset=4 -> 最后一行完整", out.startswith("最后的"),
          repr(out))
    check("最后一行没被切头", "abcdefgh" in out, repr(out))

    print("\n== 2. 整文件读 ===")
    out = rd(p)
    check("默认读到全部 5 行", out.count("\n") == 5, "%d 换行" % out.count("\n"))

    print("\n== 3. 边界 ==")
    out = rd(p, 999, 3)
    check("超范围 -> (空)", out == "(空)", repr(out))
    out = rd(p, -5, 2)
    check("负数 offset -> 夹到 0", out == "第一行\n第二行\n", repr(out))
    out = rd(p, 0, 0)
    check("limit=0 -> 夹到 1 行", out == "第一行\n", repr(out))

    print("\n== 4. 不会被劈开字符 ==")
    # 全部是 3 字节中文，按字符切 vs 按行切在这里结果相同，
    # 但按行读必须保证每行是完整语义单元
    out = rd(p, 1, 2)
    lines = out.split("\n")
    check("每行都是完整中文行",
          lines[0] == "第二行" and lines[1] == "第三行", repr(lines))

    print("\n== 5. 不存在的文件 ==")
    out = rd(r"E:\definitely\not\here\nope.txt", 0, 5)
    check("返回 [错误] 而不是抛异常", out.startswith("[错误]"), repr(out[:40]))

    os.unlink(p)
    print("\n结果: %d 通过 / %d 失败" % (ok, bad))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
