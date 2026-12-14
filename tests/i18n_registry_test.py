#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""i18n 键注册中心校验（2026-11-10 新增）。

为什么单独一个测试文件
----------------------
项目规则要求「不得将文字直接写死在页面代码内，全部归类至多语言配置项」「完整
补充所有预设语种翻译」。本测试把那些话变成六条可证伪的断言：

  ① 未注册中文硬编码**不超过基数**（棘轮：新增即红，见 `LITERAL_BASELINE`）；
  ② 每个 key 在全部预设语种都有值；
  ③ 跨语种逐字相同要报「疑似漏译」（已知不译词表除外）；
  ④ 附加：占位符跨语种一致（切语种不炸键）；
  ⑤ 代码里 `t("...")` / `_t("...")` 的字面量 key 必须都已注册
    （补的是「目录里查代码没有」的反方向：`lease.*`、`widget.dialog.*`
     这类「代码用了、目录没有」的破窗口子，本断言会红）；
  ⑥ `semantic_units()` 语义单位方向正确（补的是「有译文≠译对了」：
     `table.v2.folded_hint` 的 zh-TW 曾把「行」写成「列」，②③④⑤ 全部查不出）。

当前状态
--------
① 是**基数棘轮**，不是白名单：存量 2311 条 / 62 文件登记在
`LITERAL_BASELINE`，当前量等于基数 → 绿；任一文件多一条、或出现基线外的新
文件 → 红。清理后只允许把对应数字下调，不允许为了变绿上调。
⑥ [2026-11-10 已收口] 12 条声明、0 findings：`table.overflow_fallback` 的
实现是**按行**展开（`cli/render/tables.py::_kv_table` 外层遍历数据行、内层遍历列），
故声明由 `column` 改为 `row`，zh-TW 文案同步改为「依行展開」；其余 9 语种原本
就写「按行展开」，与声明一致。语言学注记：台湾 Excel UI 用「列=row、欄=column」，
本项目按通用 CS 口径取「行=row」，是有意取舍、不是译错，勿再反向修改。
本文件在 2026-11-10 的批量收编里仍暂缓登记 —— 当时 ① 基数棘轮被跨线未提交改动
顶红；回绿后再移出 `run_quick.UNREGISTERED_EXPECTED` 并登记。
②③④⑤ 在现有资源上应为绿；负向自检证明注入后会红。

独立门禁
--------
    python -m xlly_harness.i18n_registry --keys-only      # 只跑⑤维度
    python -m xlly_harness.i18n_registry --semantic-only  # 只跑⑥维度
两者发现问题均返回非零退出码；`--json` 输出机器可读清单。

用法
----
    python tests/i18n_registry_test.py            # 正常校验
    python tests/i18n_registry_test.py --verbose  # 额外打印每文件缺口计数

