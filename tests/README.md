> 人工维护：2026-10-20（test-auditor）；自动骨架由 Lead 生成后人工校准。

# xlly-harness/tests —— 回归测试（418 个 .py；377 个登记；快组本机实测 ~15 分钟）

## 职责
本目录是 `xlly_harness` 的回归网：结构/导入、渲染、行为、权限、模式、架构层（12 种）、
目标模式、分布式 agent's lang、CLI/TUI 渲染、数据根/编码/资源泄漏守卫，全部离线假件为主。
入口是 `tests/run_quick.py`（单一清单），`run_tests.sh` / `run_tests.bat` 只是"建沙箱 + 转交它"。

## 关键文件 / 入口表
| 文件 | 作用 | 用法 |
|---|---|---|
| `run_quick.py` | 快组/全量唯一入口；QUICK 377 + FULL 5 | `python tests/run_quick.py --strict`（清单文件必须存在）/ `--list` / `--full`（真实模型，花钱）/ `--strict` |
| （仓库根）`run_tests.sh` | POSIX 入口：建沙箱数据根后 exec 上面入口 | `bash run_tests.sh [--full]` |
| （仓库根）`run_tests.bat` | Windows 入口（GBK 编码，含便携 python 探测） | 双击或 `run_tests.bat --strict` |
| `smoke_test.py` | 核心导入/工具注册/存储/渲染/提示词冒烟（17 项） | `python tests/smoke_test.py` |
| `eval_harness_test.py` | [2026-10-31 P0] 评估闭环：用例校验/判分/runner 桩件/报告 diff/CLI（离线零成本） | `python tests/eval_harness_test.py` |
| `context_importance_test.py` | [2026-10-31 P1] 折叠先保结论行：importance/折叠标记/大会话 ≥15%（离线纯规则） | `python tests/context_importance_test.py` |
| `context_budget_test.py` | [2026-10-31] 上下文预算按模型窗口推导：显式值优先/窗口缺失回退/41k 不再判满（离线纯规则） | `python tests/context_budget_test.py` |
| `memory_graph_test.py` | [2026-10-31 P2] 关系图：三轮对话后文件↔配置双向可查（离线） | `python tests/memory_graph_test.py` |
| `rerank_test.py` | [2026-10-31 P2] 检索重排：BM25+时间衰减+来源权重（离线纯函数） | `python tests/rerank_test.py` |
| `render_golden_test.py` | [2026-11-06 WP5] 渲染链 golden：499 组 x 彩色/无色两种模式逐字比对（重构/优化不得改输出字节） | `python tests/render_golden_test.py` |
| `eval/run_eval.py` | eval 静态层 11 项打分（默认不调模型） | `python tests/eval/run_eval.py [--live]` |
| `repo_hygiene_test.py` | 0.34 新增：harness 本仓索引无 data/runtime/bugscan/*.pyc；`.gitignore` 覆盖 | `python tests/repo_hygiene_test.py` |
| `_testpath.py` | 跨机器定位仓库根 + `tmpdir()`（写 `.selftest/`） | 供其他套件 import |
| `fixtures/tls/` | agent's lang TLS 测试用自签证书对 | `agents_lang_tls_test.py` 使用 |
| `live_progress_test.py` | 子 agent 运行态冒烟：**35 行、0 assert、0 exit**（不可失败） | 仍登记在 `run_quick.py:59` |

## 怎么跑（真实命令）
```powershell
# 官方方式（自动建沙箱数据根，绝不写真实 data/）：
cd C:\xlly\xlly-portable\xlly-harness
bash run_tests.sh            # POSIX / Termux
run_tests.bat                # Windows
# 直接跑入口（注意：run_quick.py 自身不建沙箱，会落到默认数据根）：
python tests/run_quick.py --strict
# 只跑一个套件（同样建议先设 XLLY_DATA 沙箱）：
$env:XLLY_DATA="$env:TEMP\xlly-eval-testroot"; python tests/health_cross_device_test.py
```

## 真实成本（2026-10-20 本机实测，bundled Python 3.12.8）
- 快组 `--strict`：**184 套件 / 183 过 / 1 红 / EXITCODE=1 / 721.4s（12 分 01 秒）**。
  `run_quick.py:23` 的 docstring 仍写"约 20 秒"，实测慢 36 倍；主因 `audit_cli_test.py`≈4.5 分钟
  （连跑 4-5 次 `/audit`）与 `arch_cli_test.py`≈2 分钟（见下）。
- 唯一红：`health_cross_device_test.py`，根因是 0.34 提交 `d6dd79529` 新增 `xlly-harness/AGENTS.md` 后，
  规则自动发现（`_rules_summary`）优先返回 `AGENTS.md(4429 字符)` 而非父目录 `xlly.md(8446)`，
  `T1b` 的"找到了规则"断言失败（`health_cross_device_test.py:65-88`；单独复跑 0.6s 同红）。
- 快组**没有逐套件 timeout**（`run_quick.py:463` 的 `subprocess.run` 无 `timeout=`），只有 CI job 级 30 分钟；
  父进程 stdout 块缓冲导致日志里 184 个套件头全部在结束时才落盘，无法按套件定位慢点。
- **2026-11-08 更正上面这条成本归因**：`audit_cli_test.py` 的 ≈4.5 分钟不是"审计本身贵"，
  而是**同一次全量扫描被跑了 4 遍**（T1/T2/T3/T5 各一次）。根因是 `/audit <名字>` 的
  筛选词从未传给 `audit_all.run(only=...)`，惰性扫描（0.41.0 声称已上）实际没生效：
  实测 `/audit` 60.8s、`/audit 工具 schema` 59.1s、`/audit 根本不存在` 59.6s —— 三者同价。
  修好后本套件 **239.6s（冷 pyc，干净检出）→ 56.5s**（`run_quick` 的超时通道内，RC=0）。
- 另两处冒烟：`run_eval` 10/11=90.9% 仍退出 0（Windows 无 `grep|wc` 使"工具注册数"恒红，被 90% 阈值吞掉）；
  `repo_hygiene_test` 9/9 通过但**只查 harness 本仓**，不查根仓/saas。
- **测试自跳过（exit 0 = 假绿）2 处**：`api_robustness_test.py:35-44`（后端 8765 不可达即退 0，CI 恒跳过）、
  `live_tty_test.py:10-15`（Windows 无 pty/termios）。`FULL` 里 `goal_real_e2e_test.py` 要 `XLLY_REAL_E2E=1` 才跑（合理）。

## 依赖与平台差异
- 零第三方依赖；Windows 下 `.bat` 负责 `chcp 65001`/PYTHONUTF8，直接 `python tests/...` 需自设 UTF-8。
- 快组含本机 HTTP 服务（agents_lang_*、server_concurrency）与真实 TTY 分支（live_tty 仅 POSIX）；
  CI 的 windows job 会跳过 live_tty，ubuntu job 会跑它。
- 沙箱播种（config/secrets/unlocked_tools/history/token_stats/sessions/personas）只在 `run_tests.sh|bat` 里做。

## 坑 / 注意事项（file:line 证据）
1. **快组不是完全离线**：`arch_cli_test.py:100-118` 的 `t4_server()` 调 `routes_mode.start("arch", ...)`，
   `routes_mode.py:363-367,484` 会真起后台线程跑真实 `run_arch`；实测观测到对外 443 SYN 与
   `llm/client.py:339` 的 9 条重试日志——有网+有 key 的计算机会真花钱，无网则慢 ~2 分钟。
2. `--strict` 的"清单漂移"检查已名存实亡：`run_quick.py:340-343` 在单一清单模式下恒返回 `[]`；
   仅保留"清单里的脚本必须存在"这一硬检查，且**没有**"tests/*_test.py 是否均已登记"的守卫。
3. 3 个未登记类测试：`sentinel_live_test.py`（真调模型、按需手动，合理）、`test_spinner.py`、
   `test_thinking_log.py`（纯离线 unittest 漏登记）；`live_progress_test.py` 0 断言仍占快组名额。
4. 测试产物写 `xlly-harness/.selftest/`（已 gitignore）；跑完 `git status` 应仍为 0 脏。

## 维护提示
新增套件必须登记进 `tests/run_quick.py` 的 QUICK/FULL（并在本表补一行）；改跨设备/路由/工具/配置后跑
`python scripts/gen_ai_docs.py --check`；发布前必须实跑 `--strict` 且接受它 12 分钟的成本。
