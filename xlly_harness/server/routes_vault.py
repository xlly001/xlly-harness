# -*- coding: utf-8 -*-
"""保险库（vault）接口端：状态 / 解锁 / 落盘。

[2026-10-16 新增·接上断链] 由来：`xlly_harness/vault.py` 的原语**一直都在**
（原子写 + 0600 的 `save`、`load`、交互式 `prompt_password`、`apply_to_config`），
设置界面里也一直有 `[vault] enabled` 这个开关，服务端启动时甚至打印
「保险库已启用，跳过自动解锁，**请用 /vault 命令**」——
**可全仓没有 /vault 命令**，`load/save/prompt_password/apply_to_config` 也**零调用**：
用户拿到的是一个永远解不开的保险库，和一句指向空气的提示（本轮从孤儿清单里挖出来的）。

为什么解锁必须在**服务端进程**里做：CLI 只是客户端，跑 agent 的是服务端；
在 CLI 进程里 apply 了密钥也不会生效。所以这里是接口端三件事：

  · `status()`  —— 存在吗 / 开着吗 / 本进程解锁过吗（**不回显任何秘密**）
  · `unlock()`  —— 校验密码 → 解出 → 应用到 config（让密钥真正生效）
  · `save()`    —— 把当前配置里的敏感项加密落盘（复用 vault.save 的原子写）

安全口径：
  · 响应里**只出现键名，绝不出现秘密值**；
  · 密码错误与"密文损坏"都要如实区分（`vault.decrypt_dict` 抛 ValueError）；
  · 落盘失败要如实说"原文件未改动"（`vault.save` 自己已经保证）。
"""
_STATE = {"unlocked": False, "applied": []}

from ..i18n import t as _ti18n


def status() -> dict:
    """保险库状态（只读、不回显秘密）。"""
    from .. import vault
    enabled = False
    try:
        from .. import config_loader
        enabled = bool(((config_loader.load() or {}).get("vault") or {}).get("enabled"))
    except Exception:                                           # noqa: BLE001
        enabled = False
    return {"ok": True, "exists": bool(vault.exists()), "enabled": enabled,
            "unlocked": bool(_STATE["unlocked"]), "applied": list(_STATE["applied"])}


def unlock(payload) -> dict:
    """`{"password": "..."}` → 解出并应用到当前进程的配置。"""
    pw = str((payload or {}).get("password") or "")
    if not pw:
        return {"ok": False, "error": _ti18n("vault.err.password_required")}
    from .. import vault
    if not vault.exists():
        return {"ok": False, "error": _ti18n("vault.err.not_exist")}
    try:
        secrets = vault.load(pw)
    except ValueError as e:
        # 密码错 / 密文坏了 —— 如实区分，不要含糊成"失败"
        return {"ok": False, "error": _ti18n("vault.err.unlock_failed", err=e)}
    except Exception as e:                                      # noqa: BLE001
        return {"ok": False, "error": _ti18n("vault.err.unlock_failed_exc",
                                             typ=type(e).__name__, err=e)}
    try:
        from .. import config as C
        from .. import config_loader
        cfg = config_loader.load() or {}
        cfg = vault.apply_to_config(cfg, secrets)
        C.apply(cfg)
    except Exception as e:                                      # noqa: BLE001
        return {"ok": False, "error": _ti18n("vault.err.apply_failed", err=e)}
    _STATE["unlocked"] = True
    _STATE["applied"] = sorted(k for k in ("openai_api_key", "openai_base_url",
                                           "ollama_base_url") if secrets.get(k))
    return {"ok": True, "unlocked": True, "applied": list(_STATE["applied"])}


def save(payload) -> dict:
    """`{"password": "..."}` → 把当前配置里的敏感项加密落盘。"""
    pw = str((payload or {}).get("password") or "")
    if len(pw) < 6:
        return {"ok": False, "error": _ti18n("vault.err.too_short")}
    from .. import vault
    secrets = {}
    try:
        from .. import config_loader
        cfg = config_loader.load() or {}
        o = cfg.get("openai") or {}
        if o.get("api_key"):
            secrets["openai_api_key"] = o["api_key"]
        if o.get("base_url"):
            secrets["openai_base_url"] = o["base_url"]
        ob = (cfg.get("ollama") or {}).get("base_url")
        if ob:
            secrets["ollama_base_url"] = ob
    except Exception as e:                                      # noqa: BLE001
        return {"ok": False, "error": _ti18n("vault.err.read_config_failed", err=e)}
    if not secrets:
        return {"ok": False,
                "error": _ti18n("vault.err.nothing_to_store")}
    if not vault.save(secrets, pw):
        return {"ok": False, "error": _ti18n("vault.err.save_failed")}
    _STATE["unlocked"] = True
    _STATE["applied"] = sorted(secrets.keys())
    return {"ok": True, "saved": sorted(secrets.keys())}
