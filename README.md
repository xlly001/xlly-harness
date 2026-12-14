<div align="center">
<pre>
██╗  ██╗██╗     ██╗     ██╗   ██╗
╚██╗██╔╝██║     ██║     ╚██╗ ██╔╝
 ╚███╔╝ ██║     ██║      ╚████╔╝
 ██╔██╗ ██║     ██║       ╚██╔╝
██╔╝ ██╗███████╗███████╗   ██║
╚═╝  ╚═╝╚══════╝╚══════╝   ╚═╝
</pre>
</div>

<h1 align="center">XLLY Harness</h1>

<p align="center">
  可移动的分布式多系统 Agent —— 一个本机 Agent，三个操控界面，四个操作系统，设备之间可协作。
</p>

<p align="center">
  <a href="https://github.com/xlly001/xlly-harness/actions/workflows/ci.yml"><img src="https://github.com/xlly001/xlly-harness/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/xlly001/xlly-harness/actions/workflows/docs.yml"><img src="https://github.com/xlly001/xlly-harness/actions/workflows/docs.yml/badge.svg" alt="AI Docs"></a>
  <img src="https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white" alt="Python 3.9+">
  <img src="https://img.shields.io/badge/runtime%20deps-zero-2ea44f" alt="Zero runtime dependencies">
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS%20%7C%20Termux-4B6AFA" alt="Platforms">
  <img src="https://img.shields.io/badge/version-0.46.0-blue" alt="Version 0.46.0">
</p>

## ✨ 项目卡片

