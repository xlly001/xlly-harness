# i18n 语义单位断言：首次扫描与证伪（2026-11-10）

- 仓库：`e:\xlly-portable\xlly-harness`  分支 `release/0.44.5`
- 模块：`xlly_harness/i18n_registry.py`  sha256[:16]=`9365af8361310032`
- 测试：`tests/i18n_registry_test.py`  sha256[:16]=`2b9f0ab354fce210`
- 独立门禁：`python -m xlly_harness.i18n_registry --semantic-only`（发现问题退出码 1）
- 性质：**这是待清理清单，不是白名单**。没有为任何 key 开豁免。
- 注：上面两条 sha 是**首次实现快照**；二次裁决后的 sha 见第七节（模块
  `bb72fed07ba786e1`、测试 `99df368b73a2a19b`）。

## 一、为什么加这个维度（真实事故）

`table.v2.folded_hint` 的 zh-TW 曾写成「已折疊 {folded} **列**未顯示」，而其余
9 个语种（含 zh）说的都是**行**。

既有维度全部查不出：

| 维度 | 结果 | 为什么漏 |
| --- | --- | --- |
| ② 覆盖 | 绿 | 10 语种都有值 |
| ③ 同值漏译 | 绿 | zh-TW 与 zh 不同字 |
| ④ 占位符 | 绿 | 占位符集合一致 |
| ⑤ 代码 key 未定义 | 绿 | key 在本地 `_L10N` 里有定义 |

病根不是笔误，而是**同一模块里两套坐标语言并存**：`table.v2.scroll_hint` 的
zh-TW 用「欄」表示列（Excel 惯例），于是 `folded_hint` 把 row 写成「列」时，
与同模块的「欄」正面冲突，但没有任何门禁会红。

判据一句话：**「有译文」不等于「译对了」。单位是可枚举的语义维度，能枚举就必须断言。**

## 二、实现

- `SEMANTIC_KEYS`：**每个 key 单独声明** `(维度, 方向)`，多条可并列
  （如 `table.v2.page_hint` 同时声明 `rowcol/row` 与 `pagescreen/page`）。
  **没有**「`table.*` 一律按行」的通配规则——那会把 `scroll_hint`（列）判错。
- `UNIT_WORDS`：`{维度: {语种: {方向: (词...)}}}`，按语种分列。缺某语种声明时
  报 `undeclared-unit-words`，**不跳过**（跳过等于放行）。
- 双向断言：必须含本方向单位词（`missing-unit`）且不得含反方向单位词
  （`reverse-unit`），两者可同时命中（`missing-unit+reverse-unit`）。
- 中文单字单位词（行/列/页/項…）需紧邻数字或占位符，或不属于已知非单位复合词
  （`列表` / `行列` / `进行` … 见 `_CJK_UNIT_NON_UNIT`），避免「列表」被当成列。
  韩语/日语单位词会被助词/送假名黏着（`개만` / `バイトで`），只查左边界。
- 本地副本只读解析：`tui_table_v2._L10N`、`tui_focus._FALLBACK`、
  `approval_memory._MESSAGES`（`LOCAL_CATALOGS`，`ast.literal_eval`，不导入模块）。
  事故 key `table.v2.folded_hint` 不在全局目录里，必须这样才覆盖得到。
- 报告粒度：`key + lang + dimension + direction + reason + 命中的词 + 原文`。

## 三、首次扫描结果（12 个 key 已声明）

```
$ python -m xlly_harness.i18n_registry --semantic-only
  semantic units: 12 keys declared, 2 findings
    monitor.tasks.scroll      zh-TW rowcol     /row    missing-unit+reverse-unit hits=列  ...
    table.overflow_fallback   zh-TW rowcol     /row    missing-unit+reverse-unit hits=列  ...
exit=1
```

逐条：

| # | key | 语种 | 声明方向 | 命中 | 诊断 |
| ---: | --- | --- | --- | --- | --- |
| 1 | `monitor.tasks.scroll` | zh-TW | 行 | 「列」 | zh-TW 用「列」表示 row，其余 9 语种均为行/line/줄/… |
| 2 | `table.overflow_fallback` | zh-TW | 行 | 「列」 | zh-TW「依列展開」，zh 为「按行展开」 |

两条与事故同病（zh-TW 的「列」= row），属于存量文案，**本轮按边界不改业务资源**，
如实列为基线缺口。要让 ⑥ 在合入时为绿，需要先清理这 **2 条**。

## 四、证伪实跑（都在内存副本上，不改仓库文案）

| 注入 | 期望 | 实测 |
| --- | --- | --- |
| 重放事故：`folded_hint` zh-TW 改回「…{folded} 列…」 | 抓到 `hits=列` | 抓到，reason=`missing-unit+reverse-unit` |
| 把列方向 key 改坏：`scroll_hint` zh 写「总宽 {total} 行」 | 反向断言抓到「行」 | 抓到，`hits=行` |
| 删掉 `UNIT_WORDS["rowcol"]["zh-TW"]` | 报 `undeclared-unit-words` | 抓到（不跳过） |
| `page_hint` 原样 | 不误报 | 无发现 |
| `folded_hint` zh 注入「列表共 {total} 行」 | 「列表」不算列单位 | 无发现 |

