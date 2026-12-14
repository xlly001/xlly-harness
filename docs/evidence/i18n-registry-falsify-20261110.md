# i18n 注册中心三次证伪实跑（2026-11-10）

- 生成时间：2026-11-10 08:36:51  HEAD `32587ba`
- 解释器：`3.12.10`
- 所有注入都在内存副本 / 临时目录里做，未改动仓库任何现有文件。

## 实跑 A：正常校验（预期 ① 红，②③④ 绿）

- 命令：`python tests/i18n_registry_test.py`
- 退出码：`1`

```text
i18n registry check @ e:\xlly-portable\xlly-harness

[1] 未注册中文硬编码：2311 条 / 62 个文件
      374  xlly_harness/cli/tui_settings.py
      265  xlly_harness/cli/tui_setting_pages.py
      218  xlly_harness/cli/tui_panels.py
       99  xlly_harness/cli/tui_catalog.py
       83  xlly_harness/cli/ui_spec.py
       80  xlly_harness/cli/turn_render.py
       63  xlly_harness/cli/tui_session_ops.py
       54  xlly_harness/cli/tui_loop.py
       51  xlly_harness/cli/tui_files.py
       48  xlly_harness/cli/tui_goal.py
       47  xlly_harness/cli/tui_composer_view.py
       43  xlly_harness/cli/menu.py
       43  xlly_harness/cli/tui_mock.py
       43  xlly_harness/cli/tui_view.py
       42  xlly_harness/cli/tui_diff.py
[!!] ① 页面代码无未注册中文硬编码  存量 2311 条（首次基线缺口，需逐条迁到 i18n key）

[2] 覆盖：10 个语种，0 个语种有缺口
[ok] ② 每个 key 在所有预设语种都有值

[3] 疑似漏译：0 条
[ok] ③ 无跨语种逐字相同的疑似漏译

[4] 占位符不一致：0 条 []
[ok] ④ 各语种占位符一致

[5] 扫描器负向自检
[ok] 负向：硬编码中文被抓到
[ok] 负向：docstring 不误报
[ok] 负向：日志调用不误报
[ok] 负向：比较哨兵不误报
[ok] 负向：纯英文不误报

[6] 覆盖与漏译负向自检
[ok] 负向：删某语种一个 key 被②抓到
[ok] 负向：所有语种复制成中文被③抓到
[ok] 负向：占位符被改坏被④抓到

结果：1 条断言失败
  - ① 页面代码无未注册中文硬编码
```

## 实跑 B：删掉某语种一个 key → ② 红

- 操作：内存副本中删除 `admin.err.time_unrecognized` 的 `ja` 值
- `ja` 缺口数：0 → 1；命中 key：`admin.err.time_unrecognized`
- 结论：② 会红

## 实跑 C：把所有语种复制成中文 → ③ 红

- 操作：内存副本中把 `admin.err.time_unrecognized` 的 10 个语种值全部改成 zh
- `suspected_untranslated` 条数：0 → 1；命中：`admin.err.time_unrecognized`
- 结论：③ 会红

## 实跑 D：在真实页面文件副本里加一句硬编码中文 → ① 红

- 操作：复制 `xlly_harness/cli/banner.py` 到临时目录，追加一行 `INJECTED_PROBE = "这是一条证伪注入文案"`
- 扫描命中数：22 → 23（+1）
- 注入行定位：`[('<TEMP>/i18n-falsify-ejgq8cw1/banner.py', 431)]`（`<TEMP>` 为当时的系统临时目录）
- 结论：① 会红

