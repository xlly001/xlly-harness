
import re
from dataclasses import dataclass


@dataclass
class DetectedKey:
    provider: str
    label: str
    base_url: str
    model: str
    vision_model: str
    confidence: str
    note: str = ""


PREFIX_RULES = [
    (r"^sk-proj-", "openai", "OpenAI 项目 key"),
    (r"^sk-svcacct-", "openai", "OpenAI 服务账号 key"),
    (r"^sk-or-v1-", "openrouter", "OpenRouter"),
    (r"^gsk_", "groq", "Groq"),
    (r"^xai-", "xai", "xAI Grok"),
    (r"^AIza", "google", "Google Gemini"),
    (r"^hf_", "huggingface", "HuggingFace"),
    (r"^sk-ant-", "anthropic", "Anthropic"),
]

# [2026-09-30] 厂商表改为从 models_catalog 派生，不再各写一份。
# 原来这里是硬编码的，模型名早就过时（gpt-4o-mini、
# claude-3-5-sonnet-20241022、grok-2-latest），而且不认识
# xiaomi / zhipu / qwen / siliconflow —— 设置菜单里选小米会拿到
# 空的 base_url + 空模型名，配出来直接是个坏端点。
# 现在厂商与默认模型只有 models_catalog 一处定义。
_FALLBACK_PROVIDERS = {
    "openai": {"label": "OpenAI", "base_url": "https://api.openai.com/v1",
               "model": "gpt-4o-mini", "vision_model": "gpt-4o-mini"},
    "ollama": {"label": "Ollama 本地", "base_url": "http://127.0.0.1:11434/v1",
               "model": "llama3.2", "vision_model": "llava"},
    "custom": {"label": "自定义 OpenAI 兼容", "base_url": "", "model": "",
               "vision_model": ""},
}


def _build_providers():
    try:
        from . import models_catalog as _mc
        reg = _mc.keys_registry()
        if reg:
            return reg
    except Exception as _e:
        from .quiet import note as _qnote
        _qnote(_e, "keys:build_providers")
    return dict(_FALLBACK_PROVIDERS)


PROVIDERS = _build_providers()


def detect(key):
    key = (key or "").strip()
    if not key:
        return DetectedKey("custom", "空 key", "", "", "", "low", "key 为空")
    for pat, pk, note in PREFIX_RULES:
        if re.match(pat, key):
            p = PROVIDERS[pk]
            return DetectedKey(pk, p["label"], p["base_url"], p["model"],
                               p.get("vision_model", p["model"]),
                               "high", p.get("note", ""))
    if key.startswith("sk-"):
        p = PROVIDERS["openai"]
        return DetectedKey("openai", "OpenAI / DeepSeek / Moonshot",
                           p["base_url"], p["model"], p["vision_model"],
                           "medium", "sk- 前缀有歧义，请确认具体哪家")
    return DetectedKey("custom", "未知类型", "", "", "", "low",
                       "未识别，请手动填 base_url")


def list_providers():
    return [(k, v["label"]) for k, v in PROVIDERS.items() if k != "custom"]


def get_provider(name):
    return PROVIDERS.get(name) or PROVIDERS["custom"]


def apply_to_config(cfg, key, det):
    if det.provider == "ollama":
        cfg["provider"] = "ollama"
        cfg["provider_label"] = det.label
        o = cfg.setdefault("ollama", {})
        o["base_url"] = det.base_url
        o["model"] = det.model
        o["vision_model"] = det.vision_model or det.model
        return cfg
    cfg["provider"] = "openai"
    cfg["provider_label"] = det.label
    o = cfg.setdefault("openai", {})
    o["api_key"] = key
    o["base_url"] = det.base_url
    o["model"] = det.model
    o["vision_model"] = det.vision_model or det.model
    return cfg
