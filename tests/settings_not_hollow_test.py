# -*- coding: utf-8 -*-
"""设置项「不是空壳」回归：模型段路径跟随 provider + 已删空壳项。

[2026-10-28 空壳审计]
  · 模型名 / Base URL / API Key 原先硬编码 openai.*：provider=ollama 时改的是
    不参与请求的那一段，用户看到「改了没反应」。现在按当前 provider 解析。
  · ui.pager / ui.pager_lines / ui.color / plugin.state_enabled 四项写了配置
    没有任何行为消费者，已从设置 schema 移除，不再出现在界面上。
  · ui.wrap_width 有进程级缓存，写配置后必须失效（statusbar.invalidate_wrap_cache）。

运行：python tests/settings_not_hollow_test.py
"""
import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

os.environ["XLLY_FORCE_COLOR"] = "1"

from xlly_harness.cli import setup as S  # noqa: E402
from xlly_harness.cli import tui_settings as TS  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def _paths(prov):
    cfg = {"provider": prov, prov: {"model": "m", "base_url": "u",
                                    "api_key": "k"}}
    items = TS.model_group_items(cfg, "m")
    out = {}
    for it in items:
        spec = it.get("_edit")
        if isinstance(spec, dict):
            out[str(it.get("label"))] = str(spec.get("path"))
    return out


def _all_schema_keys():
    keys = set()
    for _name, items in S._ALL_SETTINGS:
        for t in items:
            keys.add("%s.%s" % (t[0], t[1]) if t[0] else str(t[1]))
    return keys


def main():
    print("\n[T1] 模型段路径跟随 provider")
    openai = _paths("openai")
    ollama = _paths("ollama")
    check("openai 段：模型名 → openai.model",
          openai.get("模型名") == "openai.model", openai)
    check("openai 段：Base URL → openai.base_url",
          openai.get("Base URL") == "openai.base_url", openai)
    check("ollama 段：模型名 → ollama.model",
          ollama.get("模型名") == "ollama.model", ollama)
    check("ollama 段：Base URL → ollama.base_url",
          ollama.get("Base URL") == "ollama.base_url", ollama)
    check("ollama 段：API Key → ollama.api_key",
          ollama.get("API Key") == "ollama.api_key", ollama)

    print("\n[T2] 空壳项已从设置界面移除")
    keys = _all_schema_keys()
    for k in ("ui.pager", "ui.pager_lines", "ui.color",
              "plugin.state_enabled"):
        check("%s 不再出现在设置 schema" % k, k not in keys)

    print("\n[T3] 换行宽度写入后缓存会失效")
    try:
        from xlly_harness.cli import statusbar as SB
        SB._WRAP_CFG = 123
        SB.invalidate_wrap_cache()
        check("invalidate_wrap_cache 清掉缓存", SB._WRAP_CFG is None,
              SB._WRAP_CFG)
    except Exception as e:                               # noqa: BLE001
        check("invalidate_wrap_cache 可用", False, e)

    print("\n" + "=" * 60)
    if FAILS:
        print("设置非空壳回归：%d 项失败" % len(FAILS))
        for f in FAILS:
            print("  - " + f)
        return 1
    print("设置非空壳回归全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
