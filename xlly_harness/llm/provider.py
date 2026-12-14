"""Provider 兼容层。urllib 版不再需要单独的 provider 类，
但保留 make_provider 接口，让上层代码不用改。"""


class _NullProvider:
    name = "urllib"
    def chat(self, **kwargs):
        raise RuntimeError("urllib 版不使用 provider.chat，请直接调 llm.client")


def make_provider(cfg):
    return _NullProvider()
