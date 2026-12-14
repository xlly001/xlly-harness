#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""[2026-10-28 P0] 模型状态判定的矩阵测试。

这个模块的价值在于**只有一处判定**：所以测试要覆盖三档密钥来源
（model_keys / providers / 环境变量）× 是否当前模型 × 内置/自定义。
以前这些判定散在四个文件里，任何一处改动都测不到另外三处。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def base_cfg():
    return {
        "providers": {
            "deepseek": {"label": "DeepSeek 官方",
                         "base_url": "https://api.deepseek.com/v1",
                         "protocol": "openai", "api_key": "sk-prov"},
            "acme-gateway": {"label": "Acme 网关",
                             "base_url": "https://gateway.example/v1",
                             "protocol": "anthropic",
                             "models": ["acme-large", "acme-small"]},
            "empty-gw": {"label": "空厂商", "base_url": ""},
        },
        "model_keys": {
            "acme-small": {"api_key": "sk-model", "base_url": "", "label": "small"},
        },
        "models": {"custom": {"old": {"name": "老自定义", "id": "legacy-1",
                                      "provider": "acme-gateway"}}},
        "model_meta": {"provider": "deepseek", "id": "deepseek-v4-pro",
                       "name": "DeepSeek-V4-Pro"},
        "openai": {"model": "deepseek-v4-pro", "base_url": "", "api_key": ""},
    }


def main():
    from xlly_harness import model_state as MS

    print("\n[T1] 环境变量映射")
    check("内置厂商用厂商名", MS.provider_env("deepseek") == ("DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL"))
    check("未登记厂商派生名（带 XLLY_ 前缀避免撞车）",
          MS.provider_env("Acme-Gateway")[0] == "XLLY_ACME_GATEWAY_API_KEY",
          MS.provider_env("Acme-Gateway"))

    print("\n[T2] provider_status：三档来源")
    cfg = base_cfg()
    st = MS.provider_status(cfg, "deepseek")
    check("配了 provider key -> ready/key", st["ready"] and st["why"] == "key", st["why"])
    st2 = MS.provider_status(cfg, "acme-gateway")
    check("没配 key 也没环境变量 -> 不可用", not st2["ready"] and st2["why"] == "no_key_env", st2)
    _envname = MS.provider_env("acme-gateway")[0]
    os.environ[_envname] = "sk-env"
    try:
        st3 = MS.provider_status(cfg, "acme-gateway")
        check("有环境变量 -> ready/env", st3["ready"] and st3["why"] == "env", st3["why"])
        ok, why, src = MS.model_usable(cfg, "acme-gateway", "acme-large")
        check("模型级判定走 env", ok and src == "env", (ok, why, src))
    finally:
        os.environ.pop(_envname, None)

    print("\n[T3] 模型级 key 优先级最高")
    ok, why, src = MS.model_usable(cfg, "acme-gateway", "acme-small")
    check("model_keys 覆盖 provider", ok and src == "model_key", (ok, why, src))
    ok2, _, src2 = MS.model_usable(cfg, "deepseek", "deepseek-flash")
    check("provider key 兜底", ok2 and src2 == "provider_key", (ok2, src2))
    ok3, why3, _ = MS.model_usable(cfg, "empty-gw", "whatever")
    check("什么都没有 -> 不可用并给原因", not ok3 and why3 == "no_key_env", why3)

    print("\n[T4] 当前模型")
    cur = MS.current_model(cfg)
    check("model_meta 优先", cur["id"] == "deepseek-v4-pro" and cur["provider"] == "deepseek", cur)
    cfg_old = {"provider": "openai", "openai": {"model": "gpt-5"}}
    check("没有 model_meta 时回退 openai.model", MS.current_model(cfg_old)["id"] == "gpt-5")

    print('\n[T5] groups / models_of 的可见性（用户添加过的永远在）')
    gs = MS.groups(cfg)
    by = {g["slug"]: g for g in gs}
    check("内置厂商都在", "deepseek" in by, list(by))
    check("自定义 provider 也在", "acme-gateway" in by, list(by))
    check("自定义 provider 标 is_custom", by["acme-gateway"]["is_custom"])
    ids = {m["id"] for m in by["acme-gateway"]["models"]}
    check("声明目录里的模型都列出（含未配 key 的）", {"acme-large", "acme-small"} <= ids, ids)
    check("models.custom 里属于该 provider 的也列出", "legacy-1" in ids, ids)
    small = [m for m in by["acme-gateway"]["models"] if m["id"] == "acme-small"][0]
    large = [m for m in by["acme-gateway"]["models"] if m["id"] == "acme-large"][0]
    check("acme-small 可用（模型级 key）", small["usable"])
    check("acme-large 不可用（无任何 key）", not large["usable"], large)

    print("\n[T6] 容错：坏结构不抛")
    weird = {"providers": "oops", "model_keys": [], "models": {"custom": "[]"},
             "model_meta": "{}"}
    try:
        MS.groups(weird); MS.current_model(weird); MS.usable_ids(weird)
        ok = True
    except Exception as e:                                   # noqa: BLE001
        ok = False
        print("     异常:", e)
    check("字符串化/类型错乱全部容错", ok)
    check("usable_ids 只含可用", MS.usable_ids(base_cfg()) == {"deepseek-v4-pro", "deepseek-flash", "acme-small"},
          MS.usable_ids(base_cfg()))

    print("\n[T7] set_provider_models")
    c2 = base_cfg()
    MS.set_provider_models(c2, "acme-gateway", ["x", " ", "y"])
    check("写入去空白", c2["providers"]["acme-gateway"]["models"] == ["x", "y"],
          c2["providers"]["acme-gateway"]["models"])

    print()
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("模型状态判定测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())