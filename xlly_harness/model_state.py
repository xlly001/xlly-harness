# -*- coding: utf-8 -*-
"""模型状态判定：**唯一**一处回答"这个模型现在能不能用、为什么不能用"。

为什么要有这个模块（2026-10-28 重构 P0）
------------------------------------------
在这之前，"有没有 key"被算了四遍，四份实现互不一致：

  · `cli/tui_models.py::_show_models`   —— 用 `model_keys.configured_ids(cfg)`
  · `cli/tui_settings.py::model_group_items` —— 只看 `[openai/ollama].api_key`
  · `cli/tui_setting_pages.py::_model_wizard_save` —— 先 `get_model()` 再 `save_key()`
  · `server/routes_web.py::providers_api` —— 自己又算一遍 providers/api_key/env

于是同一条配置在不同界面上的结论不同：设置里写"已设置"，选择器里写"未配置 key"，
Web 上又显示"未检测到环境变量"。用户看到的表现是"我的模型没了 / 切过去没反应"。

本模块只做纯计算（不读盘、不写盘、不 import TUI/Web），三端共用：

    provider_env(slug)                     -> (key_env, base_env)
    provider_status(cfg, slug)             -> {"ready", "why", "env", ...}
    model_usable(cfg, slug, model_id)      -> (ok, why)
    current_model(cfg)                     -> {"provider", "id", "name"}
    models_of(cfg, slug)                   -> [{"id", "name", "usable", "why", ...}]
    groups(cfg)                            -> [{"slug", "label", "ready", "why", "models": [...]}]

密钥判定优先级（写死在这里，别处不许再判断）
--------------------------------------------
    1. `[model_keys.<模型 id>] api_key`   —— 模型级覆盖（切模型不用重贴 key）
    2. `[providers.<slug>] api_key`       —— 提供商级（多数人的用法）
    3. 环境变量 `<SLUG>_API_KEY`          —— 无密钥部署/CI 用法（与 Web 一致）
    4. 以上都没有                          -> 不可用，`why` 说明缺什么

数据形态（全部容错：字符串化的表、缺字段、旧结构都当"空"处理，绝不抛异常）
------------------------------------------------------------------------
    [providers.<slug>]  label / base_url / protocol / api_key / models = ["id", ...]
    [model_keys.<id>]   api_key / base_url / label
    [models.custom]     兼容层：别名 -> {name, id, provider, base_url, ...}
    [model_meta]        当前模型：provider / id / name（"当前"的唯一真源）
"""
from __future__ import annotations

import os

#: 内置厂商 → (key 环境变量, 地址环境变量)。没有登记的厂商走 `XLLY_<SLUG>_API_KEY`。
#: [2026-10-28] 从 `server/routes_web.py` 搬来：判定逻辑收敛到本模块后，
#: Web 侧只做转发，避免两处各维护一份映射（之前就是不一致的来源之一）。
ENV_NAMES = {
    "openai": ("OPENAI_API_KEY", "OPENAI_BASE_URL"),
    "anthropic": ("ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL"),
    "deepseek": ("DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL"),
    "moonshot": ("MOONSHOT_API_KEY", "MOONSHOT_BASE_URL"),
    "gemini": ("GEMINI_API_KEY", "GEMINI_BASE_URL"),
    "groq": ("GROQ_API_KEY", "GROQ_BASE_URL"),
    "xai": ("XAI_API_KEY", "XAI_BASE_URL"),
    "openrouter": ("OPENROUTER_API_KEY", "OPENROUTER_BASE_URL"),
    "xiaomi": ("XIAOMI_API_KEY", "XIAOMI_BASE_URL"),
    "bailian": ("DASHSCOPE_API_KEY", "DASHSCOPE_BASE_URL"),
    "ollama": ("OLLAMA_API_KEY", "OLLAMA_HOST"),
    "bedrock": ("AWS_BEARER_TOKEN_BEDROCK", "AWS_REGION"),
}

