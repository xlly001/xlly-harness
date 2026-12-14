"""模型目录（Model Catalog）—— 厂商 + 模型两级，填 key 就能用。

【为什么有这个东西】
主人 2026-09-29 的要求，三条：
  1. 像市面上的开发工具那样，预置一堆模型让用户挑，用户只要填 key。
  2. 支持自定义模型（自己填名字和 id）。
  3. 模型「名字」和「id」是两码事。

所以本模块里每条模型都【分开】存两个字段：
  - id    ：真正发给接口的那个短名（如 deepseek-flash），写错就 404
  - name  ：给人看的正式名（如 DeepSeek-V4.1-Flash），写进配置和界面
两者互不推导，谁也不从谁身上算出来。

【配置里存什么】
配置的 model 字段存 name（这样 /config、状态栏、参数表显示的是同一个东西），
发请求前由 config.to_api_model() 换成 id。本模块通过 id_name_pairs()
把内置目录的 id<->name 喂给 config 的反查表，保证新加的模型也能正确转换。

【内置目录会过时】
厂商上新很快，内置清单只是「参考」。真正的真相来源是 fetch_models()：
拿用户的 key 去调 GET {base_url}/models 把真实可用列表拉回来。
内置条目里 verified=True 的是实测/官方文档核对过的（目前只有 DeepSeek）。
"""


from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass


# ══════════════════════════════════════════════
#  数据结构
# ══════════════════════════════════════════════

@dataclass
class ModelEntry:
    """一条模型。id 和 name 永远是两个独立字段，不互相推导。"""
    id: str                      # 发给接口的 id
    name: str                    # 给人看的正式名
    provider: str = ""           # 所属厂商 key
    ctx: int = 0                 # 上下文窗口 token，0=未知
    out: int = 0                 # 最大输出 token，0=未知
    vision: bool = False         # 是否支持图片输入
    source: str = "builtin"      # builtin / remote / custom
    verified: bool = False       # 是否实测或官方文档核对过
    note: str = ""
    alias: str = ""              # 自定义模型在配置里的键名

    def label(self):
        """紧凑显示：名字 (id)。"""
        if self.name and self.name != self.id:
            return f"{self.name} ({self.id})"
        return self.id


# ══════════════════════════════════════════════
#  厂商元信息
# ══════════════════════════════════════════════

PROVIDER_INFO = {
    "deepseek": {
        "label": "DeepSeek 官方",
        "base_url": "https://api.deepseek.com/v1",
        "key_hint": "sk- 开头，platform.deepseek.com 申请",
        "docs": "https://platform.deepseek.com/api_keys",
    },
    "moonshot": {
        "label": "Moonshot / Kimi",
        "base_url": "https://api.moonshot.cn/v1",
        "key_hint": "sk- 开头，platform.moonshot.cn 申请",
        "docs": "https://platform.moonshot.cn/console/api-keys",
    },
    "zhipu": {
        "label": "智谱 GLM",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "key_hint": "形如 xxxxx.xxxxx 的两段式 key",
        "docs": "https://open.bigmodel.cn/usercenter/apikeys",
    },
    # [2026-09-30] 小米 MiMo。官方文档核对：
    #   POST https://api.xiaomimimo.com/v1/chat/completions
    #   认证支持 api-key: 头 或 Authorization: Bearer —— 走标准 Bearer 即可
    #   GET /v1/models 实测可用（9 个模型）
    #   工具调用实测可用（finish_reason=tool_calls）
    #   usage 里带 prompt_tokens_details.cached_tokens，说明支持前缀缓存
    "xiaomi": {
        "label": "小米 MiMo",
        "base_url": "https://api.xiaomimimo.com/v1",
        "key_hint": "sk- 开头，platform.xiaomimimo.com 控制台申请",
        "docs": "https://mimo.mi.com/docs/zh-CN/quick-start/summary/first-api-call",
    },
    "qwen": {
        "label": "阿里通义千问",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "key_hint": "sk- 开头，bailian.console.aliyun.com 申请",
        "docs": "https://bailian.console.aliyun.com/",
    },
    "openai": {
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "key_hint": "sk-proj- 或 sk- 开头",
        "docs": "https://platform.openai.com/api-keys",
    },
    "gemini": {
        "label": "Google Gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "key_hint": "AIza 开头",
        "docs": "https://aistudio.google.com/app/apikey",
    },
    "groq": {
        "label": "Groq",
        "base_url": "https://api.groq.com/openai/v1",
        "key_hint": "gsk_ 开头",
        "docs": "https://console.groq.com/keys",
    },
    "xai": {
        "label": "xAI Grok",
        "base_url": "https://api.x.ai/v1",
        "key_hint": "xai- 开头",
        "docs": "https://console.x.ai/",
    },
    "openrouter": {
        "label": "OpenRouter 聚合",
        "base_url": "https://openrouter.ai/api/v1",
        "key_hint": "sk-or-v1- 开头，一个 key 用遍各家",
        "docs": "https://openrouter.ai/keys",
    },
    "siliconflow": {
        "label": "硅基流动",
        "base_url": "https://api.siliconflow.cn/v1",
        "key_hint": "sk- 开头",
        "docs": "https://cloud.siliconflow.cn/account/ak",
    },
    "anthropic": {
        "label": "Anthropic Claude",
        "base_url": "https://api.anthropic.com/v1",
        "key_hint": "sk-ant- 开头",
        "docs": "https://console.anthropic.com/settings/keys",
        "note": "原生协议不完全兼容 OpenAI，建议走 OpenRouter 转发",
    },
    "ollama": {
        "label": "Ollama 本地",
        "base_url": "http://127.0.0.1:11434/v1",
        "key_hint": "本地不需要 key，填 ollama 即可",
        "docs": "https://ollama.com/library",
        "note": "真·本地运行，不花 token 钱",
    },
    "custom": {
        "label": "自定义 OpenAI 兼容端点",
        "base_url": "",
        "key_hint": "任何 OpenAI 兼容服务都能接",
        "docs": "",
    },
}


