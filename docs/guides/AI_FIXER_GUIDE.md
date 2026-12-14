# AI 修复指南

本文件给“修 XLLY 的 AI”看。事实源是代码和测试，不是旧 HANDOFF。

## 修复流程

1. 定位层：界面（CLI/TUI/WebUI）、服务端路由、agent 循环、工具、存储、平台适配、分布式协议。
2. 读相关源码和测试；先确认失败是“显示问题”还是“数据/权限/平台/网络”问题。
3. 平台差异只改 `platforms/`；分布式差异只改 `agents_lang/`/`arch/` 并在失败时如实降级。
4. 改核心优先于改界面；三界面共享 `/v1`，不要在某个界面复制业务逻辑。
5. 运行最小测试，再运行 `run_quick.py --strict`；TUI 改动加 `tui_app/tui_render` 与 PTY。
6. 改了路由/工具/配置/协议/套件，运行 `python scripts/gen_ai_docs.py --write`。

## 高风险区

| 区域 | 风险 |
|---|---|
| `data/secrets.toml` / DB | **未被 Git 跟踪**（`.gitignore` 排除，2026-11-08 复核；旧句称"被跟踪"有误）；不要打印/复制内容；清理需单独授权 |
| `server/app.py` | 182 条去重路由（2026-11-08 复核；旧记 150 条）；路径/鉴权/CORS 易漂移 |
| `tools/registry.py` | 工具解锁、别名、重复注册、错误前缀判定 |
| `platforms/` | Windows 进程组/探活、Termux wake-lock、macOS 无 setsid |
| `agents_lang/` | 签名/TLS/重放/限流/默认关闭；失败不能伪装成功 |
| `tui_loop.py` | 5.3k 行巨型状态机；先读再改，保持渲染/命中共享几何 |
| `config_loader.py` | 配置键必须能映射到 config 属性，否则静默失效 |

## 失败处理

- 不吞异常；关键路径记录可读错误。
- 不把“未确认/未启用”写成成功；分布式/工具/目标模式必须如实标注。
- 不读旧文档推断行为；以代码 + 测试为准。
- 修复后必须给出可复现命令和真实结果。

## 常用入口

```bash
python tests/run_quick.py --strict
python tests/tui_app_test.py
python tests/tui_render_test.py
python scripts/tui_pty_smoke.py
python scripts/gen_ai_docs.py --check
```