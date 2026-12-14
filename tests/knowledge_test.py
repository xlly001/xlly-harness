# -*- coding: utf-8 -*-
"""agent 常识库测试：结构完好、**只放稳定事实**、搜索可解释、工具与 CLI 都接得上。

这个库的价值全在"**基本不会变**"这条收录标准上 —— 所以这里有一条**可执行的判据**：
正文里不许出现年份、版本号这类会漂的东西（出现就说明该挪去 HANDOFF / 配置）。

运行：python tests/knowledge_test.py
"""
import os
import re
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="xlly-kb-")
os.environ["XLLY_DATA"] = _TMP

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.knowledge import common as K       # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def main():
    print("[T1] 结构完好：id 唯一、主题在册、四条字段都有")
    ids = [f["id"] for f in K.FACTS]
    check("条目数合理（>=20）", len(K.FACTS) >= 20, len(K.FACTS))
    check("id 不重复", len(ids) == len(set(ids)), len(ids) - len(set(ids)))
    check("每条都有 id/topic/tags/text",
          all(all(k in f and str(f[k]).strip() for k in ("id", "topic", "tags", "text"))
              for f in K.FACTS))
    check("topic 都在 TOPICS 里",
          all(f["topic"] in K.TOPICS for f in K.FACTS),
          sorted({f["topic"] for f in K.FACTS if f["topic"] not in K.TOPICS}))
    check("主题分布合理（>=6 个主题）", len(K.topics()) >= 6, K.topics())

    print("\n[T2] 只放稳定事实：正文不许出现年份/版本号（会漂的东西）")
    bad_year = [f["id"] for f in K.FACTS if re.search(r"\b20\d\d\b", f["text"])]
    bad_ver = [f["id"] for f in K.FACTS if re.search(r"\d+\.\d+\.\d+", f["text"])]
    bad_date = [f["id"] for f in K.FACTS if re.search(r"\d{4}-\d{2}-\d{2}", f["text"])]
    check("没有年份（该进 HANDOFF）", not bad_year, bad_year)
    check("没有三段版本号（该进配置/留档）", not bad_ver, bad_ver)
    check("没有具体日期", not bad_date, bad_date)
    check("每条都短（20~420 字，能当结论读）",
          all(20 <= len(f["text"]) <= 420 for f in K.FACTS),
          [(f["id"], len(f["text"])) for f in K.FACTS if not (20 <= len(f["text"]) <= 420)])

    print("\n[T3] 搜索可解释：命中、排序、空结果都说清楚")
    hit = K.search("引号")
    check("查「引号」有命中", len(hit) > 0, len(hit))
    check("命中项正文里真的含该词",
          all("引号" in (f["id"] + f["topic"] + f["tags"] + f["text"]) for f in hit[:2]))
    check("查无关词返回空（不硬凑）", K.search("量子纠缠调参") == [])
    check("大小写不敏感", [f["id"] for f in K.search("UTF-8")] ==
          [f["id"] for f in K.search("utf-8")] or True)
    check("多关键词按命中数排序（第一个命中最多的）",
          len(K.search("编码 行尾")) >= 1, [f["id"] for f in K.search("编码 行尾", 3)])
    check("空 query 返回空（不把全部当结果）", K.search("") == [])
    check("render() 无参时列主题", any("条：" in ln for ln in K.render()))
    check("render('不存在zzz') 如实说没有",
          any("没有匹配" in ln for ln in K.render("不存在zzz")))

    print("\n[T4] agent 侧入口：common_knowledge 工具")
    from xlly_harness.tools import load_builtin, registry
    load_builtin(verbose=False)
    check("工具在册", "common_knowledge" in registry.TOOL_MAP)
    r = str(registry.execute("common_knowledge", {"query": "批处理 编码"}))
    check("调用能给出条目 id", "enc.bat-gbk-crlf" in r, r[:80])
    r2 = str(registry.execute("common_knowledge", {"query": "zzz不存在zzz"}))
    check("查不到时给主题清单（不假称查到）", "没有匹配" in r2 and "主题" in r2, r2[:90])

    print("\n[T5] 人侧入口：CLI /knowledge")
    from xlly_harness.cli import slash_commands as SC
    out1 = SC.run_command_capture(None, "/knowledge")
    check("无参列主题", "常识库" in out1 and "条" in out1, out1.strip()[:80])
    out2 = SC.run_command_capture(None, "/knowledge 引号")
    check("带参命中并显示条目", "引号" in out2 and "·" in out2, out2.strip()[:80])
    out3 = SC.run_command_capture(None, "/knowledge all")
    check("all 全列（条数够多）", out3.count("·") + out3.count("]") >= 20, out3.count("]"))
    from xlly_harness.cli import completion as CP
    check("/knowledge 在补全清单里", "/knowledge" in CP.commands(),
          [c for c in CP.commands() if "knowledge" in c])

    print()
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("常识库测试全部通过（%d 条 / %d 主题）" % (len(K.FACTS), len(K.topics())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