退出码：0 = 全部通过；1 = 至少一条断言失败。
"""
import copy
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness import i18n_registry as R  # noqa: E402

FAILS = []
VERBOSE = "--verbose" in sys.argv[1:]


def check(name, cond, detail=""):
    if cond:
        print("[ok] %s" % name)
    else:
        FAILS.append(name)
        print("[!!] %s  %s" % (name, detail))


def _group(hits):
    out = {}
    for hit in hits:
        out[hit["path"]] = out.get(hit["path"], 0) + 1
    return out


def test_unregistered_literals():
    """① 未注册中文硬编码不超过基数（棘轮：新增即红）。"""
    hits = R.unregistered_literals()
    rep = R.literal_over_baseline(hits)
    groups = _group(hits)
    print("\n[1] 未注册中文硬编码：%d 条 / %d 个文件（基数 %d 条 / %d 文件）"
          % (rep["total"], rep["files"], rep["baseline_total"],
             len(R.LITERAL_BASELINE)))
    for path, count in sorted(groups.items(), key=lambda kv: (-kv[1], kv[0]))[:15]:
        print("    %5d  %s" % (count, path))
    for item in rep["over"]:
        print("    OVER  %-52s %d > %d"
              % (item["path"], item["count"], item["baseline"]))
    if VERBOSE:
        for item in rep["shrinkable"]:
            print("    can lower  %-44s %d < %d"
                  % (item["path"], item["count"], item["baseline"]))
        for hit in hits:
            print("    %s:%s  %s"
                  % (hit["path"], hit["line"], hit["text"][:100]))
    check("① 未注册中文硬编码不超过基数（新增即红）", not rep["over"],
          "超基线 %d 个文件：%s" % (len(rep["over"]), rep["over"][:6]))
    key = "xlly_harness/cli/tui_settings.py"
    plus_one = [{"path": key, "line": 1, "text": "x"}
                for _ in range(R.LITERAL_BASELINE[key] + 1)]
    check("负向：既有文件多一条即超基线",
          bool(R.literal_over_baseline(plus_one)["over"]), key)
    check("负向：基线外新文件出现即超基线",
          bool(R.literal_over_baseline(
              [{"path": "xlly_harness/cli/brand_new.py", "line": 1,
                "text": "x"}])["over"]))


def test_coverage():
    """② 每个 key 在所有预设语种都有值。"""
    cov = R.coverage()
    gaps = {lang: keys for lang, keys in cov.items() if keys}
    print("\n[2] 覆盖：%d 个语种，%d 个语种有缺口" % (len(cov), len(gaps)))
    for lang, keys in sorted(gaps.items()):
        print("    %-6s 缺 %d：%s" % (lang, len(keys), ", ".join(keys[:6])))
    check("② 每个 key 在所有预设语种都有值", not gaps, str(gaps)[:300])


def test_suspected_untranslated():
    """③ 跨语种逐字相同 = 疑似漏译（已知不译词表除外）。"""
    sus = R.suspected_untranslated()
    print("\n[3] 疑似漏译：%d 条" % len(sus))
    for item in sus:
        print("    %-28s [%s] %s"
              % (item["key"], item["reason"], item["sample"][:60]))
    check("③ 无跨语种逐字相同的疑似漏译", not sus, str(sus)[:300])


def test_placeholders():
    """④ 同一 key 各语种占位符必须一致。"""
    bad = R.placeholder_mismatches()
    print("\n[4] 占位符不一致：%d 条 %s" % (len(bad), bad[:8]))
    check("④ 各语种占位符一致", not bad, str(bad)[:300])


def test_undefined_key_references():
    """⑤ 代码里用的字面量 key 必须都在注册表里（反方向缺口）。"""
    und = R.undefined_keys()
    print("\n[5] 代码字面量 key：%d 处引用，未定义 %d（无兜底 %d），盲区 %d"
          % (und["literal_refs"], len(und["undefined"]),
             len(und["without_default"]), len(und["blind_spots"])))
    for item in und["undefined"]:
        locs = ", ".join("%s:%s" % (r["path"], r["line"])
                         for r in item["refs"][:4])
        print("    %-42s %-10s %s"
              % (item["key"],
                 "NO-DEFAULT" if not item["has_default"] else "fallback",
                 locs))
    if VERBOSE:
        for spot in und["blind_spots"]:
            print("    blind %s:%s  %s"
                  % (spot["path"], spot["line"], spot["expr"]))
    check("⑤ 代码字面量 key 全部已注册", not und["undefined"],
          str(und["undefined"])[:300])


def test_semantic_units():
    """⑥ 语义单位：每个 key 必须有本方向词、不得有反方向词。"""
    sem = R.semantic_units()
    print("\n[6] 语义单位：%d 个 key 声明，%d 条发现"
          % (sem["checked_keys"], len(sem["findings"])))
    for f in sem["findings"]:
        print("    %-38s %-5s %-10s/%-6s %-24s hits=%s  %s"
              % (f["key"], f["lang"], f["dimension"], f["direction"],
                 f["reason"], ",".join(f["hits"]) or "-",
                 f["text"].replace("\n", "\\n")[:60]))
    check("⑥ 语义单位方向正确", not sem["findings"],
          "%d 条「声明与命中不一致」（详见上方清单）" % len(sem["findings"]))


def test_semantic_negative():
    """证伪：重放事故 / 反向改词 / 删语种单位词 → ⑥ 必须红。"""
    print("\n[7] 语义单位负向自检")
    base = R.merged_catalog()

    replay = copy.deepcopy(base)
    replay["table.v2.folded_hint"]["zh-TW"] = (
        "已折疊 {folded} 列未顯示（每頁最多 {limit} 列，全表 {total} 列）")
    found = [f for f in R.semantic_units(replay)["findings"]
             if f["key"] == "table.v2.folded_hint" and f["lang"] == "zh-TW"]
    check("负向：事故重放（行→列）被抓到",
          bool(found) and "列" in found[0]["hits"], str(found))

    flipped = copy.deepcopy(base)
    flipped["table.v2.scroll_hint"]["zh"] = (
        "横向可滚动：总宽 {total} 行 / 可视 {visible} 行")
    found2 = [f for f in R.semantic_units(flipped)["findings"]
              if f["key"] == "table.v2.scroll_hint" and f["lang"] == "zh"]
    check("负向：列方向 key 写成行被反向断言抓到",
          bool(found2) and "行" in found2[0]["hits"], str(found2))
    check("负向：发现项带具体语种 + key + 命中词",
          bool(found2) and found2[0]["key"] == "table.v2.scroll_hint"
          and found2[0]["lang"] == "zh", str(found2[:1]))

    units = copy.deepcopy(R.UNIT_WORDS)
    units["rowcol"].pop("zh-TW")
    found3 = [f for f in R.semantic_units(base, units)["findings"]
              if f["key"] == "table.v2.folded_hint" and f["lang"] == "zh-TW"
              and f["reason"] == "undeclared-unit-words"]
    check("负向：缺语种单位词声明被报出（不跳过）", bool(found3), str(found3[:2]))

    clean = [f for f in R.semantic_units(base)["findings"]
             if f["key"] == "table.v2.page_hint"]
    check("负向：page_hint 双向都干净（不误伤）", not clean, str(clean))

    guard = copy.deepcopy(base)
    guard["table.v2.folded_hint"]["zh"] = (
        "已折叠 {folded} 行未显示（列表共 {total} 行）")
    guard_bad = [f for f in R.semantic_units(guard)["findings"]
                 if f["key"] == "table.v2.folded_hint" and f["lang"] == "zh"]
    check("负向：『列表』里的「列」不算列单位（子串不误报）",
          not guard_bad, str(guard_bad))


def test_detector_negative():
    """证伪：合成页面文件，证明扫描器不是「永远返回空」的假绿。"""
    print("\n[8] 扫描器负向自检")
    with tempfile.TemporaryDirectory(prefix="xlly-i18n-reg-") as tmp:
        page = os.path.join(tmp, "tui_demo.py")

        def scan(body):
            with open(page, "w", encoding="utf-8") as fh:
                fh.write(body)
            return R.unregistered_literals([tmp])

        injected = scan("def render():\n    return '确定'\n")
        check("负向：硬编码中文被抓到", len(injected) == 1, str(injected))
        check("负向：docstring 不误报", not scan('"""仅为说明。"""\n\nx = 1\n'))
        check("负向：日志调用不误报",
              not scan("def run(logger):\n    logger.error('失败')\n"))
        check("负向：比较哨兵不误报",
              not scan("def run(state):\n    return state == '完成'\n"))
        check("负向：纯英文不误报", not scan("def run():\n    return 'ok'\n"))


def test_catalog_negative():
    """证伪：在内存副本上删 key / 复制中文，证明②③④会红。"""
    print("\n[9] 覆盖与漏译负向自检")
    cat = R.catalog()

    broken = copy.deepcopy(cat)
    key = sorted(k for k in broken if "ja" in broken[k])[0]
    broken[key].pop("ja")
    check("负向：删某语种一个 key 被②抓到",
          key in R.coverage(broken)["ja"], key)

    same = copy.deepcopy(cat)
    target = next(k for k in sorted(same)
                  if k not in R.NOT_TRANSLATED
                  and len(set(same[k].values())) > 1)
    zh = same[target]["zh"]
    for lang in same[target]:
        same[target][lang] = zh
    flag = [item["key"] for item in R.suspected_untranslated(same)]
    check("负向：所有语种复制成中文被③抓到", target in flag, target)

    ph = copy.deepcopy(cat)
    pkey = next(k for k in sorted(ph) if "{" in (ph[k].get("en") or ""))
    ph[pkey]["en"] = ph[pkey]["en"].replace("{", "{x_", 1)
    check("负向：占位符被改坏被④抓到",
          pkey in R.placeholder_mismatches(ph), pkey)


def test_keyref_negative():
    """证伪：注入不存在的 t("x.y") → ⑤ 必须抓到；f-string 进盲区不误报。"""
    print("\n[10] 未定义 key 负向自检")
    with tempfile.TemporaryDirectory(prefix="xlly-i18n-keyref-") as tmp:
        page = os.path.join(tmp, "demo_key_use.py")

        def scan(body):
            with open(page, "w", encoding="utf-8") as fh:
                fh.write(body)
            return R.undefined_keys([tmp])

        bad = scan("def render(t):\n    return t('no.such.key')\n")
        check("负向：不存在的 t(\"key\") 被抓到",
              any(d["key"] == "no.such.key" for d in bad["undefined"]),
              str(bad["undefined"]))
        check("负向：无兜底标为 NO-DEFAULT",
              any(d["key"] == "no.such.key" and not d["has_default"]
                  for d in bad["undefined"]))

        ok = scan("def render(t):\n    return t('home.tip')\n")
        check("负向：已注册 key 不误报", not ok["undefined"],
              str(ok["undefined"]))

        blind = scan("def render(t, k):\n    return t(f'x.{k}')\n")
        check("负向：f-string 进盲区而非误报",
              not blind["undefined"] and len(blind["blind_spots"]) == 1,
              str(blind))

        fb = scan("def _t(key, default, **kw):\n    return key\n\n"
                  "def render():\n    return _t('no.such.fb', '默认')\n")
        check("负向：带兜底降级为 fallback",
              any(d["key"] == "no.such.fb" and d["has_default"]
                  for d in fb["undefined"]),
              str(fb["undefined"]))


def main():
    print("i18n registry check @ %s" % ROOT)
    test_unregistered_literals()
    test_coverage()
    test_suspected_untranslated()
    test_placeholders()
    test_undefined_key_references()
    test_semantic_units()
    test_semantic_negative()
    test_detector_negative()
    test_catalog_negative()
    test_keyref_negative()
    print("\n结果：%d 条断言失败" % len(FAILS))
    for name in FAILS:
        print("  - %s" % name)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
