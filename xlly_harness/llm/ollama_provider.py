"""Ollama provider 空壳。urllib 版直接走 base_url，无需特殊类。"""


class OllamaProvider:
    name = "ollama"
    def __init__(self, base_url="http://127.0.0.1:11434/v1"):
        self.base_url = base_url
    def chat(self, **kwargs):
        raise RuntimeError("urllib 版不使用 provider.chat")
