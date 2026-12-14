# XLLY 项目审查报告

生成时间：2026-09-28
项目路径：/data/data/com.termux/files/home/xlly-harness
项目版本：0.28.0（pyproject.toml）
（注：本报告的**规模数字**仍是 2026-09-28 那次快照的统计口径，
  与 0.28.0 的实际规模已不同；仅版本号按当前 pyproject 对齐。）
Python 环境：3.14.6

---

## 一、项目概览

| 项目 | 数值 |
|---|---|
| 包名 | xlly |
| 版本 | 0.28.0 |
| Python 文件 | 166 个 |
| 代码总行数 | 21915 行 |
| 子包数 | 23 个 |
| 顶层模块 | 10 个 |
| 注册工具 | 163 个 |
| 入口命令 | 6 个有效 + 2 个废弃 |
| REPL 斜杠命令 | 39 个 |
| 目录大小 | 1.3M（清理后） |
| 硬依赖 | 无（可选依赖用于 Office/OCR/PDF） |

一句话定位：运行在 Android/Termux 上的手机 Agent，纯 Python 实现，把大模型
接到手机本地，能执行 shell、读写文件、联网、调用手机系统能力、生成文档、
做数据可视化，并带有记忆、技能、专家团、事件、工作流、定时任务等能力。

---

## 二、架构分层

```
┌─ 交互层 ─────────────────────────────────────────┐
│  cli/ (6434行)  server/ (2053行)  client/          │
│  [2026-10-04] web/ 已退役：static/ 与 sw.js 删除，  │
│  Web 界面统一到 ../xlly-saas（Vue 3 + Go 网关）     │
├─ 编排层 ─────────────────────────────────────────┤
│  agent/ (1477行)  agents/  workflow/  scheduler/  │
│  boot/                                            │
├─ 能力层 ─────────────────────────────────────────┤
│  tools/ (5198行)  llm/  memory/  growth/          │
│  skills/  mcp/                                    │
├─ 感知层 ─────────────────────────────────────────┤
│  perception/  power/  safety/  persona/  events/  │
├─ 支撑层 ─────────────────────────────────────────┤
│  storage/  trace/  config/logger/ui/cost 等       │
└──────────────────────────────────────────────────┘
```

---

## 三、关键模块

| 模块 | 行数 | 关键文件 | 职责 |
|---|---|---|---|
| agent | 1477 | loop.py / context.py / prompt.py | Agent 主循环、上下文治理、系统提示构造 |
| tools | 5198 | registry.py + 41 工具文件 | 163 个注册工具，核心常驻 26 个，其余按需解锁 |
| cli | 6434 | repl.py / render.py / menu.py | TUI 前端、39 斜杠命令、流式渲染 |
| server | 2053 | app.py + 9 个 routes_*.py | HTTP API、SSE 推送、Web 后端 |
| llm | 445 | client.py | 唯一 SSE 实现，重试/采样/reasoning 清洗 |
| memory | 316 | episodic.py / rag.py | 情节记忆 + RAG 检索 |
| growth | 376 | reflector.py / skills.py / queue.py | 自我反思、技能沉淀、任务队列 |
| workflow | 529 | engine.py / nlp.py | 工作流引擎，支持依赖并行 |
| events | 675 | bus.py / triggers.py / nlp.py | 事件总线、触发器 |
| agents | 262 | teams.py / orchestrator.py | 专家团编排（research/dev/review） |
| storage | 530 | sessions.py / vector.py / jobs.py | 会话、向量、任务持久化 |
| trace | 439 | recorder.py / replay.py / diff.py | 执行追踪、回放、差异 |
| perception | 304 | notify_watch.py / classifier.py | 通知监听、内容分类 |
| safety | 231 | guard.py / classifier.py | 安全护栏、危险命令拦截 |

### 顶层 10 个环境模块

| 文件 | 行数 | 作用 |
|---|---|---|
| config.py | 102 | 全局配置读取 |
| config_loader.py | 330 | 配置加载保存，敏感字段分离到 secrets.toml |
| logger.py | 198 | 结构化日志：级别、轮转、内存缓冲 |
| vault.py | 109 | 密钥保险库 |
| keys.py | 102 | API key 管理 |
| ui.py | 83 | 终端配色常量 |
| cost.py | 79 | 用量/预算统计 |
| history.py | 38 | 对话历史 |
| state.py | 31 | 全局状态字典 |

---

## 四、命令结构

### 入口命令（pyproject.toml [project.scripts]）

| 命令 | 目标 | 用途 | 状态 |
|---|---|---|---|
| xlly | cli.repl:main | 交互式 REPL | 有效 |
| xlly-server | server.app:main | HTTP API 服务（8765） | 有效 |
| xlly-web | server.app:main | **别名**到 HTTP API（原 web.server:start 已弃用、文件已删除） | 有效（但不起网页） |
| xlly-sched | scheduler.runner | 定时任务调度 | 有效 |
| xlly-daemon | boot.daemon:run | 后台守护 | 有效 |
| xlly-mcp | mcp.server:run | MCP 服务 | 有效 |
| xlly-share | xlly_harness.share | 处理系统分享 | 已补回（2026-09-29） |
| xlly-send | xlly_harness.daemon | 向 agent 发消息 | 已补回（2026-09-29） |

### REPL 斜杠命令（39 个）

```
基础   /help /menu /exit /quit /q /clear /history /save /load
配置   /config /model /tools /unlock /plugins /setup /reload
导航   /ls /cd /pwd /log /logo /pager /voice
设备   /battery /net /power
记忆   /memory /rag
任务   /job /jobs /joblog /kill
自我   /self /check /test /upgrade /backup /backups /rollback /usage
```