#: 支持的 API 协议（自定义厂商用）。值进配置 `providers.<slug>.protocol`。
PROTOCOLS = {"openai": "OpenAI Chat Completions",
             "anthropic": "Anthropic Messages"}

#: `[providers.*]` 里不属于厂商的业务键（避免把配置段当成 provider 列出来）。
_NOT_PROVIDERS = {"enabled"}

#: 不可用的原因码 → 人话（三端都用这套文案，别再各写一句）
WHY_TEXT = {
    "key": "已配置密钥",
    "env": "使用环境变量 {env}",
    "none": "未配置密钥（可设置环境变量 {env}）",
    "no_key_env": "未配置密钥，环境变量 {env} 也未设置",
}


def _s(v):
    """安全转字符串：None -> ""，其它照 str（配置里可能是 int/bool）。"""
    return "" if v is None else str(v)


def _dict(v):
    return v if isinstance(v, dict) else {}


def _list(v):
    """容错取列表：真 list 原样；字符串化的列表（历史坏配置）尽力还原。"""
    if isinstance(v, (list, tuple)):
        return list(v)
    if isinstance(v, str) and v.strip().startswith("["):
        try:
            from .config_loader import coerce_structured
            got = coerce_structured(v.strip())
            if isinstance(got, list):
                return got
        except Exception:                                    # noqa: BLE001
            return []
    return []


def provider_env(slug):
    """厂商 → (key 环境变量名, 地址环境变量名)。未登记的厂商给 `XLLY_<SLUG>_API_KEY`。"""
    slug = _s(slug).strip().lower()
    if slug in ENV_NAMES:
        return ENV_NAMES[slug]
    up = "".join(c if c.isalnum() else "_" for c in slug).upper()
    return ("XLLY_%s_API_KEY" % up, "XLLY_%s_BASE_URL" % up)


def provider_slot(cfg, slug):
    """取 `[providers.<slug>]`；不是表时返回 {}（绝不返回 None）。"""
    provs = _dict(_dict(cfg).get("providers"))
    slot = provs.get(_s(slug))
    return slot if isinstance(slot, dict) else {}


def provider_slugs(cfg):
    """配置里出现过的 provider slug（含内置与自定义，去掉业务键）。"""
    provs = _dict(_dict(cfg).get("providers"))
    return [k for k, v in provs.items()
            if isinstance(v, dict) and k not in _NOT_PROVIDERS]


def provider_status(cfg, slug):
    """这个提供商现在能不能发请求。

    返回 {"ready", "why", "env", "base_url", "protocol", "label"}：
      · ready=True 且 why="key"  —— 配了密钥（provider 级）
      · ready=True 且 why="env"  —— 没配密钥，但环境变量在
      · ready=False 且 why="no_key_env" —— 两样都没有，`env` 给出该设哪个变量
    """
    slug = _s(slug).strip().lower()
    slot = provider_slot(cfg, slug)
    key_env, base_env = provider_env(slug)
    has_key = bool(_s(slot.get("api_key")).strip())
    has_env = bool(os.environ.get(key_env))
    if has_key:
        ready, why = True, "key"
    elif has_env:
        ready, why = True, "env"
    else:
        ready, why = False, "no_key_env"
    return {
        "slug": slug,
        "label": _s(slot.get("label")) or slug,
        "base_url": _s(slot.get("base_url")),
        "protocol": (_s(slot.get("protocol")).strip().lower() or "openai"),
        "env": key_env,
        "env_base": base_env,
        "env_present": has_env,
        "has_key": has_key,
        "ready": ready,
        "why": why,
    }


def model_key_slot(cfg, model_id):
    """取 `[model_keys.<模型 id>]`；不是表时返回 {}。"""
    keys = _dict(_dict(cfg).get("model_keys"))
    slot = keys.get(_s(model_id))
    return slot if isinstance(slot, dict) else {}