def _m(provider, mid, name, ctx=0, out=0, vision=False, verified=False, note=""):
    return ModelEntry(id=mid, name=name, provider=provider, ctx=ctx, out=out,
                      vision=vision, source="builtin", verified=verified, note=note)


# ══════════════════════════════════════════════
#  内置目录
# ══════════════════════════════════════════════
# verified=True 的上过官方文档/实测；其余是参考值，用 /models fetch 核对。
# 上下文窗口写厂商公示的近似值，写不准的留 0（界面显示「未知」）。

_M = 1048576

BUILTIN = {
    # ── DeepSeek（官方文档 + GET /models 实测核对）──
    "deepseek": [
        _m("deepseek", "deepseek-flash", "DeepSeek-V4.1-Flash",
           ctx=_M, out=393216, vision=True, verified=True,
           note="官方主推，支持视觉，思考模式默认开"),
        _m("deepseek", "deepseek-v4-pro", "DeepSeek-V4-Pro",
           ctx=_M, out=393216, vision=False, verified=True,
           note="更强更贵，不支持图片"),
    ],
    # ── Moonshot / Kimi ──
    "moonshot": [
        _m("moonshot", "kimi-k2-0711-preview", "Kimi K2 (0711)", ctx=131072),
        _m("moonshot", "kimi-latest", "Kimi Latest", ctx=131072, vision=True,
           note="跟随最新版，适合图像理解"),
        _m("moonshot", "moonshot-v1-8k", "Moonshot v1 8K", ctx=8192),
        _m("moonshot", "moonshot-v1-32k", "Moonshot v1 32K", ctx=32768),
        _m("moonshot", "moonshot-v1-128k", "Moonshot v1 128K", ctx=131072),
    ],
    # ── 智谱 GLM ──
    "zhipu": [
        _m("zhipu", "glm-4.6", "GLM-4.6", ctx=200000),
        _m("zhipu", "glm-4.5", "GLM-4.5", ctx=131072),
        _m("zhipu", "glm-4-plus", "GLM-4-Plus", ctx=131072),
        _m("zhipu", "glm-4-flash", "GLM-4-Flash", ctx=131072, note="免费额度大，适合试水"),
        _m("zhipu", "glm-4v-plus", "GLM-4V-Plus", ctx=8192, vision=True),
    ],
    # ── 小米 MiMo（官方文档 + GET /models 实测核对，2026-09-30）──
    # 型号 id 来自 https://api.xiaomimimo.com/v1/models 的真实返回；
    # 官方明确要求「调用 API 时请使用全小写模型名」，这里都是小写。
    # 工具调用实测通过（finish_reason=tool_calls），可作 agent 主模型。
    #
    # 注意 ctx/out 是**估计值**，官方文档没有给出 API 侧的上下文窗口
    #（新闻只提到训练支持 1M）。所以这里一律 verified=False，
    # 让界面提示"目录为参考值"，避免把猜的数字当成已核对。
    #
    # 重要行为差异：思考模式下这几款模型**不支持自定义 temperature/top_p**，
    # 会强制用 1.0 / 0.95。也就是说配置里的 temperature 对它无效——
    # 如果你特意调低了温度，切到 MiMo 要意识到这条会被忽略。
    # 语音类（asr/tts）不是 chat 模型，不放进这个目录，避免切过去报错。
    "xiaomi": [
        _m("xiaomi", "mimo-v2.6-pro", "MiMo V2.6 Pro",
           ctx=262144, out=32768, note="旗舰；工具调用实测可用；"
           "思考模式忽略自定义 temperature"),
        _m("xiaomi", "mimo-v2.6-flash", "MiMo V2.6 Flash",
           ctx=262144, out=32768, note="快版；工具调用实测可用；"
           "思考模式忽略自定义 temperature"),
        _m("xiaomi", "mimo-v2.6-pro-ultraspeed", "MiMo V2.6 Pro UltraSpeed",
           ctx=262144, out=32768, note="最高 20 倍推理速度；"
           "思考模式忽略自定义 temperature"),
        _m("xiaomi", "mimo-v2.5-pro", "MiMo V2.5 Pro",
           ctx=131072, out=32768, note="官方标注「即将下线」，新项目建议用 V2.6"),
        _m("xiaomi", "mimo-v2.5", "MiMo V2.5",
           ctx=131072, out=32768, note="官方标注「即将下线」，新项目建议用 V2.6"),
    ],
    # ── 阿里通义 ──
    "qwen": [
        _m("qwen", "qwen3-max", "Qwen3-Max", ctx=262144),
        _m("qwen", "qwen-max", "Qwen-Max", ctx=32768),
        _m("qwen", "qwen-plus", "Qwen-Plus", ctx=131072),
        _m("qwen", "qwen-turbo", "Qwen-Turbo", ctx=1048576, note="便宜快"),
        _m("qwen", "qwen-vl-max", "Qwen-VL-Max", ctx=32768, vision=True),
    ],
    # ── OpenAI ──
    "openai": [
        _m("openai", "gpt-4.1", "GPT-4.1", ctx=1047576, vision=True),
        _m("openai", "gpt-4.1-mini", "GPT-4.1 mini", ctx=1047576, vision=True),
        _m("openai", "gpt-4o", "GPT-4o", ctx=128000, vision=True),
        _m("openai", "gpt-4o-mini", "GPT-4o mini", ctx=128000, vision=True),
        _m("openai", "o3", "o3", ctx=200000, note="推理模型，慢但强"),
        _m("openai", "o4-mini", "o4-mini", ctx=200000, note="推理模型，便宜款"),
    ],
    # ── Google Gemini ──
    "gemini": [
        _m("gemini", "gemini-2.5-pro", "Gemini 2.5 Pro", ctx=_M, vision=True),
        _m("gemini", "gemini-2.5-flash", "Gemini 2.5 Flash", ctx=_M, vision=True),
        _m("gemini", "gemini-2.0-flash", "Gemini 2.0 Flash", ctx=_M, vision=True),
    ],
    # ── Groq ──
    "groq": [
        _m("groq", "llama-3.3-70b-versatile", "Llama 3.3 70B", ctx=131072),
        _m("groq", "llama-3.1-8b-instant", "Llama 3.1 8B Instant", ctx=131072),
    ],
    # ── xAI ──
    "xai": [
        _m("xai", "grok-4", "Grok 4", ctx=262144, vision=True),
        _m("xai", "grok-3", "Grok 3", ctx=131072),
        _m("xai", "grok-3-mini", "Grok 3 Mini", ctx=131072),
        _m("xai", "grok-2-vision-latest", "Grok 2 Vision", ctx=32768, vision=True),
    ],
    # ── OpenRouter（格式是 厂商/模型）──
    # 显示名统一带 (OpenRouter) 后缀：这些模型别家也有，
    # 名字撞了会把「名字->id」反查表指错厂商，加后缀彻底分开。
    "openrouter": [
        _m("openrouter", "anthropic/claude-sonnet-4", "Claude Sonnet 4 (OpenRouter)",
           ctx=200000, vision=True),
        _m("openrouter", "openai/gpt-4o-mini", "GPT-4o mini (OpenRouter)",
           ctx=128000, vision=True),
        _m("openrouter", "google/gemini-2.5-flash", "Gemini 2.5 Flash (OpenRouter)",
           ctx=_M, vision=True),
        _m("openrouter", "deepseek/deepseek-chat", "DeepSeek Chat (OpenRouter)",
           ctx=65536),
    ],
    # ── 硅基流动（格式是 组织/模型）──
    "siliconflow": [
        _m("siliconflow", "deepseek-ai/DeepSeek-V3", "DeepSeek-V3", ctx=65536),
        _m("siliconflow", "Qwen/Qwen2.5-72B-Instruct", "Qwen2.5 72B", ctx=32768),
        _m("siliconflow", "Qwen/Qwen2.5-VL-72B-Instruct", "Qwen2.5-VL 72B",
           ctx=32768, vision=True),
    ],
    # ── Anthropic ──
    "anthropic": [
        _m("anthropic", "claude-sonnet-4-20250514", "Claude Sonnet 4", ctx=200000, vision=True),
        _m("anthropic", "claude-opus-4-20250514", "Claude Opus 4", ctx=200000, vision=True),
        _m("anthropic", "claude-3-5-haiku-20241022", "Claude 3.5 Haiku", ctx=200000),
    ],
    # ── 本地 Ollama ──
    "ollama": [
        _m("ollama", "llama3.2", "Llama 3.2", ctx=131072),
        _m("ollama", "qwen2.5", "Qwen2.5", ctx=32768),
        _m("ollama", "mistral", "Mistral", ctx=32768),
        _m("ollama", "llava", "LLaVA", ctx=4096, vision=True),
    ],
    # ── 自定义占位 ──
    "custom": [],
}


