# 模型子系统（MODELS）—— 开发文档

> 读者：改模型相关代码/界面/配置的人。
> 事实源是代码与测试；本文只解释**结构、契约与纪律**，数量类事实以 `docs/ai/FACTS.md` 与代码为准。
> 相关文档：[`CONFIG.md`](CONFIG.md)（配置落盘与 secrets 分流）、[`TUI.md`](TUI.md)、[`UIS.md`](UIS.md)、
> [`design/ui/TUI-模型设置重构-20261028.md`](../design/ui/TUI-模型设置重构-20261028.md)（本轮重构的设计稿）。

---

## 0. 一句话结构

**provider（提供商）** 是凭据与地址的容器，**model（模型）** 是发给接口的 id，
**key** 可以挂在 provider 上、也可以挂在单个 model 上，**环境变量**是第三种来源。
"当前用哪个"由 `[model_meta]` 唯一决定。
**"这个模型现在能不能用、为什么不能用"只允许问 `model_state`。**

```
[providers.<slug>]  ──api_key──►  secrets.toml
       │ models = ["id", ...]         ↑
       │                        [model_keys.<id>]  （模型级覆盖）
       └──►  model  ──(current)──►  [model_meta]
```

---

## 1. 代码地图（改哪里）

| 关注点 | 文件 | 说明 |
|---|---|---|
| **可用性判定（唯一真源）** | `xlly_harness/model_state.py` | 纯函数、零依赖、不读盘。`provider_env / provider_status / model_usable / current_model / models_of / groups / all_models / usable_ids / set_provider_models` |
| 内置目录 / 默认模型清单 | `xlly_harness/models_catalog.py` | `PROVIDER_INFO`、`_MODELS`、`data/model_catalog_online.json`、`list_providers / all_models / provider_info / fetch_models / custom_models / save_custom / activate` |
| 按模型存 key | `xlly_harness/model_keys.py` | `save_key / load_all / has_key / configured_ids / activate_with_key`、`validate_key()`（key 形状闸） |
| 配置读写与 secrets 分流 | `xlly_harness/config_loader.py` | `load / save / set_value / coerce_structured / as_list / normalize_structured`；`providers.*.api_key`、`model_keys.*.api_key`、`openai.api_key` 一律搬进 `secrets.toml` |
| 运行时配置常量 | `xlly_harness/config.py` | `apply()` → `MODEL / MODEL_META / PROVIDER_*` 等；模型段跟着 `provider` 走（`[openai]` / `[ollama]`） |
| Web/TUI 公共 HTTP 接口 | `xlly_harness/server/routes_web.py` | `models_catalog_api / providers_api / provider_create / models_fetch / models_add / config_set → _apply_updates` |
| 路由注册 | `xlly_harness/server/app.py` | GET/POST 两张表；新增接口两处都要加 |
| TUI 选择器 | `xlly_harness/cli/tui_models.py` | `_show_models`（列表与折叠）、`_apply_model`（切换）、`_cycle_model`（F2）、`_open_models` |
| TUI 设置组 | `xlly_harness/cli/tui_settings.py` | `model_group_items()`（「模型与出口」组的手写项）、`_model_stats` |
| TUI 模型向导 | `xlly_harness/cli/tui_setting_pages.py` | `_settings_model_add / _build_model_form / _model_field_commit / _model_wizard_save / _settings_model_keys` |
| SaaS WebUI 对话框 | `xlly-saas/web/src/components/model/ProviderDialog.vue` | 两页签（第三方模型提供商 / 自定义模型 API） |
| SaaS WebUI 页面 | `xlly-saas/web/src/views/ModelsView.vue` | 「接入」入口 + 状态行 + 模型/预设/生成参数 |
| 前端内置目录兜底 | `xlly-saas/web/src/data/model-catalog.ts` | 由 `models_catalog.py` 导出，接口可用时应优先用接口 |
| 网关反代 | `xlly-saas/gateway/internal/server/server.go` | `/api/<x>` → `/v1/<x>`（通用，新增接口不用改 Go） |

---

## 2. 数据模型（配置形态与兼容矩阵）