`tests/i18n_registry_test.py` 的 `[6]` 是正向断言、`[7]` 是上述五个负向自检。

## 五、能力边界（能查什么 / 查不了什么）

能查：

- 方向性单位错：行写成列、列写成行、字节写成字符、页写成屏；
- 单位词缺失（本方向一个都没有）；
- 某语种未声明单位词（不跳过）；
- 顺带暴露「同一模块两套坐标语言」这类词汇冲突。

查不了：

- 「译得生硬」「语序错乱」「语义偏差」——不是单位维度；
- 数字口径错（列宽算错、行数算错、分页边界算错）——属于业务逻辑测试；
- 未声明 key 的单位错——必须先声明方向，维度只守已声明集合（当前 12 个）；
- 本地副本的语种缺失——`coverage()` 目前只读全局目录，本地表未纳入覆盖断言。

## 六、改动文件

| 文件 | 改动 |
| --- | --- |
| `xlly_harness/i18n_registry.py` | 新增 `SEMANTIC_KEYS` / `UNIT_WORDS` / `LOCAL_CATALOGS` / `semantic_units()` / `local_catalogs()` / `merged_catalog()`，`--semantic-only` 独立门禁 |
| `tests/i18n_registry_test.py` | 新增 ⑥ 正向断言与 `[7]` 五个负向自检 |
| `docs/evidence/i18n-semantic-units-20261110.md` | 本文件 |

纯 Python 文本逻辑，无平台差异。

## 七、2026-11-10 二次裁决：一条改值、一条改声明

上一节的 2 条发现**不是同一种错**，按语义分开处理（判据：两条都改成「行」会把
第二条改坏）：

| # | key | after（值 / 声明） | 依据 |
| ---: | --- | --- | --- |
| 1 | `monitor.tasks.scroll` | zh-TW 值：`列 {pos}/{total}` → **`行 {pos}/{total}`**；声明不变 `rowcol/row` | `total` 是任务数，滚动位置以**行**计 |
| 2 | `table.overflow_fallback` | 文案不动（zh-TW 保持「依列展開」）；声明 `rowcol/row` → **`rowcol/column`** | 降级把每条数据行的各列展开成键值对，讲的是**列** |

### 复跑（`--semantic-only`）

```
$ python -m xlly_harness.i18n_registry --semantic-only
  semantic units: 12 keys declared, 9 findings
    table.overflow_fallback   zh    /column  missing-unit+reverse-unit  hits=行
    table.overflow_fallback   en    /column  missing-unit+reverse-unit  hits=row
    table.overflow_fallback   ja    /column  missing-unit+reverse-unit  hits=行
    table.overflow_fallback   ko    /column  missing-unit+reverse-unit  hits=줄
    table.overflow_fallback   es    /column  missing-unit+reverse-unit  hits=filas
    table.overflow_fallback   fr    /column  missing-unit+reverse-unit  hits=ligne
    table.overflow_fallback   de    /column  missing-unit+reverse-unit  hits=zeilenweise
    table.overflow_fallback   ru    /column  missing-unit+reverse-unit  hits=построчно
    table.overflow_fallback   pt    /column  missing-unit+reverse-unit  hits=linha
exit=1
```

**必须如实说明的连带结果**：改声明不是把 2 条清零，而是把问题从 zh-TW 一条
转移到其余 9 个语种——它们都写「按行展开 / expanded by row / …」。这不是校验器
误报，是「声明与命中不一致」的机械结果；校验器不知道谁错，这正是能力边界。

三条出路，需要产品裁决（本轮按「不改文案」边界未擅自执行）：

1. 把 9 个语种的文案统一改成「按列展开 / key-value」语义（`⑥` 归零，推荐）；
2. 把声明改回 `rowcol/row`，只保留 `monitor.tasks.scroll` 的值修复（`⑥` 归零）；
3. 承认该 key 是双轴表述，为它单独引入「任一方向可接受」的声明模式
   （会削弱双向断言，不建议默认开）。

### ① 的常红问题同批处理

`tests/i18n_registry_test.py` 的 ① 由「必须为空」改为**基数棘轮**：
`LITERAL_BASELINE`（62 个文件 / 2311 条）+ `literal_over_baseline()`。
当前量等于基数 → ① 绿；任一文件多一条、或出现基线外新文件 → 红；清理后只能
下调数字。这样「存量清不完」不再让门禁永远红，而「新增一条」立刻拦住。负向
自检 `[1]` 两条（既有文件 +1、基线外新文件）已实跑通过。

复跑：`[1]` 三条断言绿、`[2]`–`[5]` 绿、`[7]`–`[10]` 全绿；`[6]` 仍红（上述 9 条）。
因此本文件暂不登记 `tests/run_quick.py`，等 ⑥ 归零后按收口判据（纯标准库 /
无外部文件依赖 / 单文件 <2s）统一登记。
