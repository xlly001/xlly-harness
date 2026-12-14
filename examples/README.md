# examples/ —— 原型与诊断脚本

这些**不是生产入口**，只是开发期的可运行原型与诊断工具。
两者都零第三方依赖，直接 `python` 运行即可（不要 `pip install` 任何东西）。

## footer-live-demo.py

演示 `cli/footer.py` 的固定底部布局：备用屏 + 固定四行底部 + 流式输出 +
滚轮回看。用真实的 `/v1/status` 与余额数据填充状态行（后端没起也能跑，
会自动退回占位内容）。

    python xlly-harness/examples/footer-live-demo.py

- 打字 → 输入框固定在底部
- 滚轮 / PgUp / PgDn → 内容区回看，底部不动
- Ctrl+C → 退出（会复位滚动区、关鼠标、退备用屏）

**注意**：某些终端 `stdout.isatty()` 返回 False（实测 Git Bash / 被重定向
的场景），此时自动判定会关掉整套固定底部。用环境变量强制打开：

    set XLLY_FOOTER_FORCE=1
    python xlly-harness/examples/footer-live-demo.py

## scroll_probe.py

诊断工具：抓取终端在**滚轮/按键时实际发出的原始字节**，用来判断
"滚不动"到底是终端没上报，还是解析没跟上。

    python xlly-harness/examples/scroll_probe.py

进入备用屏后滚动滚轮、按 ↑↓/PgUp/PgDn、打几个字母，按 `q` 退出。
它会把原始字节、十六进制和解析结果打印出来，并存一份到
`<仓库根>/scroll_probe_out.txt`。

关注输出里的这一行：

    是否出现 SGR 鼠标序列 (ESC[<) : True/False

- **False** → 终端没有上报滚轮（`?1000h/?1006h` 被忽略）。这不是解析问题，
  需要换鼠标上报模式，或者退回键盘（PgUp/PgDn）。
- **True** → 终端有上报，那就是解析/交互层的问题。

## 已知未验证项

`cli/footer.py` 与 `cli/fcli.py` 的**真机交互行为未经人工确认**：
自动化测试覆盖了解析器、几何、差异刷新、命令路径与流式渲染，
但"在真实终端里滚轮是否顺手"这类观感只能由人确认。
上面的探针就是为此准备的。