# ══════════════════════════════════════════════
#  查询
# ══════════════════════════════════════════════

def list_providers():
    """[(key, label, base_url, key_hint)]，供界面列厂商。"""
    out = []
    for k, v in PROVIDER_INFO.items():
        out.append((k, v.get("label", k), v.get("base_url", ""), v.get("key_hint", "")))
    return out


def provider_info(key):
    return PROVIDER_INFO.get(key) or PROVIDER_INFO["custom"]


# ══════════════════════════════════════════════
#  联网核对过的目录快照
# ══════════════════════════════════════════════
# 厂商出新模型很快，把核对结果放在 data/*.json 里，刷新只需替换那个文件，
# 不用改代码。文件里每条都带 verified 与 note，说明来源可信度。
_ONLINE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "data", "model_catalog_online.json")


def _load_online():
    try:
        with open(_ONLINE_PATH, "r", encoding="utf-8") as f:
            return json.load(f) or {}
    except Exception as _e:
        from .quiet import note as _qnote
        _qnote(_e, "models_catalog:load online")
        return {}


ONLINE = _load_online()
ONLINE_META = ONLINE.get("_meta") or {}


def online_models(provider):
    """该厂商在联网快照里的条目（已转成 ModelEntry）。没有则空表。

    注意要同时看 providers 和 new_providers：新增厂商的型号存在
    new_providers 里，只读 providers 会让 minimax/baichuan 显示 0 个模型。
    """
    blk = ((ONLINE.get("providers") or {}).get(provider)
           or (ONLINE.get("new_providers") or {}).get(provider) or {})
    lst = blk.get("models") or []
    out = []
    for m in lst:
        if not isinstance(m, dict) or not m.get("id"):
            continue
        out.append(_m(provider, m["id"], m.get("name") or m["id"],
                      ctx=int(m.get("ctx") or 0),
                      out=int(m.get("out") or 0),
                      vision=bool(m.get("vision")),
                      verified=bool(m.get("verified")),
                      note=m.get("note") or ""))
    return out


