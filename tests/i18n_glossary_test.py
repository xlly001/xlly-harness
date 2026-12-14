#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""`xlly_harness/docs/i18n/glossary.py` 常驻测试（2026-11-10）。

覆盖四件事，负向与真实数据分开：
1. 合成样本负向对照：术语混用 / key 缺失 / 语种缺失 / 占位符不一致都必须抓到，
   干净样本必须不误报（由模块自带的 `_selftest` 承担）。
2. 真实语种文件：十个语种全部可读、基准分母非空、`语种缺失` 与 `key 缺失`
   是两个独立字段、每条缺失行都带可解析的 `文件:行号`。
3. 结构自洽：占位符审计的检查数不超过基准 key 数；术语命中必须首选+变体并存。
4. 报告与判据：`_render` 含结论行；重复运行计数稳定；占位符签名保留重复次数。

已登记进 `tests/run_quick.py` 的 QUICK（2026-11-12 迁回）；依赖文件与被测文件
必须一并入库，否则本套件在干净克隆上根本不存在。
"""
import datetime
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT, emit_list                     # noqa: E402

#: 被测依赖：必须来自仓库内真实文件。缺失时**显式判红并给出可读原因**，
#: 不允许退化成「import 失败/根本没跑」这种看不出根因的形态（2026-11-12 护栏）。
_GLOSSARY_DEP = os.path.join(ROOT, "xlly_harness", "docs", "i18n", "glossary.py")
if not os.path.isfile(_GLOSSARY_DEP):
    print("[!!] 依赖缺失，本套件拒绝空跑：%s" % _GLOSSARY_DEP)
    print("     该文件必须与 tests/i18n_glossary_test.py 一并入库（见 run_quick.py QUICK 登记）。")
    sys.exit(1)

_TMP = tempfile.mkdtemp(prefix="xlly_glossary_")
os.environ["XLLY_DATA"] = _TMP

from xlly_harness import i18n as I18N                     # noqa: E402
from xlly_harness.docs.i18n import glossary as G          # noqa: E402

FAILS = []
CHECKED = [0]


def check(name, cond, detail=""):
    """记录一条判定；失败进 FAILS，返回布尔值。"""
    CHECKED[0] += 1
    suffix = ("（%s）" % detail) if detail else ""
    if cond:
        print("  [ok] " + name + suffix)
    else:
        print("  [!!] " + name + suffix)
        FAILS.append(name)
    return bool(cond)


def _location_ok(location):
    """`文件:行号` 是否指向仓库内真实存在的文件。"""
    if not location or ":" not in location:
        return False
    path, _, line = location.rpartition(":")
    if not line.isdigit() or int(line) <= 0:
        return False
    return os.path.isfile(os.path.join(ROOT, path))


def _check_synthetic():
    """负向对照：四项审计必须都能抓到合成病态。"""
    ok, detail = G._selftest()
    check("合成样本自证（干净不误报 / 注病四类全中）", ok, detail)
    check("自证里语种缺失只有 ja", detail["missing_languages"] == ["ja"],
          detail["missing_languages"])
    check("自证里 key 缺失指到基准行号 4",
          ("demo.only_zh", "en", "mem/zh.py:4") in detail["missing_keys"])
    session_diff = (detail["placeholder_diff"].get("demo.session") or {}).get("en") or {}
    check("自证里占位符差异列出缺失 {n}",
          "{n}" in session_diff.get("missing", []), session_diff)


def _check_signature():
    """占位符签名口径：重复保留、转义忽略、畸形可识别。"""
    check("重复占位符保留次数", len(G._signature("{a}{a}")) == 2)
    check("转义大括号不算占位符", len(G._signature("{{literal}}")) == 0)
    check("字段/转换/格式说明都进签名",
          G._signature("{n!s:>3}") == (("n", "s", ">3"),))
    check("畸形模板有专用签名",
          G._signature("{broken")[0][0] == "__malformed__")
    check("签名差异按可读形式给出",
          G._sig_diff((("n", "", ""),), ())["missing"] == ["{n}"])


def _check_sources(report, sources):
    """十个语种源可读、口径一致、分母非空。"""
    readable = [lang for lang in G.LANGS if not sources[lang]["error"]]
    emit_list("十个预设语种源全部可读（缺失语种单独报）",
              len(readable) == 10, readable)
    if len(readable) != 10:
        FAILS.append("十个预设语种源全部可读")
    check("语种表恰为十项", len(G.LANGS) == 10, len(G.LANGS))
    check("语种表与 i18n.LANGS 一致", set(G.LANGS) == set(I18N.LANGS),
          sorted(set(G.LANGS) ^ set(I18N.LANGS)))
    baseline_keys = report["coverage"]["baseline_keys"]
    check("基准语种有分母（不是空跑）", baseline_keys > 0, baseline_keys)
    check("报告时点可解析", bool(report["generated_at"]),
          report["generated_at"])


def _check_coverage(report, sources):
    """语种缺失与 key 缺失分属两个字段；每条缺失带可解析位置。"""
    coverage = report["coverage"]
    check("语种缺失与 key 缺失是两个独立字段",
          "missing_languages" in coverage and "missing_keys" in coverage)
    emit_list("语种缺失清单为空", not coverage["missing_languages"],
              coverage["missing_languages"])
    bad = [row for row in coverage["missing_keys"]
           if not row.get("key") or row.get("language") not in G.LANGS
           or not _location_ok(row.get("location", ""))]
    emit_list("key 缺失行均含 key+语种+可解析位置", not bad, bad)
    first_key = sorted(sources["zh"]["texts"])[0]
    subset = G._audit_coverage(sources=sources, keys=[first_key])
    check("请求 key 子集不会虚报未知 key", subset["unknown_keys"] == [],
          subset["unknown_keys"])


def _check_placeholders(report, sources):
    """检查数不超过基准 key 数；不一致条目必须有差异与两侧位置。"""
    placeholders = report["placeholders"]
    check("占位符检查数不超过基准 key 数",
          0 < placeholders["checked"] <= report["coverage"]["baseline_keys"],
          placeholders["checked"])
    bad = [row for row in placeholders["mismatched"]
           if not row.get("languages") or not row.get("diff")
           or not _location_ok(row.get("locations", {}).get("zh", ""))]
    emit_list("占位符不一致条目均含差异与位置", not bad, bad)
    keys = sorted(sources["zh"]["texts"])[:3]
    subset = G._audit_placeholders(sources=sources, keys=keys)
    check("按 key 子集检查时分母同步收敛",
          subset["checked"] == len(keys), subset["checked"])


def _check_glossary(report):
    """术语命中必须是「首选与变体并存」或「两个变体并存」。"""
    data = report["glossary"]
    known = set(G._GLOSSARY)
    check("术语扫描有分母（语种×概念）",
          data["checked"] == len(G.LANGS) * len(known), data["checked"])
    bad = []
    for row in data["mixed"]:
        if row["concept"] not in known or row["language"] not in G.LANGS:
            bad.append(row)
            continue
        if not row["preferred"] or not row["variants"]:
            bad.append(row)
            continue
        samples = [sample for item in row["preferred"] + row["variants"]
                   for sample in item["samples"]]
        if any(not _location_ok(sample.get("location", ""))
               for sample in samples):
            bad.append(row)
    check("术语混用条目结构自洽（命中 %d 条，畸形 %d 条）"
          % (len(data["mixed"]), len(bad)), not bad, bad)
    bad_variant = [row for row in data["variant_only"]
                   if not row["variants"] or row["preferred"]]
    check("仅变体条目确实没有首选写法（命中 %d 条，畸形 %d 条）"
          % (len(data["variant_only"]), len(bad_variant)), not bad_variant,
          bad_variant)


def _check_render(report):
    """文本报告必须带汇总与结论，且重复运行计数稳定。"""
    text = "\n".join(G._render(report))
    check("文本报告含违规合计与结论",
          "违规合计" in text and "结论：" in text)
    again = G._audit(sources=G._load_sources())
    check("重复运行计数稳定", again["summary"] == report["summary"],
          report["summary"])


def main():
    stamp = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    print("i18n 术语治理常驻测试  仓库根：%s" % ROOT)
    print("开始时刻：%s" % stamp)
    try:
        _check_synthetic()
        sources = G._load_sources()
        report = G._audit(sources=sources)
        _check_sources(report, sources)
        _check_coverage(report, sources)
        _check_placeholders(report, sources)
        _check_glossary(report)
        _check_signature()
        _check_render(report)
        summary = report["summary"]
        print("实测：语种缺失 %d / key 缺失 %d / 未知 key %d / 占位符 %d / "
              "术语混用 %d；仅变体提示 %d"
              % (summary["missing_languages"], summary["missing_keys"],
                 summary["unknown_keys"], summary["placeholder_mismatch"],
                 summary["glossary_mixed"], summary["glossary_variant_only"]))
    finally:
        shutil.rmtree(_TMP, ignore_errors=True)
    end = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    print("检查 %d 条，失败 %d 条；结束时刻：%s"
          % (CHECKED[0], len(FAILS), end))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
