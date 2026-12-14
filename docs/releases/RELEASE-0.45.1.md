# RELEASE 0.45.1（2026-11-08）

> 版本单一源：`pyproject.toml`（0.45.1）。本版是 **0.45.0 之后的补丁版**：
> 三笔修复（测试临时根泄漏、`git pull` 假成功、goal 自续免审批）+ 版本位收口。
> 无新功能，按补丁位递增。

## 1. 三笔修复

- **测试临时根泄漏**（`d16f554`）：`tempfile._candidate_tempdir_list()` 候选链末位
  是 `os.curdir`，相对临时根会让 `mkdtemp` 落进工作目录。测试侧强制**绝对临时根**
  并逐套件快速失败，阻断落进仓库根。
- **`git pull` 假成功**（`9f6d4e6`，`tools/self_upgrade.py`）：失败结果原被文本前缀
  吞成成功；改由 `ToolResult` 显式声明成败，不再靠字符串猜。
- **goal 自续免审批**（`696cb78`，`safety/permission.py`）：goal 自续不再对所有工具
  无条件放行——**自续 ≠ 免审批**。

## 2. 版本位收口（本版新增）

- `tui_app.VERSION` 与 `tui_state.VERSION` 改为从包 `__version__` **派生**（不写字面量）；
  两套 `check_version.py` 与 `version_consistency_test` 均接受「字面量或真派生」，
  且对派生形态额外断言 `from .. import __version__`——只改名不导入的**假派生**判红。
- 真实版本源收敛为 **4 处字面量**：`pyproject.toml`（唯一事实源）、
  `__init__.py::__version__`、`tools/files.py::_BAK_TAG`、`tools/manifest.json`；
  其余（`tui_app` / `tui_state` / `tui_native2` banner）全部派生。
- `scripts/bump_version.py` 修复：补上此前遗漏的 `tui_state.py` 与 `manifest.json`，
  删除已失效的 `tui_native2.py` 字面量探针；新增「派生位形态自检 + 旧版本残留扫描
  （.py/.toml/.json）」与覆盖计数自检（6 处）。

## 3. 两个 120s 超时定性（登记，不改代码）

`llm_retry_test.py` 与 `arch_cli_test.py` 单跑均 **RC=0**（78.3s / 101.4s），
根目录数 214 → 214，属**阈值太紧 / 天然慢**，不是真卡住。慢点分别是首次
`get_tools()` 平台索引冷启动、以及 `arch_cli` 的真实拨号退避（`WinError 10060`）。
处置方向为改套件（离线 provider / 预热索引），抬阈值只作兜底。
完整栈与读数见 [`docs/evidence/0.45.0/README.md`](../evidence/0.45.0/README.md) §2.4.3。

## 4. 发布面

- 打包流程：zip → setup → 源码包 → 反算 `SHA256SUMS` → 内容=HEAD 校验。
- 判据、逐包条目数与对账单见 [`docs/evidence/0.45.1/README.md`](../evidence/0.45.1/README.md)。
- `docs/evidence` 仍在发行白名单外（两包证据条目数应为 0）。

## 5. 升级注意

- **0.45.0 的包与仓库代码不是同一份内容**：0.45.0 zip 里缺 `safety/permission.py`、
  `tools/self_upgrade.py`（上述第 1 节后两笔）。本版起以 0.45.1 为准，避免同号不同内容。
- 备份文件后缀 `_BAK_TAG` 随版本变为 `0.45.1`；旧备份（`*.bak-0.45.0-*`）不受影响，
  仍可回滚。
- 改版本号请直接跑 `python scripts/bump_version.py <X.Y.Z>`，它会自检覆盖 6 处版本位
  并扫描旧版本残留；不要按记忆中的「几处」手改。