def model_usable(cfg, slug, model_id, model_name=""):
    """模型能不能用：返回 (ok, why, source)。

    source ∈ {"model_key", "provider_key", "env", ""} —— 界面可以据此显示
    "密钥来自哪里"，这对"我明明配了 key 为什么说没配"的排查很关键。

    [2026-10-28 兼容] `[model_keys]` 的键历史上既有**模型 id**也有**显示名**
    （老版本 `activate_with_key` 按名字写、`/models key` 按 id 写）。
    两种都要认，否则老用户"配好的 key"会被判成没配 —— 这正是"我明明配了
    key 却说未配置"的来源之一。先按 id，再按名字。
    """
    mid = _s(model_id).strip()
    if not mid:
        return False, "模型 id 为空", ""
    name = _s(model_name).strip()
    mk = model_key_slot(cfg, mid)
    if not bool(_s(mk.get("api_key")).strip()) and name and name != mid:
        mk = model_key_slot(cfg, name)
    if bool(_s(mk.get("api_key")).strip()):
        return True, "key", "model_key"
    st = provider_status(cfg, slug)
    if st["why"] == "key":
        return True, "key", "provider_key"
    if st["why"] == "env":
        return True, "env", "env"
    return False, "no_key_env", ""


def current_model(cfg):
    """当前模型：`[model_meta]` 是唯一真源；老配置回退到 `openai/ollama` 段。

    返回 {"provider", "id", "name"}；取不到时全是空串（不猜）。
    """
    cfg = _dict(cfg)
    meta = _dict(cfg.get("model_meta"))
    if _s(meta.get("id")).strip() or _s(meta.get("name")).strip():
        return {
            "provider": _s(meta.get("provider")).strip().lower() or "openai",
            "id": _s(meta.get("id")).strip(),
            "name": _s(meta.get("name")).strip() or _s(meta.get("id")).strip(),
        }
    prov = _s(cfg.get("provider")).strip().lower() or "openai"
    sec = _dict(cfg.get(prov))
    name = _s(sec.get("model")).strip()
    return {"provider": prov, "id": name, "name": name}


def _catalog_models(slug):
    """内置目录里该厂商的模型（拿不到就空列表，不抛）。"""
    try:
        from . import models_catalog as mc
        return [{"id": e.id, "name": e.name, "ctx": e.ctx, "out": e.out,
                 "vision": bool(e.vision), "custom": False}
                for e in mc.all_models(slug)]
    except Exception:                                        # noqa: BLE001
        return []


def _provider_declared_models(cfg, slug):
    """`[providers.<slug>].models`（字符串数组或表数组都认）。"""
    raw = _list(provider_slot(cfg, slug).get("models"))
    out = []
    for m in raw:
        if isinstance(m, dict):
            mid = _s(m.get("id") or m.get("name")).strip()
            if mid:
                out.append({"id": mid, "name": _s(m.get("name")) or mid,
                            "ctx": int(m.get("ctx") or 0),
                            "out": int(m.get("out") or 0),
                            "vision": bool(m.get("vision")), "custom": True})
        elif _s(m).strip():
            mid = _s(m).strip()
            out.append({"id": mid, "name": mid, "ctx": 0, "out": 0,
                        "vision": False, "custom": True})
    return out


def _custom_models(cfg, slug=None):
    """`[models.custom]` 兼容层：别名 -> 模型条目（可按 provider 过滤）。"""
    custom = _dict(_dict(_dict(cfg).get("models")).get("custom"))
    out = []
    for alias, row in custom.items():
        if not isinstance(row, dict):
            continue
        mid = _s(row.get("id") or row.get("name") or alias).strip()
        if not mid:
            continue
        prov = _s(row.get("provider")).strip().lower() or "custom"
        if slug is not None and prov != _s(slug).strip().lower():
            continue
        out.append({"id": mid, "name": _s(row.get("name")) or mid,
                    "ctx": int(row.get("ctx") or 0), "out": int(row.get("out") or 0),
                    "vision": bool(row.get("vision")), "custom": True,
                    "provider": prov, "alias": _s(alias)})
    return out