def online_provider_info():
    """联网快照里新增的厂商（本地 PROVIDER_INFO 没有的那些）。"""
    return {pk: v for pk, v in (ONLINE.get("new_providers") or {}).items()
            if isinstance(v, dict) and v.get("base_url")}


# 把新增厂商并进 PROVIDER_INFO，让设置菜单/keys 也能看到它们
for _pk, _info in online_provider_info().items():
    _slot = PROVIDER_INFO.setdefault(_pk, {})
    _slot.setdefault("label", _info.get("label", _pk))
    _slot.setdefault("base_url", _info.get("base_url", ""))
    _slot.setdefault("key_hint", _info.get("key_hint", ""))
    _slot.setdefault("docs", _info.get("docs", ""))
    if not _info.get("verified_base_url", True):
        _slot["note"] = (str(_slot.get("note") or "")
                         + "（base_url 来自第三方核对，未在官方页确认）").strip()
    # 让 BUILTIN 也有这些厂商的槽位，后面 online 数据会填进去
    BUILTIN.setdefault(_pk, [])


def catalog_meta():
    """目录快照的元信息，供 /models providers 之类展示来源时效。"""
    return {
        "researched_at": ONLINE_META.get("researched_at", ""),
        "note": ONLINE_META.get("note", ""),
        "not_included": ONLINE.get("not_included") or {},
    }


def fmt_ctx(ctx):
    """把上下文长度格式化成 1M / 128k / 32768。

    厂商文档里 1M 是十进制 1000000，直接 //1024 会显示成 976k，很难看。
    所以 ≥1000000 按 M 归整。放在这里做唯一实现，菜单和 /models 共用，
    避免两处各写一份又慢慢跑偏。
    """
    try:
        n = int(ctx or 0)
    except Exception:
        return "?"
    if n <= 0:
        return "?"
    if n >= 1000000:
        return f"{n / 1048576:.1f}M".replace(".0M", "M")
    if n >= 1000:
        return f"{n // 1024}k"
    return str(n)


def builtin_models(provider=None):
    """内置目录。不传 provider 返回全部（拍平成一层）。

    [2026-09-30] 联网快照优先：同一厂商若在线快照里有条目，就用它替换掉
    硬编码的那份。硬编码的模型名过时得很快（曾经还写着 gpt-4o-mini、
    claude-3-5-sonnet-20241022），在线快照是最新核对结果。
    """
    if provider:
        on = online_models(provider)
        return on if on else list(BUILTIN.get(provider, []))
    out = []
    for pk in list(BUILTIN.keys()) + [k for k in ONLINE.get("providers", {})
                                      if k not in BUILTIN]:
        out.extend(builtin_models(pk))
    return out


def _cfg():
    """延迟 import，避免 config <-> catalog 循环依赖。"""
    try:
        from . import config_loader
        return config_loader.load()
    except Exception:
        return {}


def custom_models():
    """用户自定义模型，存在 config.toml 的 [models.custom.<别名>]。"""
    cfg = _cfg()
    raw = ((cfg.get("models") or {}).get("custom") or {})
    out = []
    if not isinstance(raw, dict):
        # [2026-10-28] 兜底：历史上有过「整张表被 set_config 写成字符串」的事故
        # （`custom = "{'a': {...}}"`），此时 isinstance 判假就直接空列表，
        # 用户的自定义模型会在界面上凭空消失。这里先尝试还原成 dict 再解析。
        try:
            from .config_loader import coerce_structured
            raw = coerce_structured(raw)
        except Exception:                                    # noqa: BLE001
            raw = raw
        if not isinstance(raw, dict):
            return out
    for alias, d in raw.items():
        if not isinstance(d, dict):
            continue
        try:
            out.append(ModelEntry(
                id=str(d.get("id") or ""),
                name=str(d.get("name") or d.get("id") or alias),
                provider=str(d.get("provider") or "custom"),
                ctx=int(d.get("ctx") or 0),
                out=int(d.get("out") or 0),
                vision=bool(d.get("vision", False)),
                source="custom",
                verified=False,
                note=str(d.get("note") or ""),
                alias=alias,
            ))
        except Exception:
            continue
    return out


