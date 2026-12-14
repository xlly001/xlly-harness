# 0.45.1 发布证据（2026-11-08）

> 判定对象：**提交树**（非工作区副本）。版本单一源：`pyproject.toml` = 0.45.1。
> 本目录在 0.45.1 打包完成后补入产物校验读数；未跑到的项如实标注，不写"通过"。

## §1 版本位同步

- 版本位共 6 处：4 处字面量（`pyproject.toml` / `__init__.py` / `tools/files.py::_BAK_TAG` /
  `tools/manifest.json`）+ 2 处派生（`cli/tui_app.py::VERSION`、`cli/tui_state.py::VERSION`）。
- `cli/tui_native2.py` 的 banner 亦为派生，由校验器反硬编码探针兜底。
- 双校验器：`tests/version_consistency_test.py` 与 `scripts/check_version.py`（harness）
  均要求 RC=0；根仓 `scripts/check_version.py` 另校验根层文档版本戳。

## §2 三笔修复（来源提交）

| 修复 | 提交 | 落点 |
|---|---|---|
| 测试临时根泄漏（mkdtemp 落进仓库根） | `d16f554` | 测试侧绝对临时根 + 逐套件快速失败 |
| `git pull` 假成功（文本前缀吞错） | `9f6d4e6` | `tools/self_upgrade.py` |
| goal 自续免审批（自续≠免审批） | `696cb78` | `safety/permission.py` |

## §3 两个 120s 超时定性

单跑实测（绝对临时根，跑前跑后仓库根目录数各记一次）：

| 套件 | RC | 耗时 | 根目录数 | 判定 |
|---|---|---|---|---|
| `llm_retry_test.py` | 0 | 78.3s | 214 → 214 | 阈值太紧/天然慢 |
| `arch_cli_test.py` | 0 | 101.4s | 214 → 214 | 阈值太紧/天然慢 |

`llm_retry` 慢在首次 `get_tools()` 建平台归属索引（非真实退避，`t8` 的 30s×2 已被
mock）；`arch_cli` 含 9 次 `WinError 10060` 真实拨号失败、退避合计 21s。
faulthandler 栈与逐条读数见 [`docs/evidence/0.45.0/README.md`](../0.45.0/README.md) §2.4.3。

## §4 打包产物（2026-11-08，Windows 本机实产）

- [x] `dist/releases-0.45.1/` zip 产物：
      `xlly-0.45.1-win64.zip`（**5872 个文件**，85.5 MiB）；
      SHA256 `734ab226ccd62b1e931700410fe299011fc6dd7969d04973b1617e98e28b71f7`
- [x] `setup` 安装包：`xlly-0.45.1-win64-setup.cmd`（117.1 MiB，载荷 85.5 MiB）；
      SHA256 `c26e70d564f610265c545cc307999763d325cf6ffbd833dbeb9d08f0b31a23ad`
- [x] 源码包：`dist/xlly-src-0.45.1-2026-11-08.tar.gz`（20.6 MB，**1447 个文件**）；
      干净环境冒烟：`import xlly_harness` → **0.45.1**；`permission_gate_test` **76/76**
- [x] `SHA256SUMS` 反算校验：`dist/releases-0.45.1/SHA256SUMS`（2 条）与
      `dist/SHA256SUMS.txt`（5 条）逐条重算，**全部一致**
- [x] 内容 = HEAD 校验（判据是内容而非二进制哈希相同）：
      - zip：**1673 = HEAD** / **5 仅 CRLF**（`xlly.md` 与 4 个 launchers，按 LF 归一后一致）/
        **4194 非 git**（`runtime/`、`data/` 模板等随包运行态）/ **0 不一致**
      - 源码包：**1423 = 内层 HEAD** / **24 构建附属**（不在索引内）/ **0 不一致**
- [x] 对账单：两包内 `docs/evidence` 条目数 = **0**（zip 与源码包各自实测）
- [x] `_prune_old(keep_previous=1)`：保留 `xlly-src-0.45.0-2026-11-08.tar.gz` 与
      `dist/releases-0.45.0/`；更早的 `xlly-src-0.44.7-2026-11-03.tar.gz`
      按该策略清理（可由发布提交 `5a261ba` 等价重建）
- **Linux / macOS / Termux 本轮未构建**：本机仅 Windows，不产出未验证的假产物；
  复现命令 `cd xlly-harness && python scripts/build_releases.py --skip-win`。

## §5 已知偏差

- 0.45.0 的 zip 与仓库代码同号不同内容（缺 `safety/permission.py`、
  `tools/self_upgrade.py`）；0.45.1 起消歧义，0.45.0 产物按策略保留、不改不删。
- `T345`（`ERR_PREFIXES` 靠自由文本反推成败）仍为登记未排期。