def models_of(cfg, slug):
    """该提供商下的模型：声明目录 + 内置目录 + 自定义层，按 id 去重（顺序优先声明）。

    每条都带 `usable` / `why` / `source`，界面直接照着渲染，不需要再判定。
    """
    slug = _s(slug).strip().lower()
    seen, out = set(), []
    for bucket in (_provider_declared_models(cfg, slug),
                   _catalog_models(slug),
                   _custom_models(cfg, slug)):
        for m in bucket:
            mid = _s(m.get("id")).strip()
            if not mid or mid in seen:
                continue
            seen.add(mid)
            ok, why, src = model_usable(cfg, slug, mid, m.get("name") or "")
            out.append({**m, "id": mid, "usable": ok, "why": why, "source": src})
    return out


def all_models(cfg, *, include_unconfigured=True):
    """所有模型（不分组），按 (当前优先, 可用优先, 提供商) 排序。"""
    cur = current_model(cfg)
    rows = []
    for g in groups(cfg):
        for m in g["models"]:
            row = {**m, "provider": g["slug"], "provider_label": g["label"]}
            if not include_unconfigured and not row["usable"]:
                continue
            rows.append(row)
    rows.sort(key=lambda r: (0 if r["id"] == cur["id"] else 1,
                             0 if r["usable"] else 1,
                             r["provider"], r["id"]))
    return rows


def groups(cfg):
    """按提供商分组列出模型（三端共用的"目录视图"）。

    分组来源 = 内置目录（`models_catalog.list_providers`）+ 配置里的 provider，
    顺序：有可用模型的在前，其次提供商名字母序 —— 稳定，不会每次刷新跳位。
    """
    cfg = _dict(cfg)
    labels = {}
    try:
        from . import models_catalog as mc
        for key, label, _base, _hint in mc.list_providers():
            labels[_s(key)] = _s(label) or _s(key)
    except Exception:                                        # noqa: BLE001
        pass
    for slug in provider_slugs(cfg):
        labels.setdefault(slug, _s(provider_slot(cfg, slug).get("label")) or slug)
    out, seen = [], set()
    for slug in labels:
        if slug in seen or slug in _NOT_PROVIDERS:
            continue
        seen.add(slug)
        st = provider_status(cfg, slug)
        ms = models_of(cfg, slug)
        declared = isinstance(_dict(_dict(cfg).get("providers")).get(slug), dict)
        if not ms and not declared:
            # 内置目录里一个模型都没有、配置里也没有该段：不列空组
            continue
        # 目录里的显示名优先（provider_status 的 label 只是配置段的兜底值）
        st = dict(st)
        st["label"] = labels.get(slug) or st.get("label") or slug
        out.append({**st, "is_custom": not (slug in ENV_NAMES),
                    "models": ms})
    out.sort(key=lambda g: (0 if any(m["usable"] for m in g["models"]) else 1,
                            g["slug"]))
    return out


def why_text(why, env=""):
    """原因码 → 人话（找不到就原样返回，别吞掉新原因）。"""
    tpl = WHY_TEXT.get(_s(why))
    if tpl is None:
        return _s(why)
    try:
        return tpl.format(env=env or "—")
    except Exception:                                        # noqa: BLE001
        return tpl


def usable_ids(cfg):
    """所有"现在能用"的模型 id（等价于旧的 `model_keys.configured_ids` 语义，
    但把 provider 级密钥与环境变量也算进来 —— 这就是之前不一致的根源）。"""
    return {m["id"] for m in all_models(cfg) if m["usable"]}


def set_provider_models(cfg, slug, ids):
    """把模型 id 列表写进 `[providers.<slug>].models`（不写盘，返回新 cfg）。"""
    provs = cfg.get("providers")
    if not isinstance(provs, dict):
        provs = {}
        cfg["providers"] = provs
    slot = provs.get(_s(slug))
    if not isinstance(slot, dict):
        slot = {}
        provs[_s(slug)] = slot
    slot["models"] = [_s(i).strip() for i in (ids or []) if _s(i).strip()]
    return cfg