---

## 五、数据流

```
用户输入
  -> cli/repl.py 捕获
  -> agent/loop.py run_agent()
     -> agent/context.py 治理上下文（估算->清理->压缩）
     -> agent/prompt.py 构造系统提示
     -> llm/client.py 流式请求（唯一 SSE 出口）
        -> on_delta 回调 -> repl 渲染思考/正文
     -> 模型返回 tool_calls
        -> tools/registry.py 查找工具 -> 执行
     -> 结果回填 history -> 下一轮循环
  -> 无工具调用 -> 输出最终回答
```

---

## 六、本次审查发现并修复的缺陷

### 缺陷 1：tools/__init__.py 缩进错误

- 位置：`xlly_harness/tools/__init__.py` 第 54 行
- 现象：`from . import render_tool  # noqa` 顶格书写，脱离 `load_builtin()`
  函数体
- 后果：整个 `tools/__init__.py` 语法错误，`load_builtin` 无法被导入，
  10 处调用点运行时 ImportError
- 修复：该行补 4 空格缩进，纳入函数体

### 缺陷 2：agent/prompt.py 字符串提前闭合

- 位置：`xlly_harness/agent/prompt.py` 第 463 行
- 现象：`EXTRA_RULES = """` 字符串在 463 行提前闭合，465-486 行的提示词
  文本（【格式强制约束】【输出渲染】两段）裸露成 Python 代码
- 后果：非法字符【触发 SyntaxError，整个 prompt 模块无法导入
- 修复：将游离文本重新纳入字符串，改为 `EXTRA_RULES += """..."""` 追加块

### 修复验证

| 检查项 | 结果 |
|---|---|
| compileall 全包编译 | 通过，退出码 0 |
| 166 个 py 文件导入 | 成功 166 / 失败 0 |
| load_builtin() | 加载 41 模块 / 163 工具 / 0 失败 |
| EXTRA_RULES 长度 | 2054 字符，正常构造 |
| self_check | 所有模块 import 通过 |

### 附加发现：自检机制存在盲区

`self_check` 此前报告"所有模块 import 通过"，但 compileall 能发现上述
两处语法错误。原因是 `load_builtin()` 逐模块 try-import 并吞掉异常，
而 self_check 未覆盖该路径。建议 self_check 增加 `compileall` 全量语法检查。

---

## 七、冗余清理记录

### 已清理（释放约 237M）

| 项目 | 清理前 | 清理后 | 释放 |
|---|---|---|---|
| xlly 项目冗余 | 4.0M | 1.3M | 2.7M |
| go 编译缓存 | 42M | 0 | 42M |
| pip 缓存 | 37M | 0 | 37M |
| npm 缓存 | 67M | 11K | 67M |
| 历史备份（45->5 个） | 97M | 9.5M | 87M |
| home 顶层垃圾 | - | - | 约 1M |

清理前已做总备份：`20260928-180216-before-clean`

### 待确认大件（未动）

| 文件 | 大小 | 判定 |
|---|---|---|
| WeChatSetup.exe | 271M | Windows 安装包，Termux 无法运行，建议清 |
| dsh-termux.tgz | 49M | 压缩包，dsh-test 已解压，建议清 |
| mc_server | 751M | 疑似有用，建议保留 |
| dsh-test | 305M | 疑似有用，建议保留 |
| fabric | 276M | 疑似有用，建议保留 |

---

## 八、当前运行配置

配置文件：`~/.xlly_harness/config.toml`

| 配置项 | 值 |
|---|---|
| provider | openai |
| base_url | https://api.deepseek.com/v1 |
| model | DeepSeek-V4.1-Flash (id: deepseek-flash) |
| current_preset | strong |
| temperature | 0.3 |
| max_tokens | 393216 |
| max_context_chars | 1200000 |
| effort | low |
| max_steps | 200 |
| plan_threshold | 2 |
| compact_threshold | 200 |
| llm_timeout | 900 |
| retry_times | 8 |
| events.enabled | false |
| mcp.enabled | false |

---

## 九、已知问题与建议

### 问题清单

| 优先级 | 问题 | 影响 | 建议 |
|---|---|---|---|
| 已修复 | SOURCE_README 标注 0.16.0，pyproject 为 0.25.1 | 版本信息误导 | 已修复：三处文档统一为 0.27.0（2026-10-01） |
| 中 | egg-info/entry_points 仍含 2 个废弃入口 | 与 pyproject 不同步 | 重新 pip install -e . |
| 中 | self_check 无法发现语法错误 | 自检盲区 | 增加 compileall 检查 |
| 中 | 当前模型 DeepSeek-V4.1-Flash 不返回思考内容 | 思考区恒为空 | 换 deepseek-reasoner |
| 低 | 23 个子包均无 __init__.py（PEP 420） | 依赖 namespaces=true | 保持现状即可 |

### 设计亮点

1. 工具按需解锁：核心常驻 26 个，其余靠 find_tools 搜索解锁，控制 token
2. 上下文治理双模块分工：context.py 负责零成本清理，compact.py 负责深度摘要
3. LLM 接入单点化：client.py 是全项目唯一 SSE 实现
4. 无第三方硬依赖：可选依赖按需安装

---

## 十、结论

项目结构清晰、分层合理，23 个子包按职责划分为 5 层，21915 行代码。
本次审查修复了 2 处阻塞性语法错误，清理冗余 237M，全包 166 文件编译
与导入验证通过。项目当前可正常运行。

主要待办：同步 README 版本号、刷新 egg-info 入口、给 self_check 增加
语法检查。

---

报告由 XLLY Agent 自动生成
