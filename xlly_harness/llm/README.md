# `xlly_harness/llm` —— 模型客户端：流式补全、重试/故障转移、用量记账、embedding

> 人工维护：2026-10-20（sec-auditor）；自动骨架由 Lead 生成后人工校准。

## 职责

唯一「出网调模型」的地方：`stream_completion` 是主出口，`simple_chat`/`vision_chat` 是旁路；
重试/换 provider、错误分类、用量/费用记账都在这里。**不负责** prompt 组装（`agent/prompt.py`）、
上下文裁剪（`agent/compact.py`）、provider 凭据存储（`config_loader.py`）。

## 关键文件

| 文件 | 行数 | 作用 |
|---|---|---|
| `client.py` | 924 | 流式补全主实现：`stream_completion(:550)`、`simple_chat(:830)`、重试/链切换/usage |
| `embeddings.py` | 153 | 向量化：有远端 key 走远端，否则 `_hash_embed` 本地兜底；缓存 `embed_cache.json` |
| `local_fallback.py` | 72 | 主 API 连续失败时自动切 Ollama（`auto_fallback`） |
| `provider.py` | 12 | Provider 兼容层空壳（urllib 版不需要独立 provider 类） |
| `ollama_provider.py` | 9 | Ollama provider 空壳（直接走 `base_url`） |

## 入口与数据流

- 主循环：`agent/loop.py` → `stream_completion(messages, on_delta=...)` → 流式返回 + `state.track_usage`。
- 端点/链：`_endpoint()`（`client.py:347`）→ `_chain()`（`client.py:368`，读 `providers/chain.py`）→
  `_post_json`/`_post_once`（`client.py:235/289`）。
- 错误：`is_transient_error`（`client.py:51`）+ `_wait_plan`（`:129`）决定退避/换端点。

## 依赖方向（实测 import）

- 被谁 import：`agent/loop.py`、`agent/compact.py`、`agents/orchestrator.py`、`ckg/build.py`、`ckg/query.py`、
  `cli/*`、`config.py`、`events/nlp.py`、`health.py`、`memory/rag.py` 等 12+ 处。
- 本目录 import：`config`、`state`、`ui`、`quiet`、`providers`（`providers` 只被本目录 import，反向不存在）。

## 相关测试

`tests/llm_retry_test.py`、`tests/ckg_offline_test.py`（离线证明不偷跑）、`tests/cost_digest_test.py`、
`tests/failure_loop_e2e_test.py`、`tests/behavior_test.py`。

## 坑 / 注意事项

- **重试/瞬态判定是唯一事实源**（`client.py:20-38`，含 Windows WSA 错误码）；在别处再写一套
  `except: retry` 会和这里冲突。改重试会让所有架构（react/plan/debate…）一起变。
- 两个空壳文件（`provider.py`/`ollama_provider.py`）是历史兼容，不要往里加实现；真正逻辑在 `client.py`。
- `embeddings.CACHE_FILE` 直接取 `config.ROOT_DIR/embed_cache.json`（`embeddings.py:8`）：切数据根
  （`XLLY_DATA`）等于换缓存，别把「向量检索变差」误判成模型问题。
- `local_fallback` 会在连续失败后**自动换成本地模型**（`local_fallback.py:1-8`），排查「回答风格突变/
  变慢」先看这里和 `[ollama]` 配置。
- 日志/异常默认走 `quiet.note`（默认静默），网络错误现场要 `XLLY_DEBUG=1` 才看得到。

## 维护提示

改模型调用后至少跑 `llm_retry_test.py` + `ckg_offline_test.py`（后者会断言「不联网时零外传」）；
用量/费用口径改完跑 `scripts/xlly_cost_digest.py` 与 `scripts/xlly_history_report.py` 核对；
零第三方依赖是硬约束（`pyproject.toml` dependencies 为空）。
