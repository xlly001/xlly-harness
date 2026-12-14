# `xlly_harness/providers` —— 模型厂商配置：故障转移链构建（活的链缓存在 llm/client.py）

> 人工维护：2026-10-20（sec-auditor）；自动骨架由 Lead 生成后人工校准。

## 职责

读 `cfg.providers.*` 构造「可用端点有序列表」：`chain` 显式顺序、`[providers.<厂商>]` 凭据表、
`providers.custom` 自定义端点。**边界**：只做配置解析/排序，不发请求；真正的链缓存与调用在
`llm/client.py` 的 `_chain()`/`reload_chain()`。

## 关键文件

| 文件 | 行数 | 作用 |
|---|---|---|
| `chain.py` | 154 | `build_chain(cfg)` / `FailoverChain`：厂商表、凭据表、custom、顺序/能力过滤 |
| `failover.py` | 37 | **已退役的第二份链缓存**（自述零导入、少一道 base_url 过滤） |
| `__init__.py` | 1 | 包标记 |

## 入口与数据流

- 唯一调用方：`llm/client.py` 的 `_chain()`（`llm/client.py:368`）与 `reload_chain()`（`:394`）；
  `config.apply()` 后会重建链。
- 配置形态（`chain.py:15-60`）：
  - `[providers] chain = ["deepseek", "xiaomi"]` → 顺序；
  - `[providers.deepseek] base_url/api_key/model` → 按厂商凭据表；
  - `[providers.custom.x]` 或 `providers.custom = [{...}]` → 自定义端点（两种形态都支持）。

## 依赖方向（实测 import）

- 被谁 import：仅 `llm/client.py`（`providers` 在 `llm` 的下游，反向不 import）。
- 本目录 import：`logger`、`config`（`failover.py` 用）；`chain.py` 本身不 import `llm`。

## 相关测试

`tests/goal_provider_usage_test.py`（用量/provider 口径）、`tests/models_catalog_once_test.py`；
间接：`tests/behavior_test.py`、`tests/tui_app_test.py`。

## 坑 / 注意事项

- **`failover.py` 已退役**：文件头 `failover.py:3-13` 明确「全仓零导入、比活的那份少一道 `base_url`
  过滤、配置没加载好时会造出空 base_url 链」，并叮嘱「不要再接回调用链」。改链缓存改
  `llm/client.py`，别改这里。
- `[providers]` 这一段**同时**是 config_loader 的「按厂商凭据库」（`config_loader.py:73-137`
  `PROVIDER_CREDS_SECTION="providers"`）——改它等于改密钥存放位置，注意脱敏/落盘路径
  （`config_loader.py:76-79, 1400+`）。
- `chain` 里引用未登记的 provider 会被跳过（`chain.py` 注释记录过真实坑）；排障看 `logger` 输出。
- 这里只产配置，不校验 key 是否有效；「链里第一个不可用」要靠 `llm` 的重试/切换兜。

## 维护提示

新增厂商：优先用 `[providers.<name>]` 凭据表 + `chain` 引用，不必改代码；确实要特殊逻辑才改
`chain.py` 并补 `llm_retry_test.py`；改完跑 `python tests/run_quick.py`；不要新增依赖。