def all_models(provider=None, custom=None):
    """内置 + 自定义。

    [2026-10-05 性能修复] `custom` 允许调用方把已算好的自定义列表传进来。原因是
    `custom_models()` 每次都走 `_cfg()` -> `config_loader.load()`（**读盘 + 合并 0.44ms**），
    而 `/v1/models` 会为**每个厂商**各调一次 `all_models()` —— 16 个厂商实测合计 8.5ms，
    接口 P50 因此达到 12ms（响应体才 8.8KB）。传进来一次即可，语义完全一致。
    """
    out = builtin_models(provider)
    for e in (custom_models() if custom is None else custom):
        if provider and e.provider != provider:
            continue
        out.append(e)
    return out


def known_name(mid):
    """id -> 内置名字。查不到返回空串，不臆测。"""
    mid = (mid or "").strip()
    if not mid:
        return ""
    low = mid.lower()
    for e in builtin_models():
        if e.id == mid:
            return e.name
    for e in builtin_models():
        if e.id.lower() == low:
            return e.name
    for e in custom_models():
        if e.id == mid or e.id.lower() == low:
            return e.name
    return ""


# 「组织/模型」格式的聚合厂商：一个 key 转发各家模型，id 自带命名空间。
# 它们的显示名容易和直连厂商撞车（两边都有 GPT-4o mini），
# 而反查表是全局扁平的「名字 -> id」，撞车就会把名字指到别家的 id 上。
_AGGREGATOR = {"openrouter", "siliconflow"}


def default_model_for(provider):
    """挑该厂商的默认模型，返回 (model_id, vision)。

    [2026-09-30] 给设置菜单用：原来 keys.py 里硬编码了 gpt-4o-mini /
    claude-3-5-sonnet-20241022 之类的老模型，而且完全不认识
    xiaomi/zhipu/qwen 等厂商，导致菜单里选小米会填出空的 base_url。
    现在统一从这里取，厂商和型号只有一处定义。

    选择规则：优先目录里第一个"还没标注即将下线"的（目录本身按
    旗舰优先排列），都标了就用第一个。
    """
    lst = builtin_models(provider)
    if not lst:
        return "", False
    for e in lst:
        if "即将下线" not in (e.note or ""):
            return e.id, bool(e.vision)
    e = lst[0]
    return e.id, bool(e.vision)


def keys_registry():
    """给 keys.py 用的 {provider: {label, base_url, model, vision_model, note}}。

    这是厂商信息的**唯一真源**：新增厂商只改 PROVIDER_INFO 即可，
    设置菜单、key 识别、模型目录三处自动一致。
    """
    out = {}
    for pk, info in PROVIDER_INFO.items():
        mid, vis = default_model_for(pk)
        out[pk] = {
            "label": info.get("label", pk),
            "base_url": info.get("base_url", ""),
            "model": mid,
            "vision_model": mid if vis else (mid or ""),
            "note": info.get("note", ""),
        }
    # 自定义占位：不是厂商，用户自己填
    out.setdefault("custom", {
        "label": "自定义 OpenAI 兼容", "base_url": "", "model": "",
        "vision_model": "", "note": "",
    })
    return out


def id_name_pairs():
    """[(id, name)]，喂给 config.MODEL_IDS 反查表。

    这里必须做去重，因为 config 的反查表是「名字 -> id」的扁平字典，
    同一个显示名只能对应一个 id：
      - 直连厂商优先，聚合厂商排后面
      - 显示名撞车时后来的直接跳过（宁可查不到，也不指到别家的 id）
      - name == id 的条目不算撞车（本来就没有独立显示名）
    2026-09-29 实测踩过：不修的话查 "GPT-4o mini" 会拿到
    openrouter 的 openai/gpt-4o-mini，而不是官方的 gpt-4o-mini。
    """
    entries = builtin_models() + custom_models()
    ordered = ([e for e in entries if e.provider not in _AGGREGATOR]
               + [e for e in entries if e.provider in _AGGREGATOR])

    seen_ids, seen_names, out = set(), set(), []
    for e in ordered:
        if not e.id or e.id in seen_ids:
            continue
        nm = (e.name or e.id).strip()
        key = nm.lower()
        if key in seen_names and nm != e.id:
            continue                     # 显示名撞车，跳过
        seen_ids.add(e.id)
        seen_names.add(key)
        out.append((e.id, nm))
    return out


