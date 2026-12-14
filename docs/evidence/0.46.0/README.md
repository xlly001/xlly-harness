# 0.46.0 开发中验证证据索引（非正式发布）

> 版本源：`pyproject.toml` = 0.46.0。
> 判定对象：**当前 Windows 工作树**，子仓 HEAD `455dd3a0` + 多条并行线未提交改动；
> 不是锁定提交树，也不是发布产物验收。
> 本目录仅满足版本门禁的证据索引要求；没有生成 0.46.0 安装包或 SHA256SUMS。

## 1. 本会话实测材料

| 主题 | 原始材料 | 结论边界 |
|---|---|---|
| R144–R146 工具 full 展开（TUI/Web） | [`../r144-full-expand-20261208/README.md`](../r144-full-expand-20261208/README.md) | 含 RED/GREEN、T53 翻车、QUICK 与 Web 构建；未做真实浏览器/pty |
| R145 后 QUICK | [`../r144-full-expand-20261208/r145-quick-realroot-2red.md`](../r144-full-expand-20261208/r145-quick-realroot-2red.md) | 575 套 / 573 过 / 2 红，历史读数 |
| R147 工作区对账与 provider 修复 | [`../r144-full-expand-20261208/r147-verification.md`](../r144-full-expand-20261208/r147-verification.md) | SaaS 13/13；provider 与 goal 全绿 |
| R147 后 QUICK 576 | [`../r144-full-expand-20261208/r147-quick576-2red.md`](../r144-full-expand-20261208/r147-quick576-2red.md) | 574 过 / 2 红；历史读数 |
| **R148 后 QUICK 576** | [`../r144-full-expand-20261208/r148-quick576-1red.md`](../r144-full-expand-20261208/r148-quick576-1red.md) | **575 过 / 1 红**；仅剩 `tool_scheduler` 旧事实断言冲突 |

## 2. R148 版本/启动器验证

- 根仓 `scripts/check_version.py`：输出“全部版本位一致”，EXIT=0。
- harness `scripts/check_version.py`：输出“全部版本位一致（4 字面量位 + 3 派生位
  + 发布说明 + 证据文档）”，EXIT=0。
- `tests/check_launchers_test.py`：**Ran 10 tests / OK / EXIT=0**。覆盖真实仓版本
  一致、版本/入口/第二版本源反例，以及 `if exist` 可选候选、普通 call、
  `if not exist` 包目录锚点。
- 真实仓 `check_launchers._analyze` 曾返回 `problems=[] / ok=True`；该结果证明
  静态启动器引用分析通过，不等于在所有 Windows 环境实际启动成功。

## 3. 明确未完成

- `tool_scheduler_test` 仍有 `append_file` 风险事实冲突：R143-L1 新表为 caution，
  旧断言仍要求未登记 critical；需 owner 裁决。
- 未在 R148 后重跑完整 QUICK；未在隔离提交树验证。
- 未创建正式 release notes 全量摘要、未重新评分 QUALITY 维度。
- 未重建 `gateway/public`，未生成 Windows/Linux/macOS/Termux 安装包，未做哈希、
  包内容比对、干净环境冒烟或三平台真机。
- 未执行 push/tag/历史改写/版本删除。

## 4. 发布验收时必须补充

锁定提交号、完整 QUICK/六门禁日志与退出码、发布 owner 对剩余红项的处置、
三平台产物路径/大小/条目数/SHA256、包内容与提交树比对、干净环境启动与关键
链路冒烟。缺任一项都不得把本索引解释为“0.46.0 已发布”。
