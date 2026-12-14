# HANDOFF（0.35.5 历史快照）

> 2026-10-22 / 0.35.5 / branch feature/uia-recording。旧 HANDOFF 已归档到 `docs/archive/`，不作为事实源。
>
> 【已更正 2026-11-08】本文标题原为"HANDOFF（当前状态）"，但内容停留在 0.35.5；当前版本是 0.45.1。
> 下文所有数字（149 路由 / 546 工具 / 193 套件）均为 **0.35.5 当时快照**，不要当现状引用。
> 现状请看 `docs/ai/FACTS.md`（生成物）与 `docs/releases/RELEASE-0.46.0.md`
> （2026-12-08：0.46.0 开发中草稿，未正式发布；上一正式版说明见
> `docs/releases/RELEASE-0.45.2.md`）。
> 文档总索引（分类/目录结构/校验命令）：`docs/README.md`。
> 本阶段发布了什么、什么没做完：见 `docs/releases/RELEASE-0.35.0.md`。
> **0.35.5 同步工具加固；0.35.4 目标模式回归引擎；0.35.3 小屏侧栏不打开；0.35.2 修复模型切换/大屏侧栏/设置扩展；0.35.1 修复侧栏详情；0.35.0 是 TUI 模块化 + 弹窗体系（描边/深色/精确选择）阶段版；0.35 UI 收敛已部分启动。**
> 0.35.5 变更见 `docs/releases/RELEASE-0.35.5.md`；0.35.4 修复见 `docs/releases/RELEASE-0.35.4.md`；0.35.3 变更见 `docs/releases/RELEASE-0.35.3.md`；0.35.2 变更见 `docs/releases/RELEASE-0.35.2.md`；0.35.1 修复见 `docs/releases/RELEASE-0.35.1.md`；0.35.0 变更见 `docs/releases/RELEASE-0.35.0.md`。
> **0.34 逐条验收实测（15 项：6 过 / 3 半 / 6 未做）：见 `docs/releases/AUDIT-0.34.md`。**

## 当前基线

- 三界面：CLI、TUI、WebUI；四系统：Windows/Linux/macOS/Termux；分布式 Agent 是项目初衷。
- `xlly_harness` 源码约 106k 行；149 条去重路由；546 个唯一 `@tool` 名；`run_quick` 193 个套件。
- 0.35.0 阶段：TUI 终端适配层、弹层/菜单点击、模式与计时显示、上下文压缩触发收口；
  旧 `Terminal` 仍作 fallback，真 Linux/macOS/Termux PTY 未验。

## 启动

```bash
xlly                     # CLI
xlly.bat tui            # TUI v2（Windows；POSIX: xlly.sh tui）
python run_server.py     # 服务端 127.0.0.1:8765
```

WebUI：`xlly_web.bat` 当前指向仓库外 `xlly-saas`（8780）；仓库内 `web/static`/`webapp` 是回退/历史实现。

## 测试基线

```bash
python tests/run_quick.py --strict
python tests/tui_app_test.py
python tests/tui_render_test.py
python tests/tui_terminal_adapter_test.py
python tests/tui_terminal_matrix_test.py
python tests/tui_dialog_contract_test.py
python tests/tui_button_audit.py
python tests/tui_platform_guard_test.py
python tests/tui_perf_test.py
python tests/version_consistency_test.py
python scripts/tui_pty_smoke.py
python scripts/gen_ai_docs.py --check
```

CI 已改 Ubuntu+Windows：eval、smoke、run_quick --strict、TUI 护栏、文档与仓库卫生；四系统真机矩阵仍待 0.36。

## 已知风险（按优先级）

1. **P0（0.34 已做索引层，存量泄露未止）**：`data/`、`runtime/`、`__pycache__`、`secrets.toml`
   已全部出库（`git ls-files` 实测 0 / 0 / 空），但 **`data/secrets.toml` 仍在 git 历史里**
   （`git log --all -- data/secrets.toml` 仍有 `81f5ada2a` 首次写入、`8bdec9bde` 删除两条），
   且密钥轮换未做、Windows ACL 未做。按原定 0.34 A.3 必须重写历史 + 轮换后才算关闭。
2. **P0**：分布式默认关闭（discovery off、fleet peers 空、remote goal 0）；测试多为同机假对端，缺跨系统真通信矩阵。
   0.34 只落了稳定 `device_id`（`agents_lang/identity.py`）；per-peer secret 轮换/吊销、TLS SPKI 指纹固定**均未实现**。
3. **P1**：WebUI 三套实现并存，官方入口是外部 saas，仓库内 static/webapp 状态需收敛。
4. **P1**：0.35.0 只抽出终端适配层（`cli/tui/terminal/`）；`tui_loop.py` 仍有约 6.5k 行、`tui_app.py` 约 2.7k 行，TUI 完全拆模块仍是 0.35。
5. **P1**：150 条手写路由无机器 manifest；配置路径漂移曾致 404。
6. **P2**：122 TODO、大量宽泛异常；关键路径要加可观测性。

## 下一步

`0.34.0` 只是 0.34 的第一步（A 索引层 + B.1 device_id + CI 门禁）。
补齐顺序：**历史重写 + 密钥轮换** -> per-peer secret 轮换/吊销 -> TLS SPKI 固定 -> 分布式 C/D 项；
0.34 全部达标前，0.35 UI 收敛/0.36 四平台/0.37 发布不启动。详见 `docs/releases/RELEASE-0.34.0.md` 第七节与 `docs/ai/NEXT-PHASE.md`。

历史层清理工具已就绪（先在合成仓库上验证过 7/7 验收）：

```bash
python scripts/history_scrub.py           # 预演（只读，6 秒出报告）
python scripts/history_scrub.py --go      # 真跑：先 git bundle 全量备份，再重写并自检
```

真跑前必须知道：它会改所有提交哈希，手机/云/U 盘的副本**不能 git pull**，必须重新克隆；
密钥轮换要在仓库外完成（三端同时失效，先发新值再删旧值）。