```toml
# 提供商（内置 slug 与自定义同构；slug 即内置 key：deepseek / anthropic / ...）
[providers.acme-gateway]
label    = "Acme 网关"
base_url = "https://gateway.example/v1"
protocol = "openai"            # openai | anthropic（真源 model_state.PROTOCOLS）
models   = ["acme-large"]      # 该 provider 的模型目录（字符串数组）
api_key  = ""                  # 真值在 secrets.toml

[model_keys."acme-large"]       # 模型级 key，优先级高于 provider 级
api_key  = ""                   # 真值在 secrets.toml
base_url = "https://..."
label    = "Acme Large"

[models.custom.<alias>]         # 兼容层：老的自定义模型（迁移后只读）
name = "显示名"
id   = "acme-large"
provider = "acme-gateway"

[model_meta]                    # 当前模型（"当前"的唯一真源）
provider = "deepseek"
id       = "deepseek-v4-pro"
name     = "DeepSeek-V4-Pro"
```

**兼容矩阵（都还能读，别删）**

| 老形态 | 位置 | 现状 |
|---|---|---|
| `[openai] model/base_url/api_key`、`[ollama] …` | config.toml | 仍同步写（老路径立刻生效）；`provider` 决定用哪段 |
| `[model_keys.<键>]`，键**可能是 id 也可能是显示名** | secrets.toml | `model_state` 两种都认（先 id 后名字） |
| `[models.custom]` | config.toml | 仍在读；新代码写 `providers.<slug>.models` |
| `[providers.<slug>]` 里没有 `models` | config.toml | 回退到内置目录 `models_catalog.all_models(slug)` |

**容错纪律**（`model_state` 里已实现，别在别处重写）：`providers` 是字符串、
`model_keys` 是列表、`models.custom == "[]"`、`model_meta == "{}"` 一律当"空"处理，**不抛异常**。

---

## 3. 判定规则（唯一入口 `model_state`）

### 3.1 key 从哪来（优先级固定，别再各写一份）

```
1. [model_keys.<模型id 或 显示名>].api_key      → source="model_key"
2. [providers.<slug>].api_key                  → source="provider_key"
3. 环境变量 <SLUG>_API_KEY（未登记厂商 → XLLY_<SLUG>_API_KEY） → source="env"
4. 都没有                                       → 不可用，why="no_key_env"
```

环境变量名表在 `model_state.ENV_NAMES`（`openai→OPENAI_API_KEY`、`bedrock→AWS_BEARER_TOKEN_BEDROCK`…）。
`server/routes_web.py` 与前端都从它转出，**不要新增第二张表**。

### 3.2 原因文案

`model_state.WHY_TEXT` 是唯一文案表，`why_text(why, env=...)` 出人话：
`已配置密钥` / `使用环境变量 X` / `未配置密钥，环境变量 X 也未设置`。

### 3.3 列表可见性（TUI 选择器与 Web 目录共用同一套语义）

- **永远列出**：当前模型、可用模型、用户在 `providers.*.models` 声明过的、`[models.custom]` 里的；
- **折叠**：只有"纯内置目录 + 不可用"的模型折叠成一行统计（`另有 N 个内置模型未配置密钥`），
  可点开去配 key —— **不许无提示地藏起来**（用户会以为"模型丢了"）；
- 服务端 `/v1/models` 载荷**补充可见性**（远端才有的模型也列），但**状态以本地配置为准**。

> 反面教材：2026-10-28 之前的选择器"只要没 key 就不列"，直接造成用户报
> 「我明明加了两个模型，怎么只剩一个」。

---

## 4. HTTP 接口契约（`server/routes_web.py` + `server/app.py`）

网关：`/api/<x>` → `/v1/<x>`（`gateway/internal/server/server.go`，通用反代，新增接口**不用改 Go**）。

### 4.1 `GET /v1/models` → `models_catalog_api()`

模型选择器的权威目录：`{providers:[{key,label,models:[{id,name,context_window,max_output_tokens,vision,source}]}], current:{name,provider}}`。
`current.name` 是**显示名**（`openai.model` 存的就是它）；name→id 转换在 `config.to_api_model()`。

