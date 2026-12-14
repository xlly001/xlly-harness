"""Generate data/model_catalog_online.json from verified online research.

Why a data file instead of more Python literals:
  model line-ups change constantly. Keeping the researched catalog as DATA
  means refreshing it is replacing one JSON file - no code edit, no risk of
  breaking the parser.

Provenance rules applied here:
  * verified=True  ONLY when the entry came from the vendor's own docs/API page.
  * Entries seen only through a third party (OpenRouter / Azure Foundry) are
    verified=False and say so in the note, because the vendor page was
    unreachable at research time.
  * ctx stays 0 when the official page did not state it - never guess.

Xiaomi MiMo numbers were re-checked first-hand against
https://mimo.mi.com/static/docs/quick-start/summary/model.md which states
"Context Window: 1M / Maximum Output: 128K" and Full-modal Understanding.
"""
import json
import os

OUT = (r"D:\Downloads\xlly-diag\src\xlly-harness\xlly_harness\data"
       r"\model_catalog_online.json")

# research_time is the date this snapshot was gathered.
DATA = {
    "_meta": {
        "note": "联网核对得到的模型目录快照。厂商出新模型后可直接替换本文件，"
                "不需要改代码。verified=true 表示来自厂商官方文档/接口页；"
                "false 表示只能从第三方目录（OpenRouter/Azure Foundry）核对，"
                "上线前建议再用官方 /v1/models 复核。",
        "researched_at": "2026-09-30",
        "ctx_zero_means": "官方页面没有给出上下文长度，没有猜测",
    },
    "providers": {
        "deepseek": {
            "label": "DeepSeek 官方",
            "models": [
                {"id": "deepseek-v4-pro", "name": "DeepSeek-V4-Pro",
                 "ctx": 1000000, "out": 131072, "vision": False,
                 "verified": True, "note": "现役旗舰；支持思考/非思考与工具调用；不支持图片"},
                {"id": "deepseek-flash", "name": "DeepSeek-V4.1-Flash",
                 "ctx": 1000000, "out": 131072, "vision": True,
                 "verified": True, "note": "便宜快速档，支持视觉；旧名 deepseek-v4-flash 已退役但仍被接受"},
            ],
        },
        "moonshot": {
            "label": "Moonshot / Kimi",
            "models": [
                {"id": "kimi-k3", "name": "Kimi K3", "ctx": 1000000,
                 "vision": True, "verified": True,
                 "note": "现役旗舰，原生视觉，面向 Agent/软件工程"},
                {"id": "kimi-k2.7-code", "name": "Kimi K2.7 Code",
                 "ctx": 262144, "vision": False, "verified": True,
                 "note": "Coding 专用，长上下文指令遵循更好"},
                {"id": "kimi-k2.7-code-highspeed", "name": "Kimi K2.7 Code 高速版",
                 "ctx": 262144, "vision": False, "verified": True,
                 "note": "约 180 tok/s"},
                {"id": "kimi-k2.6", "name": "Kimi K2.6", "ctx": 262144,
                 "vision": True, "verified": True,
                 "note": "视觉+文本，思考/非思考"},
            ],
        },
        "zhipu": {
            "label": "智谱 GLM",
            "models": [
                {"id": "glm-5.3", "name": "GLM-5.3", "ctx": 1000000,
                 "vision": False, "verified": True,
                 "note": "旗舰，仅文本；思考始终开启，传 disabled 会报错"},
                {"id": "glm-5.3-flash", "name": "GLM-5.3-Flash",
                 "ctx": 1000000, "vision": True, "verified": True,
                 "note": "原生多模态（视频/图像/文本/文件），低成本档"},
                {"id": "glm-5.3-flashx", "name": "GLM-5.3-FlashX",
                 "ctx": 1000000, "vision": True, "verified": True,
                 "note": "Flash 高速版，约 200 tok/s"},
                {"id": "glm-5.2", "name": "GLM-5.2", "ctx": 1000000,
                 "vision": False, "verified": True,
                 "note": "上一代旗舰，长程任务与 Coding"},
            ],
        },
        "qwen": {
            "label": "阿里通义千问",
            "models": [
                {"id": "qwen3.8-max", "name": "Qwen3.8-Max", "ctx": 1000000,
                 "vision": True, "verified": True,
                 "note": "旗舰，最强推理/编程；支持思考、Function Calling、结构化输出"},
                {"id": "qwen3.8-flash", "name": "Qwen3.8-Flash",
                 "ctx": 1000000, "vision": False, "verified": True,
                 "note": "轻量低成本，效果接近旗舰，完整工具支持"},
                {"id": "qwen3.7-plus", "name": "Qwen3.7-Plus", "ctx": 1000000,
                 "vision": False, "verified": True,
                 "note": "官方推荐做 Agent/编程的均衡档"},
                {"id": "qwen3.7-flash", "name": "Qwen3.7-Flash",
                 "ctx": 1000000, "vision": False, "verified": True,
                 "note": "上一代轻量档，1M 上下文"},
            ],
        },
        "openai": {
            "label": "OpenAI",
            "models": [
                {"id": "gpt-6.1-sol", "name": "GPT-6.1 Sol", "ctx": 1050000,
                 "vision": True, "verified": False,
                 "note": "最新旗舰；官方站当时被 Cloudflare 拦，ID 经 Azure Foundry 目录核对"},
                {"id": "gpt-6-astra", "name": "GPT-6 Astra", "ctx": 1050000,
                 "vision": True, "verified": False,
                 "note": "GPT-6 系旗舰定位；ID 经 Azure Foundry 核对"},
                {"id": "gpt-5.5", "name": "GPT-5.5", "ctx": 1050000,
                 "vision": True, "verified": False,
                 "note": "上一代旗舰；ID 经 Azure Foundry 核对"},
                {"id": "gpt-5.4-mini", "name": "GPT-5.4 mini", "ctx": 400000,
                 "vision": True, "verified": False, "note": "便宜快速档"},
                {"id": "gpt-5.4-nano", "name": "GPT-5.4 nano", "ctx": 400000,
                 "vision": True, "verified": False, "note": "最便宜档"},
            ],
        },
        "anthropic": {
            "label": "Anthropic Claude",
            "models": [
                {"id": "claude-sonnet-5-5", "name": "Claude Sonnet 5.5",
                 "ctx": 1000000, "vision": True, "verified": False,
                 "note": "最新 Sonnet，比 Sonnet 5 快约 30%；ID 经 Azure 的 Anthropic 目录核对"},
                {"id": "claude-opus-5-5", "name": "Claude Opus 5.5",
                 "ctx": 1000000, "vision": True, "verified": False,
                 "note": "能力接近 Fable 5.1，成本更低"},
                {"id": "claude-fable-5-1", "name": "Claude Fable 5.1",
                 "ctx": 1000000, "vision": True, "verified": False,
                 "note": "最强编码/知识工作档"},
                {"id": "claude-sonnet-5", "name": "Claude Sonnet 5",
                 "ctx": 1000000, "vision": True, "verified": False,
                 "note": "上一代 Sonnet，仍在售"},
                {"id": "claude-haiku-4-5", "name": "Claude Haiku 4.5",
                 "ctx": 200000, "vision": True, "verified": False,
                 "note": "最便宜快速档"},
            ],
        },
        "gemini": {
            "label": "Google Gemini",
            "models": [
                {"id": "gemini-3.8-flash", "name": "Gemini 3.8 Flash",
                 "ctx": 1048576, "vision": True, "verified": False,
                 "note": "ID 经 OpenRouter 交叉核对；官方站当时不可达，Pro 档未能确认"},
            ],
        },
        "xai": {
            "label": "xAI Grok",
            "models": [
                {"id": "grok-4-fast", "name": "Grok 4 Fast", "ctx": 2000000,
                 "vision": True, "verified": False,
                 "note": "2M 上下文；ID 经 OpenRouter 核对（官方站当时不可达）"},
            ],
        },
        "openrouter": {
            "label": "OpenRouter 聚合",
            "models": [
                {"id": "openai/gpt-6.1-sol", "name": "OpenAI: GPT-6.1 Sol",
                 "ctx": 1050000, "vision": True, "verified": True,
                 "note": "旗舰；支持 tools/结构化输出"},
                {"id": "anthropic/claude-sonnet-5.5",
                 "name": "Anthropic: Claude Sonnet 5.5", "ctx": 1000000,
                 "vision": True, "verified": True, "note": "最新 Sonnet"},
                {"id": "anthropic/claude-fable-5.1",
                 "name": "Anthropic: Claude Fable 5.1", "ctx": 1000000,
                 "vision": True, "verified": True, "note": "编码/知识工作最强档"},
                {"id": "google/gemini-3.8-flash",
                 "name": "Google: Gemini 3.8 Flash", "ctx": 1048576,
                 "vision": True, "verified": True, "note": "多模态输入"},
                {"id": "qwen/qwen3.8-max-0902",
                 "name": "Qwen: Qwen3.8 Max (0902)", "ctx": 1000000,
                 "vision": True, "verified": True, "note": "文/图/视频输入与工具调用"},
                {"id": "moonshotai/kimi-k3", "name": "MoonshotAI: Kimi K3",
                 "ctx": 1048576, "vision": True, "verified": True,
                 "note": "1M 上下文多模态推理"},
                {"id": "z-ai/glm-5.3-prime", "name": "Z.ai: GLM 5.3 Prime",
                 "ctx": 1000000, "vision": False, "verified": True,
                 "note": "GLM-5.3 高速变体，仅文本"},
                {"id": "deepseek/deepseek-chat", "name": "DeepSeek: DeepSeek V3",
                 "ctx": 128000, "vision": False, "verified": True,
                 "note": "⚠ 该 slug 目前仍指向较旧的 V3；上生产前用 /v1/models 复核"},
            ],
        },
        "siliconflow": {
            "label": "硅基流动",
            "models": [
                {"id": "zai-org/GLM-5.1", "name": "GLM-5.1 (zai-org)",
                 "ctx": 0, "vision": False, "verified": True,
                 "note": "官方更新公告确认在售；文档未给上下文长度，故留 0"},
                {"id": "moonshotai/Kimi-K2.6", "name": "Kimi K2.6 (moonshotai)",
                 "ctx": 0, "vision": False, "verified": True,
                 "note": "官方更新公告确认在售；上下文见模型广场"},
                {"id": "deepseek-ai/DeepSeek-R1", "name": "DeepSeek-R1",
                 "ctx": 163840, "vision": False, "verified": True,
                 "note": "推理模型，最长思维链 65536"},
            ],
        },
        "xiaomi": {
            "label": "小米 MiMo",
            "models": [
                {"id": "mimo-v2.6-pro", "name": "MiMo V2.6 Pro",
                 "ctx": 1000000, "out": 131072, "vision": True,
                 "verified": True,
                 "note": "旗舰；全模态理解/深度思考/Function Call/结构化输出/联网搜索；思考模式忽略自定义 temperature"},
                {"id": "mimo-v2.6-flash", "name": "MiMo V2.6 Flash",
                 "ctx": 1000000, "out": 131072, "vision": True,
                 "verified": True,
                 "note": "高频办公档；思考模式忽略自定义 temperature"},
                {"id": "mimo-v2.6-pro-ultraspeed",
                 "name": "MiMo V2.6 Pro UltraSpeed", "ctx": 1000000,
                 "out": 131072, "vision": True, "verified": True,
                 "note": "低延迟实时场景；限流为定制服务"},
                {"id": "mimo-v2.5-pro", "name": "MiMo V2.5 Pro",
                 "ctx": 1000000, "out": 131072, "vision": True,
                 "verified": True,
                 "note": "即将下线：2026-10-21 10:00（北京时间），请迁移到 V2.6"},
                {"id": "mimo-v2.5", "name": "MiMo V2.5", "ctx": 1000000,
                 "out": 131072, "vision": True, "verified": True,
                 "note": "即将下线：2026-10-21 10:00（北京时间）"},
            ],
        },
    },
    "new_providers": {
        "minimax": {
            "label": "MiniMax",
            "base_url": "https://api.minimax.io/v1",
            "key_hint": "platform.minimax.io 控制台创建 API Key",
            "docs": "https://platform.minimax.io/docs/api-reference/text-openai-api",
            "models": [
                {"id": "MiniMax-M3", "name": "MiniMax M3", "ctx": 1000000,
                 "vision": True, "verified": True,
                 "note": "旗舰多模态编码；支持文本/图像/视频输入与工具调用"},
                {"id": "MiniMax-M3.1-Flash-Preview",
                 "name": "MiniMax M3.1 Flash Preview", "ctx": 1000000,
                 "vision": True, "verified": True,
                 "note": "思考深度可调，thinking 不可禁用；仅 Token Plan 渠道"},
                {"id": "MiniMax-M2.7", "name": "MiniMax M2.7", "ctx": 204800,
                 "vision": False, "verified": True,
                 "note": "上一代旗舰编码，思考不可关闭"},
                {"id": "MiniMax-M2.7-highspeed",
                 "name": "MiniMax M2.7 Highspeed", "ctx": 204800,
                 "vision": False, "verified": True, "note": "同性能高速版"},
            ],
        },
        "baichuan": {
            "label": "百川智能",
            "base_url": "https://api.baichuan-ai.com/v1",
            "key_hint": "platform.baichuan-ai.com 申请后创建密钥",
            "docs": "https://platform.baichuan-ai.com/prices",
            "verified_base_url": False,
            "models": [
                {"id": "Baichuan4-Turbo", "name": "Baichuan4-Turbo",
                 "ctx": 32768, "vision": False, "verified": True,
                 "note": "通用档"},
                {"id": "Baichuan4-Air", "name": "Baichuan4-Air",
                 "ctx": 32768, "vision": False, "verified": True,
                 "note": "最便宜通用档"},
                {"id": "Baichuan-M3-Plus", "name": "Baichuan M3 Plus",
                 "ctx": 32768, "vision": False, "verified": True,
                 "note": "医疗增强档；调用会触发医疗搜索并单独计费"},
                {"id": "Baichuan-M3", "name": "Baichuan M3", "ctx": 32768,
                 "vision": False, "verified": True, "note": "医疗大模型"},
            ],
        },
    },
    "not_included": {
        "groq": "官方模型页与 api.groq.com 当时均返回 403，无法核对，故不收录",
        "mistral": "官方文档站全部 fetch 失败，只有第三方信息，故不收录",
    },
}

os.makedirs(os.path.dirname(OUT), exist_ok=True)
with open(OUT, "w", encoding="utf-8", newline="\n") as f:
    json.dump(DATA, f, ensure_ascii=False, indent=1)
    f.write("\n")

n_models = sum(len(v["models"]) for v in DATA["providers"].values())
n_new = sum(len(v["models"]) for v in DATA["new_providers"].values())
print("wrote", OUT)
print("providers updated :", len(DATA["providers"]))
print("models updated    :", n_models)
print("new providers     :", len(DATA["new_providers"]),
      "with", n_new, "models")
print("size              :", os.path.getsize(OUT), "bytes")
