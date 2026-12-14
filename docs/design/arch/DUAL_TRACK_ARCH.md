# 双轨升级 · 架构设计文档

> [!IMPORTANT]
> **本文已归档，结论已落地。** 生成于 2026-10-02，当时状态是
> 「待主人拍板技术路线」；路线后来定了，且最终走的是**第三条**：
>
> - **前端只保留 `xlly-saas`**（Vue 3 + Vite + Go 网关）。
>   本文件里说的「轨道二：前端做在 `xlly_harness/web/static/`」那一套
>   **已于 2026-10-04 删除**（`web/static/`、`web/sw.js`、`webapp/`
>   全部移除，见 commit `bac75d8` / `d29597e`），能力并入 saas。
>   留档在 `<U盘根>/archive/retired-web/`。
> - **没有引入 FastAPI**：它唯一的用途是 `webapp/`，已随上面删除；
>   `requirements.txt` 里的 fastapi / uvicorn 也一并移除。
>   （`websockets` 保留 —— `tools/browser_cdp.py` 另有使用。）
> - 因此下面第一节表格里的「前端：已有两套」与「未装的第三方」中
>   fastapi/uvicorn 两项**已过时**，读的时候请按本节更正。
>
> 保留本文是因为它记录了当时的取舍推导（零依赖铁律 vs 引入重依赖的冲突），
> 那部分结论仍然成立、仍有参考价值。

> 生成：2026-10-02　状态：**盘点完成，待主人拍板技术路线**
> 前置备份：`git commit -m "backup before dual-track upgrade"`
> **（2026-10-04 追记：路线已定 —— 只保留 saas；本文转为历史归档）**

---

## 一、盘点结论（先说最要紧的）

**这两条轨道，项目里已经有相当完整的地基了**，不是从零开始：

| 指令要求的东西 | 现状 | 位置 |
|---|---|---|
| Web 后端（HTTP 接口） | **已有**，自研 stdlib http.server，40+ 路由 | `xlly_harness/server/app.py` + 11 个 routes_*.py |
| 流式输出 | **已有**，SSE（非 WebSocket） | `server/sse.py` + `/v1/chat/stream/<turn_id>` |
| 前端 | **已有两套**：① stdlib web/static ② xlly-saas（Vue3 CDN + Go 网关） | `xlly_harness/web/`、`../xlly-saas/` |
| 高级 TUI | **已有**：`cli/wui/`（6 模块全屏工作台）+ `cli/tui_advanced.py` | `xlly_harness/cli/wui/` |
| 动画层 | 刚做完：`cli/anim.py`（能力探测 + 7 套风格） | `xlly_harness/cli/anim.py` |
| 自研 rich 风格渲染 | **已有** 54KB + 25KB | `cli/rich.py`、`cli/rich_advanced.py` |

**未装的第三方**：fastapi / uvicorn / websockets / textual（`rich` 已装）。

---

## 二、致命冲突（必须先解决，否则后面全白做）

### 冲突 1：零依赖铁律 vs 引入 fastapi/uvicorn/textual

- 项目记忆明文：「**零第三方依赖**」，且这是 U 盘「插上就能跑、不用 pip install」的根基。
- 指令要求引入 4 个重依赖（fastapi 还带 pydantic/starlette 等一串传递依赖）。
- 一旦引入，U 盘插到没网的新机器就**起不来**——除非把整套依赖打进 `runtime/py-libs`（体积 +20MB 起，且跨平台 wheel 要分平台准备）。

### 冲突 2：FastAPI + WebSocket vs 现有自研 HTTP + SSE

- 现有 `server/` 已经跑通 40+ 路由 + SSE 流式，稳定在用（手机端、网页版都在吃这套）。
- 换成 FastAPI 意味着**重写整个服务层**，而指令又要求「严禁改核心、原有 API 必须能响应」——两者直接打架。
- 且 SSE 已经能满足「打字机流式」需求（单向推送，聊天场景够用）。

### 冲突 3：Textual vs 现有 wui

- `cli/wui/` 已有全屏布局（layout/screen/renderer/agent_link/input_win），是零依赖自研。
- 引 Textual 等于把已有的全屏 TUI 推倒重来，且它在 Termux 上要降级——而现有 wui 本来就是为 Termux 调的。

