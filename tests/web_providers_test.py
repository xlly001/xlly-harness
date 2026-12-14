#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""[2026-10-28] 模型设置重构的守卫：厂商清单 / 创建厂商 / 拉模型 / 登记模型。

为什么单独一个套件：这四个接口是 WebUI「模型」页两页签对话框的全部后端，
它们既要不崩（坏 payload），也要**守纪律**：
  · Provider ID 必须是小写 slug（否则配置段名会写出非法 TOML 路径）；
  · API 地址必须是 http(s)（否则 getaddrinfo 什么都能接）；
  · 协议只认已实现的两种（否则请求形状与后端不符）；
  · API Key 走形状闸（一整段聊天文本不许进凭据槽，见 model_keys.validate_key）；
  · 密钥**不回传**（providers_api 只给 has_key 布尔）。
"""
import os
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="xlly-webprov-")
os.environ["XLLY_DATA"] = _TMP
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def main():
    from xlly_harness.server import routes_web as W

    print("\n[T1] 厂商清单")
    d = W.providers_api()
    ps = d.get("providers") or []
    check("返回非空", len(ps) >= 5, len(ps))
    one = ps[0]
    for k in ("key", "label", "base_url", "protocol", "env_key", "has_key", "models"):
        check("每条都有 %s" % k, k in one, list(one))
    check("密钥不回传（只有 has_key）", "api_key" not in one, list(one))
    check("协议表非空", bool(d.get("protocols")), d.get("protocols"))

    print("\n[T2] 创建自定义厂商：合法/非法")
    ok = W.provider_create({"id": "acme-gateway", "name": "Acme", "base_url":
                            "https://gateway.example/v1", "protocol": "openai",
                            "key": "sk-acme-123"})
    check("合法请求成功", ok.get("ok") is True, ok)
    check("大写/空格 ID 被拒", not W.provider_create(
        {"id": "Bad ID", "base_url": "https://a/v1"}).get("ok"))
    check("ftp 地址被拒", not W.provider_create(
        {"id": "ok-gw", "base_url": "ftp://a"}).get("ok"))
    check("未知协议被拒", not W.provider_create(
        {"id": "ok-gw2", "base_url": "https://a/v1", "protocol": "grpc"}).get("ok"))
    badkey = W.provider_create(
        {"id": "ok-gw3", "base_url": "https://a/v1", "key": "这" * 300})
    check("整段文本当 key 被拒", not badkey.get("ok"), badkey.get("error", "")[:40])
    again = W.providers_api()
    got = [p for p in again["providers"] if p["key"] == "acme-gateway"]
    check("创建后出现在清单里", bool(got), [p["key"] for p in again["providers"]][:6])
    check("标记为自定义", bool(got) and got[0]["is_custom"])
    check("has_key 反映已存密钥", bool(got) and got[0]["has_key"])

    print("\n[T3] 拉模型：坏输入不崩")
    check("无地址给明确错误", "空白" not in str(W.models_fetch({}).get("error")),
          W.models_fetch({}))
    check("无地址 ok=False", W.models_fetch({}).get("ok") is False)
    r = W.models_fetch({"base_url": "http://127.0.0.1:9/v1", "key": "sk-x"})
    check("连不上时 ok=False 且带原因", r.get("ok") is False and bool(r.get("error")), r)
    check("坏 key 形状被拒", W.models_fetch(
        {"base_url": "https://a/v1", "key": "一" * 300}).get("ok") is False)

    print("\n[T4] 登记模型（＋添加模型）")
    r = W.models_add({"id": "my-model-x", "name": "自定义X", "provider": "acme-gateway"})
    check("登记成功", r.get("ok") is True, r)
    check("空 ID 被拒", W.models_add({}).get("ok") is False)
    check("ID 带空白被拒", W.models_add({"id": "a b"}).get("ok") is False)
    from xlly_harness import models_catalog as mc
    ids = {e.id for e in mc.custom_models()}
    check("能在目录里查到", "my-model-x" in ids, ids)

    print()
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("模型设置（厂商/协议/密钥形状）接口测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())