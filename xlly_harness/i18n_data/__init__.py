# -*- coding: utf-8 -*-
"""多语种数据包（R136.66，2026-11-09）。

每个文件导出 `TEXTS: dict[str, str]`，由 `xlly_harness.i18n._ensure_lang()`
在**首次用到该语种**时懒加载并就地合并进 `_MESSAGES`。

纪律
----
- 键集合必须与 `xlly_harness.i18n._MESSAGES` 完全一致；缺一个都会被
  `missing_keys()` / `tests/server_i18n_guard_test.py` 抓到。
- 一条 key 一行，放在与 `i18n.py` 相同的分区注释下，**不许展开成多行块**
  （否则 1200 行单文件预算立刻被吃掉）。
- 占位符（`{name}` / `{n:,}` / `{secs:g}` 等）必须与 zh/en 原文逐一对应。
"""