### 4.2 `GET /v1/web/providers` → `providers_api()`

```json
{"protocols": {"openai": "OpenAI Chat Completions", "anthropic": "Anthropic Messages"},
 "providers": [{"key","label","base_url","protocol","key_hint","docs",
                "env_key","env_base","env_key_present","env_base_present",
                "has_key","is_custom","models":[...]}]}
```

纪律：**密钥绝不回传**，只给 `has_key` 布尔。`*_present` 是服务端进程环境变量是否就绪。

### 4.3 `POST /v1/web/providers/create` → `provider_create(payload)`

入参 `{id|slug, name, base_url, protocol, key?}`；写 `[providers.<slug>]`。
校验（全部返回 `{ok:false, error:人话}`）：

| 字段 | 规则 |
|---|---|
| `id` | `^[a-z][a-z0-9_-]{0,31}$`（要做 TOML 段名，必须是 slug） |
| `base_url` | 必填，`http://` 或 `https://` 开头 |
| `protocol` | 必须在 `model_state.PROTOCOLS` 里 |
| `key` | 过 `model_keys.validate_key()`（形状闸，见 §6） |

### 4.4 `POST /v1/web/models/fetch` → `models_fetch(payload)`

入参 `{base_url, key?, protocol?}`；**stdlib urllib** 拉 `GET {base_url}/models`（**不引 requests**，守零依赖）。
返回 `{ok, models:[{id,name}], count}` 或 `{ok:false, error}`。带 key 时同样过形状闸。

### 4.5 `POST /v1/web/models/add` → `models_add(payload)`

入参 `{id, name?, provider?, base_url?, key?}`；把目录外模型登记进 `[models.custom]`，
带 key 则同时写 `[model_keys]`。ID 不许含空白、长度 ≤120。

### 4.6 `POST /v1/web/config/set` → `_apply_updates()`

所有单键写入的公共落点（TUI 与 WebUI 都走它）。两道防线：

1. **结构保护**：值本来是表/表数组却被标量覆盖 → 拒绝，原因进 `rejected`；
   字符串若是 `{...}`/`[...]` 形态先 `coerce_structured` 还原；
2. **凭据形状闸**：键名以 `api_key` 结尾时，长度 >200 或含空白/换行/非 ASCII → 拒绝。

被拒的键不会静默吞掉：响应带 `{"ok": true, "rejected": [...], "error": "path：原因; …"}`。

---

## 5. 界面结构

### 5.1 SaaS WebUI

`ModelsView.vue` →「接入」卡片：厂商下拉（内置 + 自定义标「自定义」）、状态行
（已配置密钥 / 使用环境变量 X / 未配置）、**＋ 添加提供商** → `ProviderDialog.vue`：

- **页签一「第三方模型提供商」**：提供商下拉 → API 密钥（占位符 `留空使用环境认证（<env>）`）
  → 未检测到环境变量的黄字告警 → 「自定义设置」折叠覆盖 API 地址（附地址环境变量名）
  → 模型目录（获取可用模型 / ＋添加模型 / 空态文案）→ 取消 / 保存；
- **页签二「自定义模型 API」**：Provider ID / 显示名称 / API 地址 / API 协议 / API 密钥
  → 模型目录 → 取消 / 创建提供商。

构建：`cd xlly-saas/web && node ./node_modules/vite/bin/vite.js build`（产物直接写
`gateway/public/`，刷新页面即生效；`vue-tsc --noEmit` 做类型检查）。
**注意**：仓库外 `xlly-saas` 工程的 `web/node_modules` 是残缺副本（缺 vite/dist 与 vue-tsc），
本地构建请在 portable 仓做，或在 dev 仓先 `npm install`。

### 5.2 TUI

- **选择器**（`Ctrl+X M` / `_open_models`）：消费 `model_state.all_models()`；
  条目 `_model`=显示名（切换时写 `openai.model`）、`_mid`=id、`_need_key`=不可用；
  动作行：`＋ 添加自定义模型`（`_model_add`）、`＋ 给模型配 API Key`（`_model_keys`）、
  折叠统计行（同样指向 `_model_keys`）。