def _pretty_name(mid):
    """id -> 好看的兜底名字。只用于 fetch 回来的未知模型。"""
    n = known_name(mid)
    if n:
        return n
    parts = [p for p in re.split(r"[-_/\s]+", mid or "") if p]
    if not parts:
        return mid
    out = []
    for p in parts:
        if p.isdigit():
            out.append(p)
        elif len(p) <= 4 and p.isalnum() and p[:-1].isdigit():
            out.append(p)          # 4o / 3.2 / v4 这类按原样
        else:
            out.append(p[:1].upper() + p[1:])
    return " ".join(out)


def find(query, provider=None):
    """模糊找模型：匹配 name 或 id 或别名，返回列表（可能多个）。"""
    q = (query or "").strip().lower()
    if not q:
        return []
    pool = all_models(provider)
    exact, partial = [], []
    for e in pool:
        vals = [e.id.lower(), (e.name or "").lower(), (e.alias or "").lower()]
        if q in vals:
            exact.append(e)
        elif any(q in v for v in vals if v):
            partial.append(e)
    return exact + partial


def get_model(query, provider=None):
    """找一条，找不到返回 None。"""
    hits = find(query, provider)
    return hits[0] if hits else None


def pretty_label(name_or_id):
    """id 或 name -> 显示名。给界面用。"""
    n = (name_or_id or "").strip()
    if not n:
        return "?"
    return known_name(n) or n


# ══════════════════════════════════════════════
#  联网拉真实列表
# ══════════════════════════════════════════════

def fetch_models(provider_key, api_key, base_url=None, timeout=30):
    """用 key 调 GET {base_url}/models，拿厂商真实可用列表。

    这是「模型目录」的真相来源——内置清单会过时，这个不会。
    返回 (ok, [ModelEntry] 或 错误串)。
    """
    try:
        import requests
    except Exception as e:
        return False, f"缺少 requests：{e}"
    info = provider_info(provider_key)
    base = (base_url or info.get("base_url") or "").rstrip("/")
    if not base:
        return False, "缺少 base_url，请先填厂商或自定义端点地址"
    headers = {"Authorization": "Bearer " + (api_key or "")}
    try:
        r = requests.get(base + "/models", headers=headers, timeout=timeout)
    except Exception as e:
        return False, f"请求失败：{type(e).__name__} {str(e)[:150]}"
    if r.status_code != 200:
        return False, f"HTTP {r.status_code}：{(r.text or '')[:200]}"
    try:
        data = r.json().get("data") or []
    except Exception:
        return False, "返回不是合法 JSON"
    out = []
    for item in data:
        if isinstance(item, dict) and item.get("id"):
            mid = str(item["id"])
        elif isinstance(item, str):
            mid = item
        else:
            continue
        out.append(ModelEntry(id=mid, name=_pretty_name(mid),
                              provider=provider_key, source="remote"))
    out.sort(key=lambda e: e.id)
    return True, out


# ══════════════════════════════════════════════
#  自定义模型：增删
# ══════════════════════════════════════════════

def _safe_alias(s):
    """TOML 键名安全化：只留小写字母数字下划线。

    config_loader 的 TOML 序列化器不给键加引号，所以键里不能出现点号，
    否则会写出非法的 [models.custom.a.b] 结构。
    """
    t = re.sub(r"[^a-zA-Z0-9]+", "_", (s or "").strip()).strip("_").lower()
    return t or "model"


def save_custom(name, model_id, provider="custom", base_url="", ctx=0,
                out=0, vision=False, note="", alias=""):
    """存一个自定义模型。name 和 id 分开传，这是本模块的核心约定。

    返回 (ok, 提示串)。
    """
    name = (name or "").strip()
    model_id = (model_id or "").strip()
    if not model_id:
        return False, "model_id 不能为空（这是真正发给接口的值）"
    if not name:
        name = model_id           # 没给显示名就退回用 id，但两者仍是独立字段

    try:
        from . import config_loader
    except Exception as e:
        return False, f"读不到配置模块：{e}"

    cfg = config_loader.load()
    models = cfg.setdefault("models", {})
    if not isinstance(models, dict):
        models = {}
        cfg["models"] = models
    # [2026-10-28 修·真缺陷：加第二个模型时把第一个吃掉]
    # 历史事故：`models.custom` 曾被写成字符串（Python repr）。旧代码看到
    # "不是 dict" 就**直接换成空表**，于是用户原有的自定义模型被静默丢弃，
    # 只剩刚保存的这一个（用户视角：我明明加了两个，只剩一个）。
    # 现在先尝试把字符串还原成表；只有还原不出来才退回空表。
    custom = models.get("custom")
    if not isinstance(custom, dict):
        _rec = None
        if isinstance(custom, str) and custom.strip():
            try:
                _cand = config_loader.coerce_structured(custom)
                if isinstance(_cand, dict):
                    _rec = _cand
            except Exception:                                # noqa: BLE001
                _rec = None
        custom = _rec if _rec is not None else {}
        models["custom"] = custom

    # [2026-10-28] 别名要有辨识度：`_safe_alias` 会把非 ASCII 全剔掉，于是
    # 「模型甲/模型乙/模型丙」全都归成同一个 `model`，配置里就变成
    # `[models.custom.model]` / `model_2` / `model_3` —— 用户和自己的配置文件
    # 都对不上号。名字里没有 ASCII 字母数字时，退回用模型 id 做别名。
    _by_name = _safe_alias(alias or name)
    key = _by_name
    if not alias and _by_name == "model":
        _by_id = _safe_alias(model_id)
        if _by_id and _by_id != "model":
            key = _by_id
    if key in custom and not alias:
        # 同名不覆盖，加后缀，避免静默吃掉用户已有的条目
        i = 2
        while f"{key}_{i}" in custom:
            i += 1
        key = f"{key}_{i}"

    custom[key] = {
        "name": name,
        "id": model_id,
        "provider": provider or "custom",
        "base_url": base_url or "",
        "ctx": int(ctx or 0),
        "out": int(out or 0),
        "vision": bool(vision),
        "note": note or "",
    }
    try:
        ok = config_loader.save(cfg)
    except Exception as e:
        return False, f"写配置失败：{e}"
    if not ok:
        return False, "写配置失败（见上方错误）"
    return True, f"已保存自定义模型：{name}  ->  id {model_id}  [models.custom.{key}]"


