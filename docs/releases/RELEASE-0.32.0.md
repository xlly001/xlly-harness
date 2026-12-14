# XLLY 0.32.0 —— 全屏 TUI 用户实测轮 + 三端同步

> 这一版的主线：**把 opencode 式全屏 TUI 从"能画出来"推到"用户真能用"**。
> 2026-10-20 一天内按用户实测反馈修了几十个问题，并用真 ConPTY / 真后端 / 真模型
> 逐项复验；同时把 CLI 命令面、Web 控制台的可用性缺陷一并收掉。
> 逐轮记录见 `docs/TUI-USER-TEST.md`（第 1–13 轮）与 `HANDOFF.md` §141。

## 一、TUI：用户实测发现并修掉的问题

- **启动 / 输入**
  - `xlly.bat` 缺 `:tui` 标签导致 `tui` 闪退（`系统找不到指定的批处理标签 - tui`）已修；
  - 中文输入打不进去 / 显示成「浣犲ソ」：ConPTY 的 VT 输入按控制台代码页（GBK）编码，
    改为按 `GetConsoleCP()` 严格解码；不再全局改 `SetConsoleCP`（避免异常退出后批处理乱码）；
  - 启动后端不可达时不再黑屏 ~18s：先进备用屏幕画首帧、后台连接，失败给 `Ctrl+X R` 重连；
  - 连接后**载入当前会话历史**（user/assistant/思考/工具，最近 200 条原始消息），
    不再永远显示欢迎屏；`XLLY_TUI_NO_HISTORY=1` 可回退。
- **布局 / 交互**
  - 输入框竖轨贴住输入框、光标与文字同列、Thought/正文/工具统一缩进 3（T13 断言）；
  - 宽屏自动侧栏、窄屏不越界；40×12 极端窗口可用；
  - 鼠标：VT 输入 + SGR 解析，滚轮滚动 3 行、点击 Thought/工具行展开（shell 子进程返回后
    重新打开输入模式）；
  - leader 提示改瞬态 footer（不再塞进对话）；生成中显示「生成中…（Esc 中断）」；
  - 中断后服务端迟到的 reasoning/content 事件不再渲染成十几条 Thought 碎片。
- **性能**
  - 每条消息显示行按「内容/宽度/展开/流式末块」缓存：480 条消息每帧 65ms(100 列) /
    120ms(60 列) → **1.2–2.1ms**；真实 /v1/sessions/history 最大 1831 条 3.4MB 仅 60ms。
- **斜杠命令**
  - TUI 里 `/history`、`/status` 等依赖后端的命令不再因 client 被写死为 None 而失败；
  - `/status` 从 dict repr 改为可读摘要（版本/模型/会话/上下文/累计 tokens/运行时长/stale/数据根）。

## 二、CLI / 启动器

- `xlly help` 补上 `xlly tui` 入口；
- `xlly sessions`：当前会话置顶 + 真实最近活动（服务端新增 `updated`，复用会话文件 mtime），
  显示「335 条 · 5 分钟前」；`switch` 同样最近优先并给出总数/完整列表提示；
- `xlly run --timeout` 文本模式给出明确「超时：N 秒内回合没有结束」提示；
- `xlly run`（缺参数）/未知命令不再被 `pause` 卡住，退出码原样返回，可脚本化；
- 隔离实例实测 `--resume` / `--resume <名字>`：命中最近会话、不存在则 rc=2 不静默新建。

## 三、Web 控制台

- 鉴权失败（换租户 key）时右上角从静态「未连接」改为「**未连接 · 去设置**」链接 `/settings`，
  设置页可填 API Key；前端已重建并验证正常/失败两种首屏。

## 四、验证

- 真 ConPTY 冒烟：主流程 + 中文输入 + 鼠标滚轮/点击 + 折叠 + shell + 40×12；
- 真模型回合：中文提问 7.5–11.8s、长表格/代码块、串流插话 158ms、409/断网错误提示 0.9s/9.9s；
- 单元/契约：`tests/tui_app_test.py`（T1–T33）、`tests/tui_render_test.py`（T1–T16）、
  `tests/cli_run_test.py`（含 sessions 排序/超时）、`tests/launcher_cli_test.py`、
  `tests/static_scan_guard_test.py` 等；全量 `run_quick` 见 HANDOFF §141。
- 三端：云主机 `ssh cloud` 部署 + 手机 Termux `adb` 双向同步（结果见 HANDOFF §141）。

## 五、版本同步位置

`0.32.0` 共四处：`pyproject.toml` / `xlly_harness/__init__.py` / `xlly_harness/cli/tui_app.py`（VERSION）
/ `xlly_harness/tools/files.py`（`_BAK_TAG`，备份名后缀跟版本走）；打包清单加入本文件。