<table>
  <tr>
    <td width="50%" valign="top">
      <h3>🖥️ 三个操控界面</h3>
      <p>CLI（repl / fcli）、全屏 TUI v2、WebUI；三套界面共享同一套服务端 <code>/v1/*</code> 与 Agent 核心。</p>
    </td>
    <td width="50%" valign="top">
      <h3>🌍 四个系统</h3>
      <p><b>Windows</b>、<b>Linux</b>、<b>macOS</b>、<b>Android Termux</b>；平台差异集中在 <code>xlly_harness/platforms/</code>。</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>🕸️ 设备协作</h3>
      <p>基于 <code>agents_lang</code> 的签名通信、TLS 指纹校验、设备名册、能力路由、编队（fleet）与交接（handoff）。</p>
    </td>
    <td width="50%" valign="top">
      <h3>🧰 零运行时依赖</h3>
      <p>核心只用 Python 标准库；加密、终端行编辑、HTTP、渲染等可选能力按需导入，缺失时显式降级并说明原因。</p>
    </td>
  </tr>
</table>

## 🚀 快速开始

需要 Python 3.9+；核心功能无需安装任何第三方依赖。

```bash
# 可选：以可编辑模式安装（提供 xlly / xlly-server 等命令）
python -m pip install -e .

# CLI（交互）
xlly
# CLI（单次任务）
xlly run -p "解释这个仓库的构建流程"
# TUI v2（Windows / POSIX）
xlly.bat tui       # Windows
xlly.sh tui        # Linux / macOS / Termux
# 后端（默认 127.0.0.1:8765）
python run_server.py
```

Windows 便携包可直接双击 `xlly.bat`。Web 控制台当前由 `xlly_web.bat` 拉起外置 `xlly-saas`（Vue + Go 网关，默认 8780）；仓库内 `xlly_harness/web/static` 与 `xlly_harness/webapp` 属于历史/回退实现。

## 🧭 界面速查

| 界面 | 入口 | 说明 |
|---|---|---|
| CLI | `xlly` / `xlly run -p "..."` / `xlly-fcli` | 交互式 repl 与单次任务；`XLLY_UI=repl\|fcli\|wui` 可显式选择界面 |
| TUI v2 | `xlly tui` / `xlly.bat tui` / `python -m xlly_harness.cli.tui_app` | 全屏终端界面 |
| WebUI | `xlly_web.bat` | 外置 `xlly-saas`，默认端口 8780 |
| 服务端 | `python run_server.py` | 默认 `127.0.0.1:8765`，三界面共享 `/v1/*` |

## 📸 真实 TUI 界面

> 以下为当前仓库在 Windows 上运行 TUI v2 时截取的真实终端画面（示例会话，隔离数据根，未包含本机敏感信息）；截图目录见 `docs/shots/tui-20261214/`。

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/shots/tui-20261214/welcome.png" width="100%" alt="TUI v2 欢迎界面截图">
      <p align="center">欢迎界面（终端大字与输入框）</p>
    </td>
    <td width="50%" valign="top">
      <img src="docs/shots/tui-20261214/chat.png" width="100%" alt="TUI v2 对话界面截图">
      <p align="center">对话与回复</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/shots/tui-20261214/settings.png" width="100%" alt="TUI v2 设置面板截图">
      <p align="center">设置面板</p>
    </td>
    <td width="50%" valign="top">
      <img src="docs/shots/tui-20261214/leader.png" width="100%" alt="TUI v2 快捷键 leader 面板截图">
      <p align="center">快捷键 leader 面板</p>
    </td>
  </tr>
</table>

## 🏗️ 架构一瞥

```mermaid
flowchart LR
    UI["CLI / TUI / WebUI"] --> API["服务端 /v1/*"]
    API --> CORE["Agent 核心<br/>loop · prompt · context · compact"]
    CORE --> TOOLS["工具注册表"]
    CORE --> SAFETY["安全层<br/>权限 · sandbox · sentinel · preflight"]
    CORE --> STORAGE["存储<br/>sessions · history · jobs · tasks"]
    CORE --> PLATFORMS["平台适配器<br/>Windows · Linux · macOS · Termux"]
    CORE -.->|"默认关闭，需显式配置"| DIST["agents_lang 分布式<br/>名册 · TLS · 编队 · handoff"]
```

## 🧩 四平台

| 平台 | 适配要点 |
|---|---|
| Windows | `cmd.exe /c`；`DETACHED_PROCESS` / `CREATE_NEW_PROCESS_GROUP`；`OpenProcess` 探活；`taskkill /T /F`；优先 winpython |
| Linux | bash；`setsid` / `start_new_session`；`xdg-open` / `gio` |
| macOS | bash；无 `setsid`，用 `nohup &`；`open`；TCC 权限自检 |
| Termux（Android） | bash；`termux-wake-lock`；`setsid`；`termux-open` / `am start` |

平台差异集中在 `xlly_harness/platforms/`，业务层不直接判断平台；无法识别平台时抛出 `UnsupportedPlatformError` 并优雅报错。

## 🌐 分布式

本机 Agent 通过 `agents_lang` 与其他设备通信：消息签名、TLS 指纹校验、设备名册、能力路由、编队（fleet）、交接（handoff）。协议入口 `/v1/agents/lang/*`，消息支持 `hello`、`ping`、`status`、`notify`、`task`、`reply`、`progress`、`cancel`、`handoff`。

分布式能力**默认关闭**（`discovery=off`、`ARCH_FLEET_PEERS` 为空、远端目标步数默认 0），需显式配置；启用方式和信任边界见 [docs/ai/DISTRIBUTED.md](docs/ai/DISTRIBUTED.md)。

## 🧪 测试

```bash
python tests/run_quick.py            # 快组
python tests/run_quick.py --full     # 追加真实模型，慢/花钱
python tests/run_quick.py --strict   # 清单漂移即失败
python tests/tui_app_test.py
python tests/tui_render_test.py
python scripts/tui_pty_smoke.py
```

CI 在 push / PR 时运行 `python tests/run_quick.py --strict`、`python scripts/gen_ai_docs.py --check` 等检查，见 [`.github/workflows/ci.yml`](.github/workflows/ci.yml)。

## 📚 文档卡片

文档统一收在 [`docs/`](docs/README.md)，按主题分层：

| 主题 | 入口 |
|---|---|
| 总索引 / 目录结构 | [`docs/README.md`](docs/README.md) |
| 跨根仓 / Harness / SaaS 的统一 Code Wiki | 便携根 `docs/CODE-WIKI.md`（父仓文档；单独 checkout 本子仓时不存在，故不设跨仓链接） |
| AI 事实、架构、三界面/四平台/分布式 | [`docs/ai/ARCHITECTURE.md`](docs/ai/ARCHITECTURE.md) |
| 行为契约（改代码前先读） | [`docs/contracts/GOAL-MODE-CONTRACT.md`](docs/contracts/GOAL-MODE-CONTRACT.md) |
| 便携部署 / 使用说明 / 三端同步 | [`docs/guides/PORTABLE.md`](docs/guides/PORTABLE.md) |
| 发布说明 | [`docs/releases/RELEASE-0.46.0.md`](docs/releases/RELEASE-0.46.0.md)（开发中草稿；上一正式版 [0.45.2](docs/releases/RELEASE-0.45.2.md)） |
| 生成的工具清单 | [`docs/reference/TOOLS-INVENTORY.md`](docs/reference/TOOLS-INVENTORY.md) |
| 当前阶段状态 | [`HANDOFF.md`](HANDOFF.md) |
| AI 自动规则 | [`AGENTS.md`](AGENTS.md) |
| 贡献指南 / 变更日志 | [`CONTRIBUTING.md`](CONTRIBUTING.md) / [`CHANGELOG.md`](CHANGELOG.md) |
| 代码事实表（生成） | [`docs/ai/FACTS.md`](docs/ai/FACTS.md) |

生成与校验代码事实表：

```bash
python scripts/gen_ai_docs.py --write
python scripts/gen_ai_docs.py --check
```

## 📌 仓库整洁约定

- 仓库只提交产品代码、测试、文档与必要资源；运行态数据（`data/`、`runtime/`、`mode_jobs/`、`bugscan/`、`.selftest/`）、数据库、密钥、锁文件、临时探针与备份不入库。
- 提交前运行 `python tests/repo_hygiene_test.py`，CI 同样会拦截敏感路径、凭据形状与无关文件。
- 旧 HANDOFF、旧设计稿、`.bak-*` 都在 [`docs/archive/`](docs/archive/)，仅用于追溯，不作为事实源。
