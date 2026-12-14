"""本地模型回退：主 API 连续失败时，自动切 Ollama。"""
import os
import shutil
import json
import urllib.request


DEFAULT_OLLAMA = "http://127.0.0.1:11434/v1"


def _try(url, timeout=3):
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def ollama_available(base_url=None):
    """探测 Ollama 是否在跑。"""
    base = base_url or DEFAULT_OLLAMA
    api = base.rstrip("/").replace("/v1", "") + "/api/tags"
    return _try(api)


def list_local_models(base_url=None):
    """列出 Ollama 已装的模型。"""
    base = base_url or DEFAULT_OLLAMA
    api = base.rstrip("/").replace("/v1", "") + "/api/tags"
    try:
        with urllib.request.urlopen(api, timeout=5) as r:
            data = json.loads(r.read().decode("utf-8"))
        return [m.get("name") for m in data.get("models", [])]
    except Exception:
        return []


def switch_to_local(cfg):
    """把配置切到 Ollama。返回 (成功, 消息)。"""
    base = cfg.get("ollama", {}).get("base_url", DEFAULT_OLLAMA)
    if not ollama_available(base):
        return False, "Ollama 未运行，或地址不通：" + base
    models = list_local_models(base)
    if not models:
        return False, "Ollama 里没有已安装的模型。先跑：ollama pull llama3.2"
    model = cfg.get("ollama", {}).get("model", "") or models[0]
    if model not in models:
        model = models[0]
    cfg["provider"] = "ollama"
    cfg["provider_label"] = "Ollama 本地（回退）"
    o = cfg.setdefault("ollama", {})
    o["base_url"] = base
    o["model"] = model
    o["vision_model"] = o.get("vision_model") or model
    return True, f"已切到本地模型：{model}"


def switch_to_remote(cfg):
    """切回原来的 provider。"""
    cfg["provider"] = "openai"
    o = cfg.setdefault("openai", {})
    cfg["provider_label"] = "OpenAI 兼容"
    return True, f"已切回远程：{o.get('base_url', '?')}"


def auto_fallback(cfg, consecutive_failures=3):
    """连续失败时切本地。返回是否切换。"""
    if consecutive_failures < 3:
        return False
    ok, msg = switch_to_local(cfg)
    return ok
