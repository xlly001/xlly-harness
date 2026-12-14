#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tests/i18n_zh_simplified_test.py — 「简体环境不得出现繁体串」回归（2026-11-10）。

现象：TUI 同一屏里**有的**文案是繁体、有的简体。
根因（2026-11-10 定位）**不是**区域判定错，也**不是** `zh` 缺键回落到 `zh-TW`：
  · `current()` 不读系统区域，`normalize()` 只做大小写归一；
  · `t()` 的兜底是 `DEFAULT_LANG`（`zh`），全库 `get("zh-TW")` 零匹配；
  · 真因是运行期 `data/config.toml` 的 `[ui].language` 被持久化成 `zh-TW`（只能由
    显式 `/language` 写入）——中央 562 键命中 zh-TW 分片，而 52 张本地表 668 键与
    大量硬编码中文不参与语种切换，仍走 zh，于是同屏简繁混排。

本用例把「用户要求的四条硬口径」落成断言，而不是只断言某个 key 存在：
  1. `zh` 位必须是全简体：中央 `_MESSAGES` + 仓库内所有 `"zh"` 字面量分支
     （key-first / lang-first 两种形状）逐个扫繁体专用字；
  2. 简体环境（无 `XLLY_LANG`、config 为 `zh`）下 `t()` **渲染结果**不含繁体专用字；
  3. 任何自动判定（环境变量变体、config 默认值）都不得产出 `zh-TW`，
     `zh-TW` 只允许显式指定；
  4. `zh` 缺键时返回 key 本身，**不许**回落到 `zh-TW` 的繁体文本。