def delete_custom(alias_or_name):
    """删一个自定义模型。"""
    q = (alias_or_name or "").strip()
    if not q:
        return False, "请给别名或名字"
    for e in custom_models():
        if q in (e.alias, e.name, e.id):
            try:
                from . import config_loader
                cfg = config_loader.load()
                del cfg["models"]["custom"][e.alias]
                config_loader.save(cfg)
                return True, f"已删除 {e.name}（{e.source}，别名 {e.alias}）"
            except Exception as ex:
                return False, f"删除失败：{ex}"
    return False, f"没找到自定义模型：{q}"


# ══════════════════════════════════════════════
#  应用到配置（切换模型）
# ══════════════════════════════════════════════

def _carry_provider_creds(cfg, pk, sec, api_key, b_url):
    """切换厂商时搬运凭据：旧厂商存下、目标厂商回填/记录。返回 (api_key, b_url)。

    [2026-10-27 A3] 从 `activate` 整段下沉，逐字迁移：
    只改 `cfg` 这一个字典（不调用 `remember_provider_creds()` 自己 load+save，
    否则会被随后 save(cfg) 的更早副本抹掉）。
    """
    provs = cfg.setdefault("providers", {})
    if not isinstance(provs, dict):
        provs = {}
        cfg["providers"] = provs
    # [2026-10-28] 某个厂商槽位被写成字符串时先还原，否则下面 setdefault 出来的
    # 假槽位会把用户的 key 覆盖掉（历史事故形态：providers.xiaomi = "{...}"）。
    for _pk, _pv in list(provs.items()):
        if isinstance(_pv, str):
            try:
                from .config_loader import coerce_structured
                _fixed = coerce_structured(_pv)
            except Exception:                                # noqa: BLE001
                _fixed = _pv
            if isinstance(_fixed, dict):
                provs[_pk] = _fixed

    # 1) 先把"即将被切走的那个厂商"的凭据存下来，否则它的 key 会被覆盖丢失
    cur_pk = str((cfg.get("model_meta") or {}).get("provider") or "")
    if cur_pk and cur_pk != pk:
        old_slot = provs.setdefault(cur_pk, {})
        if not isinstance(old_slot, dict):
            old_slot = {}
            provs[cur_pk] = old_slot
        if sec.get("api_key"):
            old_slot["api_key"] = sec["api_key"]
        if sec.get("base_url"):
            old_slot.setdefault("base_url", sec["base_url"])

    # 2) 目标厂商：显式给了 key 就记住；没给就从记录里回填；都没有则不动原值
    slot = provs.setdefault(pk, {})
    if not isinstance(slot, dict):
        slot = {}
        provs[pk] = slot
    if api_key:
        slot["api_key"] = api_key
        slot["base_url"] = b_url or slot.get("base_url", "")
    else:
        saved_key = str(slot.get("api_key") or "")
        if saved_key:
            api_key = saved_key
        saved_url = str(slot.get("base_url") or "")
        if not b_url and saved_url:
            b_url = saved_url
            sec["base_url"] = b_url
    return api_key, b_url