- **设置中心「模型与出口」组**（`model_group_items`）：当前仍是「模型名 / Base URL / API Key /
  接口协议 / 自定义模型 / 切换模型 / 所有模型配 key / 预设 / 人格 / 思考档位 / 温度…」的平铺形态
  —— **P1 会把它拆成 3 个入口**，见设计稿。
- **添加模型向导**（`_build_model_form`）：提供商 → 显示名称 → 模型 ID → 接口地址 → API Key
  → 获取可用模型 → 保存并设为当前。字段级编辑走 `_model_field_open`（key 用 `mask`）。

---

## 6. 凭据纪律（血泪换来的，别破）

1. **key 只进 `secrets.toml`**：`config_loader.save()` 会把 `providers.*.api_key` /
   `model_keys.*.api_key` / `openai.api_key` 搬走，config.toml 里留空串。
2. **写盘前过形状闸**：`model_keys.validate_key()` —— 空串（清空）放行；含空白/换行/控制字符、
   非 ASCII、或长度 >200 一律拒绝。三道闸：`save_key()` 首行、`config_loader.set_value()`、
   `routes_web._apply_updates()`。
   > 事故：用户的 DeepSeek key 曾被一整段 1883 字聊天文本覆盖（三个凭据槽同写），全程 401。
3. **一次调用写三处**：`model_keys.activate_with_key()` 会同时写 `[model_keys.<id>]`、
   `[providers.<provider>]`、legacy `[openai]` —— 所以上面那道形状闸必须先行。
4. **回显打码**：界面只显示 `sk-d8a...fca5` 这种前后各留几位的形态；接口只回 `has_key`。

---

## 7. 扩展指南

### 7.1 新增一个内置厂商

1. `models_catalog.py`：`PROVIDER_INFO`（label / base_url / key_hint / docs）+
   `_MODELS[<key>]`（模型清单，`_m()` 简写）。
2. `model_state.ENV_NAMES`：加 `(KEY_ENV, BASE_ENV)`；不加会自动派生 `XLLY_<SLUG>_API_KEY`。
3. 前端兜底目录 `xlly-saas/web/src/data/model-catalog.ts`（可用 `scripts/gen_ai_docs.py` 之外的导出脚本，
   或手抄；接口可用时它只是兜底）。
4. 跑 `tests/models_catalog_once_test.py` / `tests/model_state_test.py`。

### 7.2 新增一种 API 协议（例如 `responses`）

1. `model_state.PROTOCOLS` 加 `"responses": "…"`（后端与前端都从它取，前端 `protocols` 字段动态渲染）；
2. 请求构造处（`llm/` 层）按 protocol 分支；
3. `models_fetch` 里若协议需要不同路径/头部，按 protocol 分支；
4. 补 `web_providers_test` 的协议白名单用例。

### 7.3 新增一个 Web 接口（照 4.x 的规矩）

`routes_web.py` 写实现 → `app.py` 的 GET/POST 两张表各注册一行 → 前端 `api.get/post('/web/...')`
→ 补 `tests/web_providers_test.py` 风格的零依赖套件 → 挂进 `tests/run_quick.py`。
错误一律 `{ok:false, error:人话}`；**不要**抛异常给 HTTP 层。

---

## 8. 测试与验收

| 套件 | 守住什么 |
|---|---|
| `tests/model_state_test.py` | 三档密钥来源 × 当前/内置/自定义、显示名兼容、坏结构容错、`set_provider_models` |
| `tests/model_key_store_test.py` | key 落 secrets、按模型存取、**折叠规则**（声明过的必须可见）、下拉不藏自定义模型 |
| `tests/model_add_page_test.py` | 添加模型独立页、配 key 即切模型、空配置快照不缓存 |
| `tests/models_catalog_once_test.py` | 自定义模型只算一次（性能回归） |
| `tests/web_providers_test.py` | 厂商清单字段、密钥不回传、slug/地址/协议/形状闸、拉模型坏输入不崩、登记模型可查 |
| `tests/config_write_guard_test.py` | 字符串化表自愈、结构拒绝、`as_list`、key 形状闸、加模型不吃掉旧条目 |
| `tests/tui_app_test.py` | T13 模型对话框（载荷 + 切换）、T43 收藏与 F2 |
| `tests/settings_not_hollow_test.py` | 模型段路径跟随 provider（ollama 下改 `openai.*` 无效） |
| `tests/tui_dialog_contract_test.py` | 对话框 kind 契约（新增页面 kind 必须同步这里） |