---

## 三、现有 API 复用清单（给前端用，一个都不用新写）

### 状态 / 元信息
| 路由 | 用途 |
|---|---|
| `GET /health` | 存活探针 |
| `GET /v1/status` | 模型/会话/工作区/工具数（banner 与状态栏数据源） |
| `GET /v1/balance` | 账户余额 |
| `GET /v1/health` | 自检 |

### 会话 / 历史
| 路由 | 用途 |
|---|---|
| `GET /v1/workspaces`、`/v1/workspaces/sessions` | 工作区与会话列表（左侧栏数据源） |
| `GET /v1/sessions`、`/v1/sessions/<id>/history` | 会话与历史消息 |
| `GET /v1/history` | 历史 |
| `GET /v1/traces` | 轨迹 |

### 对话 / 流式（核心）
| 路由 | 用途 |
|---|---|
| `POST /v1/chat` | 发起一轮对话 |
| `GET /v1/chat/stream/<turn_id>` | **SSE 流式**（打字机效果的数据源） |
| `GET /v1/events` | 通用 SSE 事件流 |

### 配置 / 工具 / 其它
| 路由 | 用途 |
|---|---|
| `GET /v1/web/config`、`/v1/web/presets`、`/v1/web/system` | Web 设置面板 |
| `GET /v1/web/tools/status`、`/v1/tools`、`/v1/tools/active` | 工具与运行态（右侧仪表盘） |
| `GET /v1/models`、`/v1/quick/presets` | 模型与预设 |
| `GET /v1/logs`、`/v1/logs/stats`、`/v1/logs/files` | 日志 |
| `POST /v1/web/uploads`、`GET /v1/uploads/<name>` | 附件上传 |
| `GET /v1/workflows` | 工作流 |

**结论：Web UI 需要的数据，现有接口 100% 覆盖**，包括流式、工具状态、余额、会话列表。

---

## 四、双轨设计（两条路线，请主人选一条）

### 路线 A：零依赖增强（推荐）
保住铁律，在现有地基上补体验：

- **轨道一（TUI）**：增强 `cli/wui/`——加右侧状态栏（模式/Token/步数）、加计划树与专家卡片、鼠标支持（xterm 鼠标协议）。不引 Textual。
- **轨道二（Web）**：前端做在 `xlly_harness/web/static/`，单文件 HTML + Tailwind CDN + Vue3 CDN + Prism CDN（**无需 npm**，符合指令）；后端沿用现有 `/v1/*` + SSE。
  - 三栏布局、模式开关（Plan/Goal/Team）、Markdown 渲染、代码复制、仪表盘，全部可用现有接口实现。
- **代价**：无。U 盘依旧插上就跑。
- **收益**：立即可用（现有服务已在跑），风险最低。

### 路线 B：按指令引入 FastAPI + Textual
- 需先把 fastapi/uvicorn/websockets/textual + 传递依赖打进 `runtime/py-libs`（分平台）。
- server 层要**并行**跑一套新服务（不能动老的，否则违反「禁改核心」）。
- Termux 上要能降级（Textual 不加载）。
- **代价**：体积、复杂度、维护两套服务层。
- **收益**：WebSocket 双向、Textual 组件生态。

### 人家建议
**路线 A**。理由：指令的核心诉求是「体验升级」，而现有 SSE + 40 个接口已经完全够撑起那套三栏 UI；引 4 个重依赖换来的主要是「框架名字」，却赌上 U 盘便携这个根本卖点。若主人坚持路线 B，人家会把它做成**可选层**（装了依赖才启用，没装自动走 A），不破坏现状。

---

## 五、下一步（待主人拍板后执行）

1. 路线确认
2. 按指令第二步做「接口设计」的落地版（基于复用清单）
3. 实现所选路线
4. 回归：`xlly`（原 TUI）、网页版、`xlly_web.sh` 三者都要能起
5. 交付报告

**未动的核心**：API 路由、模式实现、工具调用逻辑一律未改（本次仅备份 + 盘点 + 出文档）。
