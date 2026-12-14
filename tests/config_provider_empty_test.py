# -*- coding: utf-8 -*-
"""空/残缺 provider 配置不得让 config.apply 崩溃（2026-12-08）。

背景：goal_config_binding 在全新 XLLY_DATA（无 config.toml）执行
config.apply({}) 时，_apply_provider 直接 cfg["openai"] 抛 KeyError。
这不是 goal 预算逻辑问题，而是配置装配对缺失段不容错。
"""
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-provider-empty-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness import config  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def main():
    old = {k: getattr(config, k, None) for k in
           ("PROVIDER", "API_KEY", "BASE_URL", "MODEL", "VISION_MODEL")}
    env_keys = ("OPENAI_API_KEY", "OPENAI_BASE_URL",
                "OPENAI_MODEL", "OPENAI_VISION_MODEL")
    env_saved = {k: os.environ.pop(k, None) for k in env_keys}
    try:
        for label, cfg, provider in (
            ("空配置 {}", {}, "openai"),
            ("openai 段为空", {"openai": {}}, "openai"),
            ("provider=openai 但缺段", {"provider": "openai"}, "openai"),
        ):
            try:
                config.apply(cfg)
                check(label + " 可应用", True)
                check(label + " 使用默认 base/model",
                      config.BASE_URL == "https://api.openai.com/v1"
                      and config.MODEL == "gpt-4o-mini",
                      (config.BASE_URL, config.MODEL))
                check(label + " vision 默认跟随模型/目录默认不崩",
                      isinstance(config.VISION_MODEL, str) and bool(config.VISION_MODEL),
                      config.VISION_MODEL)
            except Exception as e:
                check(label + " 可应用", False, "%s: %s" % (type(e).__name__, e))

        for label, cfg in (
            ("ollama 段缺失", {"provider": "ollama"}),
            ("ollama 段为空", {"provider": "ollama", "ollama": {}}),
        ):
            try:
                config.apply(cfg)
                check(label + " 可应用", True)
                check(label + " 使用本机默认 base/model",
                      config.BASE_URL == "http://127.0.0.1:11434/v1"
                      and config.MODEL == "llama3.2",
                      (config.BASE_URL, config.MODEL))
            except Exception as e:
                check(label + " 可应用", False, "%s: %s" % (type(e).__name__, e))
    finally:
        for k, v in env_saved.items():
            if v is not None:
                os.environ[k] = v
        # 尽量恢复；恢复失败不掩盖上面的断言。
        try:
            config.apply(getattr(config, "CFG", None) or {})
            for k, v in old.items():
                if v is not None:
                    setattr(config, k, v)
        except Exception:
            pass

    print("\n结果：%d 失败" % len(FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