def activate(query, provider=None, api_key=None, base_url=None):
    """把某个模型设为当前使用。

    写配置的规则（沿用 2026-09-29 的教训）：
      - 配置里 model 存【name】（界面显示得对）
      - 接口 id 由 config.to_api_model() 在发请求前换回来
      - 同时把 id 和上下文窗口记进 model_meta，方便查证
    返回 (ok, 提示串)。
    """
    entry = query if isinstance(query, ModelEntry) else get_model(query, provider)
    if entry is None:
        return False, f"目录里没有这个模型：{query}（可 /models fetch 拉真实列表）"

    pk = provider or entry.provider or "custom"
    info = provider_info(pk)

    try:
        from . import config_loader
    except Exception as e:
        return False, f"读不到配置模块：{e}"
    cfg = config_loader.load()

    is_ollama = (pk == "ollama")
    sec_name = "ollama" if is_ollama else "openai"
    sec = cfg.setdefault(sec_name, {})
    if not isinstance(sec, dict):
        sec = {}
        cfg[sec_name] = sec

    cfg["provider"] = sec_name
    cfg["provider_label"] = info.get("label", pk)

    # base_url：自定义模型自带就优先用自己的
    b_url = base_url or entry_alias_url(entry) or info.get("base_url") or ""
    if b_url:
        sec["base_url"] = b_url

    # [2026-09-30] 按厂商记忆 / 回填 key。
    # 原来所有 OpenAI 兼容厂商共用 [openai].api_key：从 DeepSeek 切到小米会
    # 覆盖掉 DeepSeek 的 key，切回来就残了。搬运规则见 `_carry_provider_creds`。
    api_key, b_url = _carry_provider_creds(cfg, pk, sec, api_key, b_url)
    if api_key is not None:
        sec["api_key"] = api_key

    # 关键：配置存 name，不存 id
    sec["model"] = entry.name or entry.id
    if entry.vision:
        sec["vision_model"] = entry.name or entry.id

    # 记 id / 上下文窗口，供状态栏与参数表核对
    cfg["model_meta"] = {
        "provider": pk,
        "id": entry.id,
        "name": entry.name or entry.id,
        "ctx": int(entry.ctx or 0),
        "out": int(entry.out or 0),
        "vision": bool(entry.vision),
        "source": entry.source,
    }

    mp = cfg.setdefault("model_params", {})
    if not isinstance(mp, dict):
        mp = {}
        cfg["model_params"] = mp
    if entry.ctx:
        mp["context_window"] = int(entry.ctx)
    if entry.out:
        # 别一次拉满厂商上限，先给 16384，用户可以自己往上调
        mp["max_tokens"] = min(int(entry.out), 16384)

    # [2026-10-31] 每个模型各自的预设：切模型时套回它自己存过的档位，
    # 免得"从云端大模型切到本地小模型"还带着上一家的全套参数。
    try:
        from .config_presets import preset_for_model, apply_preset as _ap
        _mk = str(entry.id or "").strip()
        _pn = preset_for_model(_mk)
        if _pn and _pn != str(cfg.get("current_preset") or "").strip().lower():
            _ap(cfg, _pn)
    except Exception as _e:
        try:
            from .quiet import note as _qn
            _qn(_e, "models_catalog:model preset")
        except Exception:
            pass

    try:
        ok = config_loader.save(cfg)
    except Exception as e:
        return False, f"写配置失败：{e}"
    if not ok:
        return False, "写配置失败（见上方错误）"

    if entry.source == "custom":
        note = "（自定义模型，id 是你自己填的，不跟厂商走）"
    elif not entry.verified:
        note = "（目录为参考值，建议 /models fetch 核对）"
    else:
        note = ""
    return True, (f"已切换到 {entry.name}  [id: {entry.id}]  "
                  f"厂商 {info.get('label', pk)} {note}")


def entry_alias_url(entry):
    """自定义模型可能自带 base_url。"""
    if entry.source != "custom":
        return ""
    try:
        from . import config_loader
        cfg = config_loader.load()
        d = ((cfg.get("models") or {}).get("custom") or {}).get(entry.alias) or {}
        return str(d.get("base_url") or "")
    except Exception:
        return ""


def current():
    """当前生效的模型：返回 (name, id, provider_label, ctx, source)。

    读 model_meta 拿 id，读配置拿显示名，两边对不上就如实返回。
    """
    try:
        from . import config_loader
        cfg = config_loader.load()
    except Exception:
        return ("?", "", "", 0, "unknown")
    meta = cfg.get("model_meta") or {}
    pk = cfg.get("provider", "openai")
    sec = cfg.get("ollama" if pk == "ollama" else "openai", {}) or {}
    name = sec.get("model") or meta.get("name") or "?"
    mid = meta.get("id") or ""
    if not mid:
        try:
            from . import config as _c
            mid = _c.to_api_model(name)
        except Exception:
            mid = ""
    return (name, mid, cfg.get("provider_label") or pk,
            int(meta.get("ctx") or 0), meta.get("source") or "builtin")


def summary_lines(provider=None, limit=0):
    """给 CLI 用的紧凑清单：[名字] id  上下文 视觉。"""
    entries = all_models(provider)
    if provider is None:
        entries = [e for e in entries if e.provider != "custom"] + \
                  [e for e in entries if e.provider == "custom"]
    if limit:
        entries = entries[:limit]
    out = []
    for e in entries:
        # [2026-10-01 fix] 原来这里自己判阈值（_M = 1048576），而模型目录里的窗口
        # 写的是十进制 1000000 —— 差 48576 没够着，掉进 k 档显示成「976k」。
        # 统一走 fmt_ctx（它已处理十进制 1M 的归整，models_cmd 早就改过来了，
        # 只有这份漏网）。
        ctx = fmt_ctx(e.ctx)
        flags = []
        if e.vision:
            flags.append("视觉")
        if e.source == "custom":
            flags.append("自定义")
        if e.source == "builtin" and e.verified:
            flags.append("已核对")
        out.append(f"{e.name}  |  id={e.id}  |  上下文 {ctx}  |  {'/'.join(flags) or '-'}")
    return out