跑法（仓库根）：

```bash
python tests/model_state_test.py            # 单跑
python tests/run_quick.py --strict          # 全量（含新增套件）
```

**新增守卫的规矩**：行为变了就**改测试的断言并在注释里写清"为什么变"**（别把旧行为当真理），
然后把套件挂进 `run_quick`。

---

## 9. 排错手册（按症状）

| 症状 | 先查什么 | 常见根因 / 修法 |
|---|---|---|
| **"我的模型没了 / 只剩一个"** | `python -c "from xlly_harness import config_loader as C, model_state as MS; print([(g['slug'], [m['id'] for m in g['models']]) for g in MS.groups(C.load())])"` | ①`models.custom`/`providers.*` 被写成字符串 → `normalize_structured` 自愈，看 `LOG`；②旧选择器把"没 key"和"不存在"混在一起（已修）；③`save_custom` 在容器坏掉时吞旧条目（已修） |
| **"配了 key 还说没配置"** | `MS.model_usable(cfg, slug, id, name)` 的 `source` | ①key 存在 `[model_keys]` 但键是显示名（已兼容）；②key 存在别的 provider 段下；③选中的是内置目录条目、key 在 `[openai]` → 落到 provider 级 |
| **"key 被顶掉 / 变成一段中文"** | `grep -c . data/secrets.toml`、看 `api_key` 长度 | 粘错了一段文本进 Key 框（现在会被形状闸拒绝）；从 `data/secrets.toml.bak-*` 或别处恢复，再回填 |
| **"配置写成字符串了"** | `grep -n '= "{' data/config.toml` | 历史写入路径把 dict `str()` 了；`config_loader.load()` 会自愈，`save()` 后自动落成真表 |
| **"设置里改了没反应"** | 该键属于哪个 provider 段 | `[openai]`/`[ollama]`/`[providers.*]` 三套并存，写错段就"改了白改"；`settings_not_hollow_test` 守这条 |
| **TUI 里看不到刚加的模型** | 该模型是否在 `providers.<slug>.models` 或 `[models.custom]` | 只在服务端 `/v1/models` 里、本地没落盘 → 用选择器里的 `＋ 添加自定义模型` 登记 |

---

## 10. 已知边界（未完成，别当成 bug 修错方向）

1. **TUI 设置页尚未拆成 3 个入口**（P1）：现在仍是 `model_group_items` 的平铺形态。
2. **没有"每个 provider 独立目录表"的编辑界面**（P3）：目前只能通过 API/向导写 `providers.*.models`。
3. **没有删除 provider / 删除模型目录项**的入口。
4. `[models.custom]` 仍是兼容读；迁移脚本（P4）与"只读一个版本后废弃"尚未落地。
5. WebUI 的「添加模型」写的是全局 `[models.custom]`，还不是 per-provider 目录。
6. 环境变量检测看**服务端进程**的环境；用户在别的 shell 里 export 不会生效。

---

## 11. 变更记录（本子系统）

| 日期 | 变更 | 文档 |
|---|---|---|
| 2026-10-28 | 模型设置重构（WebUI 两页签 + 4 个接口） | `CHANGELOG.md` 第七轮 / 设计稿 |
| 2026-10-28 | key 形状闸（三道）+ 事故数据恢复 | `CHANGELOG.md` 第六轮 |
| 2026-10-28 | `[agents.peers]` 表形态、目标账本 token 少算 | `CHANGELOG.md` 第四轮 |
| 2026-10-28 | 配置结构保护（表被写成字符串）与自愈 | `CHANGELOG.md` 第三轮 |
| 2026-10-28 | TUI 模型选择 P0：判定收敛到 `model_state` | `CHANGELOG.md` 第八轮 / 设计稿 |