离线、不写配置（唯一的语言操作都是 `persist=False`）。
tuple2 形状（`core/path_sandbox.py::_FALLBACK` 的 `(zh, en)`）单独按名称校验。
"""
import ast
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT, emit_list, tmpdir  # noqa: E402

from xlly_harness import config, i18n as I  # noqa: E402

#: 繁体专用字（每个字的简体写法都不同；**不含**「繁/案/面/言/置」等简繁同形字）。
#: 「案」曾被误收：`档案` / `檔案` 里两边都是「案」，会误伤三条正常简体文案。
TRAD_ONLY = set(
    "續檔顯誤檢訊網頁確認儲載匯轉換臺灣灣們這為說時會對開關後裡實錯證據風險審態資"
    "體與將從還個來沒麼樣進過發現問題點擊選擇語種數據網絡線連啟動閉應執輸讓給讀寫"
    "補歷鈕設"
)

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def _bad_chars(text):
    return "".join(sorted(set(str(text or "")) & TRAD_ONLY))


def _scan_files(paths):
    """扫给定文件里的 `"zh": <文案>` 字面量（key-first 与 lang-first 两种形状）。

    只认「键是字符串常量 `zh`」的分支：
      · key-first `{key: {"zh": "文案", ...}}`  → 值直接是字符串常量；
      · lang-first `{"zh": {MSG_X: "文案"}}`    → 值是一层 dict，取其字符串常量值。
    繁体译文（`i18n_data/zh_tw.py`）是扁平的 `key -> 繁体串`，没有 `zh` 键，不会被误扫。
    """
    hits = []
    for path in paths:
        try:
            with open(path, "r", encoding="utf-8") as f:
                tree = ast.parse(f.read(), filename=path)
        except (OSError, SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Dict):
                continue
            for k, v in zip(node.keys, node.values):
                if not (isinstance(k, ast.Constant) and k.value == "zh"):
                    continue
                vals = []
                if isinstance(v, ast.Constant) and isinstance(v.value, str):
                    vals.append(v.value)
                elif isinstance(v, ast.Dict):
                    vals.extend(x.value for x in v.values
                                if isinstance(x, ast.Constant)
                                and isinstance(x.value, str))
                for text in vals:
                    bad = _bad_chars(text)
                    if bad:
                        hits.append((os.path.relpath(path, ROOT), bad, text))
    return hits


def _scan_zh_literals():
    """扫 `xlly_harness/` 下全部 .py（不存在 `docs/` 子包时自然不会扫到）。"""
    paths = []
    for dirpath, dirnames, filenames in os.walk(os.path.join(ROOT, "xlly_harness")):
        dirnames[:] = [d for d in dirnames if d != "__pycache__"]
        paths.extend(os.path.join(dirpath, fn) for fn in filenames
                     if fn.endswith(".py"))
    return _scan_files(paths)


print("[*] 简体环境不得出现繁体串")

# ── 1. zh 位必须是全简体 ────────────────────────────────────────
I.load_all_languages()
_central = [(k, _bad_chars(v.get("zh")), v.get("zh"))
            for k, v in I._MESSAGES.items() if _bad_chars(v.get("zh"))]
emit_list("中央 zh 位无繁体专用字（共 %d 键）" % len(I._MESSAGES),
          not _central, _central,
          fmt=lambda r: "%s  [%s]  %s" % (r[0], r[1], r[2]))

_literals = _scan_zh_literals()
emit_list("本地表 \"zh\" 字面量无繁体专用字",
          not _literals, _literals,
          fmt=lambda r: "%s  [%s]  %s" % (r[0], r[1], r[2][:60]))

# 负向对照：把一条繁体 zh 文案塞进临时表，扫描器必须当场判红。
# 没有这一步，「0 条命中」无法区分"真的干净"和"扫描器空转/正则写错"。
_probe = os.path.join(tmpdir("zh-scan"), "probe_zh_trad.py")
with open(_probe, "w", encoding="utf-8") as _f:
    _f.write('X = {"k": {"zh": "檔案資料", "en": "files"}}\n')
_probe_hits = _scan_files([_probe])
check("扫描器自检：繁体 zh 文案能被判出",
      len(_probe_hits) == 1 and _probe_hits[0][1] == "檔資", _probe_hits)
os.remove(_probe)

# tuple2 形状：(zh, en) 约定，首元素必须是简体
try:
    from xlly_harness.core import path_sandbox as _ps
    _t2 = [(k, _bad_chars(v[0]), v[0])
           for k, v in getattr(_ps, "_FALLBACK", {}).items()
           if isinstance(v, tuple) and len(v) == 2 and _bad_chars(v[0])]
except Exception as _e:                                   # noqa: BLE001
    _t2 = [("<import>", "?", str(_e))]
emit_list("path_sandbox tuple2 zh 位无繁体专用字", not _t2, _t2,
          fmt=lambda r: "%s  [%s]  %s" % (r[0], r[1], r[2]))

# ── 2. 简体环境渲染不出现繁体串 ────────────────────────────────
_old_cfg = getattr(config, "UI_LANGUAGE", "")
os.environ.pop("XLLY_LANG", None)
I.reset_override()
try:
    config.UI_LANGUAGE = "zh"
    check("简体环境 current() == zh", I.current() == "zh", I.current())

    _rendered = []
    for key in I._MESSAGES:
        bad = _bad_chars(I.t(key))
        if bad:
            _rendered.append((key, bad, I.t(key)))
    emit_list("简体环境渲染 %d 键无繁体串" % len(I._MESSAGES),
              not _rendered, _rendered,
              fmt=lambda r: "%s  [%s]  %s" % (r[0], r[1], r[2][:60]))

    _hint = I.t("home.hint_keys")
    check("home.hint_keys 为简体（補全/歷史/按鈕 不出现）",
          not _bad_chars(_hint), _hint)

    # ── 3. 自动判定不得产出 zh-TW ──────────────────────────────
    _variants = ("zh-Hant", "zh-HK", "zh_CN", "zh-Hans", "zh_TW", "ZH-hant")
    _leak = [v for v in _variants if I.normalize(v) == "zh-TW"]
    emit_list("区域变体不会被 normalize 成 zh-TW", not _leak, _leak)

    _auto = []
    for v in _variants:
        os.environ["XLLY_LANG"] = v
        I.reset_override()
        if I.current() == "zh-TW":
            _auto.append(v)
    os.environ.pop("XLLY_LANG", None)
    emit_list("环境变量区域变体不会被判定成 zh-TW", not _auto, _auto)

    I.reset_override()
    check("默认/配置 zh 时 current() 不落到 zh-TW", I.current() != "zh-TW",
          I.current())
    check("显式选择 zh-TW 仍可用（只在显式时）",
          I.set_language("zh-TW", persist=False)[0] and I.current() == "zh-TW",
          I.current())

    # ── 4. zh 缺键不许回落 zh-TW ───────────────────────────────
    I.set_language("zh", persist=False)
    I._MESSAGES["_selfcheck.tw_only"] = {"zh-TW": "繁體專用字測試"}
    I._MESSAGES["_selfcheck.tw_en"] = {"zh-TW": "繁體專用字測試", "en": "trad test"}
    try:
        check("zh 缺键（仅 zh-TW 有文案）返回 key 本身",
              I.t("_selfcheck.tw_only") == "_selfcheck.tw_only",
              I.t("_selfcheck.tw_only"))
        check("zh 缺键（zh-TW/en 有文案）仍返回 key，不取繁体",
              I.t("_selfcheck.tw_en") == "_selfcheck.tw_en",
              I.t("_selfcheck.tw_en"))
    finally:
        I._MESSAGES.pop("_selfcheck.tw_only", None)
        I._MESSAGES.pop("_selfcheck.tw_en", None)
finally:
    os.environ.pop("XLLY_LANG", None)
    I.reset_override()
    config.UI_LANGUAGE = _old_cfg

print("-" * 46)
if FAILS:
    print("[!!] 失败 %d 项：%s" % (len(FAILS), " / ".join(FAILS)))
    sys.exit(1)
print("简体环境繁体串回归测试全部通过")
