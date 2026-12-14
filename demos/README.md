> 人工维护：2026-10-20（test-auditor）；自动骨架由 Lead 生成后人工校准。

# xlly-harness/demos —— 终端体验演示脚本（非生产入口）

## 职责
用可运行脚本把"用户能看到的体验"跑给开发/产品看：向用户提问、输出格式总览、CLI 输出规范逐层演示、接口体检。
这些**不是** CLI/TUI 的启动入口（入口见 `entry/`、`launchers/`、根 4 个 `启动-*`）。

## 关键文件 / 入口表
| 文件 | 作用 / 用法 |
|---|---|
| `ask_demo.py` | 真机体验"向用户提问"短/长提问：复用 `R._ask_box` / `R._route_input` / `A.ask_user` 同一条 repl 链路 |
| `output_demo.py`（15KB） | 输出格式总演示：把 `cli/render.py`、`cli/rich.py` 等所有输出链路各调一遍，肉眼验观感 |
| `cli_output_design.py` | CLI 输出规范 v1 的逐层真跑（配 `docs/CLI-OUTPUT-SPEC.md`），方便截图存档 |
| `_probe_api.py` | 接口体检：真实 HTTP 打一遍，记录状态码/返回体前缀/是否 JSON（需后端在跑） |

## 怎么跑（真实命令）
```bash
cd C:\xlly\xlly-portable\xlly-harness
python demos/ask_demo.py
python demos/output_demo.py
python demos/cli_output_design.py
python demos/_probe_api.py          # 需要 python run_server.py 在 8765 上跑着
```
Windows 建议先 `chcp 65001` + `set PYTHONUTF8=1`，否则中文/ANSI 会乱码；管道/CI 下 demo 会自动降级纯文本。

## 依赖与平台差异
- 零第三方依赖，纯标准库。
- 需要真 TTY 的交互（ask_demo 的提问框、output_demo 的流式/清屏）在非 TTY（重定向/CI）下表现不同；
  `cli_output_design.py` 用 `isatty` 自动降级，颜色可用 `NO_COLOR=1` / `XLLY_ANIM=off` 关闭。
- Windows 老 console 需 `enable_windows_vt()`（bootstrap 已调）才有 ANSI；`_probe_api.py` 与平台无关但依赖后端端口。

## 相关测试
- `tests/cli_ui_spec_test.py`、`tests/cli_blocks_render_test.py` / `cli_tool_render_test.py` / `cli_body_render_test.py` /
  `cli_code_block_test.py`、`tests/color_block_test.py`、`tests/block_audit.py` 是这些渲染的**事实源与自动回归**。
- `tests/api_robustness_test.py` 与 `_probe_api.py` 打同一个后端（不可达时自跳过）。

## 坑 / 注意事项
1. 演示脚本不做断言，不能当回归门禁用；改渲染后请跑上面列出的对应 `tests/*` 套件。
2. `ask_demo.py` 会占用真实终端交互（等待输入），不要在无人值守脚本里跑。
3. `cli_output_design.py` 的宽度/颜色依赖真实终端尺寸；截图前先固定终端宽度，避免"截图不同=代码坏了"的误判。
4. `_probe_api.py` 会创建/清理测试数据，但也可能打到真实服务——别在从别人正在用的实例上反复跑。

## 维护提示
新增 demo 优先复用生产渲染函数（不要在 demo 里手写一套渲染）；文档级"输出规范"变更时同步更新
`docs/CLI-OUTPUT-SPEC.md` 与 `cli_output_design.py`。
