"""Web 前端专用 API：配置、预设、工具、图片。"""

import os
import base64
import uuid
from datetime import datetime

from ..i18n import t as _ti18n


UPLOAD_DIR = None


def _upload_dir():
    global UPLOAD_DIR
    if UPLOAD_DIR is None:
        from .. import config
        UPLOAD_DIR = os.path.join(config.ROOT_DIR, "uploads")
        os.makedirs(UPLOAD_DIR, exist_ok=True)
    return UPLOAD_DIR


# ── 模型目录（2026-10-01，对齐 TRAE 式选择器）────────────────
def models_catalog_api():
    """全厂商模型目录 + 当前选中，前端模型选择器的权威数据源。

    数据来自 models_catalog（内置目录 + 联网快照 + 用户自定义），按厂商分组
    （TRAE 式：模型是一等对象，服务商是它的属性）。current 只给 name——
    配置 openai.model 存的就是显示名，勾选判断以 name 为准；name->id 的
    转换仍由 config.to_api_model() 在发请求时做，双轨不泄漏进 UI。
    """
    from .. import config as cfgmod
    from .. import models_catalog as mc

    providers = []
    cur_name = (getattr(cfgmod, "MODEL", "") or "").strip()
    # [2026-10-05 性能修复] 自定义模型只算一次：原来在循环里对**每个厂商**各算一次，
    # 每次都读盘 config.toml（实测 16 个厂商合计 8.5ms / 请求）。
    custom = mc.custom_models()
    for key, label, _base, _hint in mc.list_providers():
        entries = mc.all_models(key, custom=custom)
        if not entries:
            continue
        providers.append({
            "key": key,
            "label": label,
            "models": [{
                "id": e.id,
                "name": e.name,
                "context_window": e.ctx,
                "max_output_tokens": e.out,
                "vision": e.vision,
                "source": e.source,
            } for e in entries],
        })
    cur_provider = ""
    for p in providers:
        if any(m["name"] == cur_name for m in p["models"]):
            cur_provider = p["key"]
            break
    return {"providers": providers, "current": {"name": cur_name, "provider": cur_provider}}


# ── 配置 ─────────────────────────────────────
def config_get():
    from .. import config_loader
    # [2026-10-26] 改用唯一脱敏真源 config_loader.redact()：原来只手工遮
    # openai.api_key，于是 [model_keys.<id>].api_key 与 [providers].*.api_key
    # 会**明文**随 /v1/web/config 回到界面/日志。redact 覆盖全部敏感路径。
    return config_loader.redact(config_loader.load())


def _apply_updates(cfg, updates, rejected=None):
    """把 {path: value} 写进 cfg（支持任意深度路径，如 permission.auto.enabled）。

    [2026-10-26 修] 原来只接受正好两段的路径，多段（带子表）的键会被静默
    skip —— 于是「权限与安全」下的自动审批子项（permission.auto.enabled /
    max_risk / dev / ……）点完保存毫无反应、config.toml 永远不改。现在沿路径
    逐级建嵌套 dict，末段赋值，深度不再受限。

    [2026-10-28 修·事故] 这里是 TUI / WebUI **所有**单键写入的公共落点
    （`POST /v1/web/config/set`），原先对「用字符串覆盖整张表」毫无防备：
    用户在设置里对着 `models.custom` / `mcp.servers` 敲一个字，整段就被替换成
    一个字符串（现场：`custom = "{'a': {...}}"`，自定义模型全部消失）。
    现在两条防线：
      1. 字符串若是 `{...}` / `[...]` 形态，先还原成 dict/list 再写；
      2. 原值是 dict / list-of-dict 时，拒绝用标量覆盖，并把原因写进 `rejected`。
    """
    from ..config_loader import coerce_structured
    for path, value in (updates or {}).items():
        parts = [p for p in str(path).split(".") if p]
        if not parts:
            continue
        # [2026-10-01 fix] TOML 没有 null：写入 None 会被序列化成字符串 "None"，
        # 之后 config.apply() 解析这个字段就抛 ValueError，整个保存接口随之断连。
        # 值缺失时直接跳过，不覆盖已有配置。
        if value is None:
            continue
        value = coerce_structured(value)
        # 类型推断（字符串 -> bool/int/float）
        if isinstance(value, str):
            lv = value.lower()
            if lv in ("true", "yes", "on"):
                value = True
            elif lv in ("false", "no", "off"):
                value = False
            else:
                try:
                    value = int(value)
                except ValueError:
                    try:
                        value = float(value)
                    except ValueError:
                        pass
        d = cfg
        for part in parts[:-1]:
            nxt = d.get(part)
            if not isinstance(nxt, dict):
                nxt = {}
                d[part] = nxt
            d = nxt
        leaf = parts[-1]
        old = d.get(leaf)
        # [2026-10-28] 结构判定看三处：当前值、默认值（含**空数组**/空表）、
        # 以及"表数组但眼下为空"的情况。只看当前值会漏掉 `mcp.servers = []`
        # ——默认空数组时一个标量就能把整段替换成字符串。
        from ..config_loader import DEFAULTS as _DEFAULTS
        dflt = _DEFAULTS
        for part in parts:
            dflt = (dflt or {}).get(part) if isinstance(dflt, dict) else None
        structured = (isinstance(old, (dict, list))
                      or isinstance(dflt, (dict, list)))
        if structured and not isinstance(value, (dict, list)):
            if rejected is not None:
                rejected.append({
                    "path": str(path),
                    "reason": _ti18n("web.err.structured_config"),
                })
            continue
        # [2026-10-28 新增·凭据形状闸] 现场：用户把一整段聊天文本粘进 API Key 框，
        # `[openai]` / `[providers.deepseek]` / `[model_keys.*]` 三处 api_key 同时
        # 被这 1883 个字覆盖，真 key 丢掉。Key 必须是连续的可见 ASCII，别的不写。
        if (str(leaf).endswith("api_key") and isinstance(value, str)
                and value.strip()):
            _bad = [ch for ch in value
                    if ch.isspace() or ord(ch) < 32 or ord(ch) > 126]
            if len(value) > 200 or _bad:
                if rejected is not None:
                    rejected.append({
                        "path": str(path),
                        "reason": _ti18n(
                            "web.err.api_key_invalid", n=len(value),
                            detail=(_ti18n("web.err.api_key_bad_chars")
                                    if _bad else "")),
                    })
                continue
        d[leaf] = value
    return cfg


def config_set(payload):
    from .. import config_loader, config as cfgmod
    cfg = config_loader.load()
    # [2026-10-14 修·审计发现] updates 传 list/str 时 `.items()` 抛
    # AttributeError -> 断连接。用 _as_dict 收敛（非 dict 视为空，接口照常返回）。
    from .routes_admin import _as_dict
    updates = _as_dict(payload.get("updates"))
    rejected = []
    _apply_updates(cfg, updates, rejected=rejected)
    if config_loader.save(cfg):
        cfgmod.apply(cfg)
        try:
            from ..llm.client import reset as _r
            _r()
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "server/routes_web:67")
        if rejected:
            # 有被拒的键：整体仍然保存（其余键已生效），但必须如实回传，
            # 否则界面会显示「已保存」而用户的结构化配置其实没动。
            return {"ok": True, "rejected": rejected,
                    "error": "; ".join(_ti18n("web.err.rejected_item",
                                              path=r["path"], reason=r["reason"])
                                       for r in rejected)}
        return {"ok": True}
    return {"error": _ti18n("web.err.save_failed")}, 500


def config_reload():
    from .. import config_loader, config as cfgmod
    cfg = config_loader.load()
    cfgmod.apply(cfg)
    try:
        from ..llm.client import reset as _r
        _r()
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "server/routes_web:80")
    return {"ok": True}


# ── 预设 ─────────────────────────────────────
def presets_list():
    from .. import config_loader
    items = config_loader.list_presets()
    return {"presets": [{"name": k, "label": l, "desc": d}
                        for k, l, d in items]}


def presets_apply(payload):
    from .. import config_loader, config as cfgmod
    name = payload.get("name", "")
    cfg = config_loader.load()
    ok, msg = config_loader.apply_preset(cfg, name)
    if not ok:
        return {"error": msg}, 400
    if not config_loader.save(cfg):
        return {"error": _ti18n("web.err.save_failed")}, 500
    cfgmod.apply(cfg)
    try:
        from ..llm.client import reset as _r
        _r()
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "server/routes_web:106")
    return {"ok": True, "message": msg}


# ── 工具 ─────────────────────────────────────
_LOADED = {"done": False}


def _ensure_tools_loaded():
    """幂等加载工具注册表（load_builtin 自身幂等）。"""
    if _LOADED["done"]:
        return
    try:
        from ..tools import load_builtin
        load_builtin()
        from ..tools import parallel, diagnostics  # noqa
        from ..tools import self_upgrade, plugin_dev  # noqa
        from ..tools import growth_tools, rag_tools  # noqa
        from ..tools import styled, plan, config_tools  # noqa
        from ..tools import discovery  # noqa
    except Exception as e:
        print(f"[routes_web] load_builtin 失败: {e}")
    _LOADED["done"] = True


def tools_status():
    _ensure_tools_loaded()
    from ..tools.registry import (list_names, list_all_names,
                                   _UNLOCKED, CORE_TOOLS, TOOL_MAP)
    active = set(list_names())
    out = []
    for name in sorted(list_all_names()):
        t = TOOL_MAP.get(name)
        desc = ""
        if t:
            try:
                # 从注册表读描述
                from ..tools.registry import TOOLS
                for ts in TOOLS:
                    if ts["function"]["name"] == name:
                        desc = ts["function"].get("description", "")
                        break
            except Exception as _e:
                from ..quiet import note as _qnote
                _qnote(_e, "server/routes_web:149")
        out.append({
            "name": name,
            "desc": desc[:120],
            "core": name in CORE_TOOLS,
            "unlocked": name in _UNLOCKED,
            "active": name in active,
        })
    return {"tools": out, "count": len(out),
            "active": len(active)}


def tools_unlock_all():
    _ensure_tools_loaded()
    from ..tools.registry import TOOL_MAP, CORE_TOOLS, unlock
    names = [n for n in TOOL_MAP.keys() if n not in CORE_TOOLS]
    new = unlock(names)
    return {"ok": True, "count": len(names), "new": new}


def tools_lock_all():
    _ensure_tools_loaded()
    from ..tools.registry import lock_all
    lock_all()
    return {"ok": True}


def tools_unlock(payload):
    _ensure_tools_loaded()
    names = payload.get("names") or []
    if not isinstance(names, list):
        return {"error": _ti18n("web.err.names_must_be_list")}, 400
    from ..tools.registry import unlock
    new = unlock(names)
    return {"ok": True, "new": new}


# ── 图片 ─────────────────────────────────────
def upload_image(payload):
    """接收 base64 图片，存到磁盘，返回 file_id 和 url。"""
    data = payload.get("data", "")
    _ = payload.get("name", "image.jpg")
    if not data:
        return {"error": _ti18n("web.err.data_required")}, 400
    # 剥离 data URI 前缀
    if "," in data[:100]:
        header, b64 = data.split(",", 1)
        # 记录 mime
        mime = "image/jpeg"
        if "image/png" in header:
            mime = "image/png"
        elif "image/webp" in header:
            mime = "image/webp"
        elif "image/gif" in header:
            mime = "image/gif"
    else:
        b64 = data
        mime = "image/jpeg"
    try:
        raw = base64.b64decode(b64)
    except Exception as e:
        return {"error": _ti18n("web.err.base64_failed", err=e)}, 400

    fid = uuid.uuid4().hex[:12]
    ext = mime.split("/")[-1]
    path = os.path.join(_upload_dir(), f"{fid}.{ext}")
    try:
        with open(path, "wb") as f:
            f.write(raw)
    except Exception as e:
        return {"error": _ti18n("web.err.write_failed", err=e)}, 500
    return {
        "ok": True,
        "id": fid,
        "path": path,
        "url": f"/v1/uploads/{fid}.{ext}",
        "mime": mime,
        "size": len(raw),
    }


def list_uploads():
    d = _upload_dir()
    if not os.path.isdir(d):
        return {"files": []}
    files = []
    for name in sorted(os.listdir(d), reverse=True)[:50]:
        p = os.path.join(d, name)
        if os.path.isfile(p):
            st = os.stat(p)
            files.append({
                "name": name,
                "size": st.st_size,
                "url": f"/v1/uploads/{name}",
                "mtime": datetime.fromtimestamp(st.st_mtime).isoformat(),
            })
    return {"files": files}


def serve_upload(filename):
    """返回 (bytes, mime) 给 HTTP 层。"""
    d = _upload_dir()
    p = os.path.join(d, os.path.basename(filename))
    if not os.path.isfile(p):
        return None, None
    ext = filename.rsplit(".", 1)[-1].lower()
    mime = {"jpg": "image/jpeg", "jpeg": "image/jpeg",
            "png": "image/png", "webp": "image/webp",
            "gif": "image/gif"}.get(ext, "application/octet-stream")
    with open(p, "rb") as f:
        return f.read(), mime


# ── 状态 ─────────────────────────────────────
def system_status():
    from .. import config, __version__
    from ..state import STATE
    from ..tools.registry import list_names, list_all_names
    return {
        "version": __version__,
        "model": config.MODEL,
        "vision_model": config.VISION_MODEL,
        "provider": config.PROVIDER,
        "provider_label": (config.CFG.get("provider_label")
                           if isinstance(config.CFG, dict) else ""),
        "session": STATE.get("session", "default"),
        "cwd": STATE.get("cwd", ""),
        "tokens": STATE.get("tokens", {}),
        "tools_active": len(list_names()),
        "tools_total": len(list_all_names()),
        "preset": config.CFG.get("current_preset", "balanced")
                  if isinstance(config.CFG, dict) else "balanced",
    }

# ── 厂商（provider）管理 ─────────────────────────────────────────
#: 内置厂商 → (key 环境变量, 地址环境变量)。界面用它们显示"留空使用环境认证"，
#: 并提示"未检测到环境变量"。没有登记的厂商走 `XLLY_<KEY>_API_KEY` 兜底。
def _env_pair(key):
    """厂商 → (key 环境变量, 地址环境变量)。

    [2026-10-28 P0] 这张表原来是**第二份**真源（TUI 另有一份判定，Web 这里一份），
    两边不一致就直接导致"设置里说已配置、选择器说没配"。现在统一问
    `model_state.provider_env()`：本模块只做转发，不再自己维护映射。
    """
    from .. import model_state as MS
    return MS.provider_env(key)


#: 支持的 API 协议（自定义厂商用）。真源同样在 `model_state.PROTOCOLS` ——
#: [2026-10-28] 这里只是转出，别再自己写一份（两处不一致就会"界面能选、后端不认"）。
from .. import model_state as _model_state  # noqa: E402

_PROTOCOLS = _model_state.PROTOCOLS

def providers_api():
    """厂商清单 = 内置目录 + config 里 `[providers.*]` 的自定义项。

    每条都带：base_url / protocol / key_hint / docs / 环境变量名与"是否已就绪"，
    让界面能如实提示「未检测到环境变量，请填写密钥」。密钥本身**不回传**，
    只回传 has_key，避免把 secrets.toml 的内容送进浏览器。
    """
    from .. import config_loader
    from .. import models_catalog as mc
    try:
        cfg = config_loader.load()
    except Exception:                                          # noqa: BLE001
        cfg = {}
    provs = cfg.get("providers") or {}
    out = []
    seen = set()
    for key, label, base, hint in mc.list_providers():
        info = mc.provider_info(key) or {}
        env_key, env_base = _env_pair(key)
        slot = provs.get(key) if isinstance(provs, dict) else None
        slot = slot if isinstance(slot, dict) else {}
        has_key = bool(str(slot.get("api_key") or "").strip())
        models = []
        try:
            for e in mc.all_models(key):
                models.append({"id": e.id, "name": e.name,
                               "ctx": e.ctx, "out": e.out,
                               "vision": e.vision, "source": e.source})
        except Exception:                                      # noqa: BLE001
            models = []
        out.append({
            "key": key, "label": label,
            "base_url": str(slot.get("base_url") or base or ""),
            "protocol": str(slot.get("protocol") or "openai"),
            "key_hint": hint, "docs": info.get("docs", ""),
            "env_key": env_key, "env_base": env_base,
            "env_key_present": bool(os.environ.get(env_key)),
            "env_base_present": bool(os.environ.get(env_base or "")),
            "has_key": has_key, "is_custom": False,
            "models": models,
        })
        seen.add(key)
    if isinstance(provs, dict):
        for key, slot in provs.items():
            if key in seen or not isinstance(slot, dict):
                continue
            env_key, env_base = _env_pair(key)
            out.append({
                "key": key,
                "label": str(slot.get("label") or key),
                "base_url": str(slot.get("base_url") or ""),
                "protocol": str(slot.get("protocol") or "openai"),
                "key_hint": "自定义厂商",
                "docs": "",
                "env_key": env_key, "env_base": env_base,
                "env_key_present": bool(os.environ.get(env_key)),
                "env_base_present": bool(os.environ.get(env_base or "")),
                "has_key": bool(str(slot.get("api_key") or "").strip()),
                "is_custom": True,
                "models": [],
            })
    return {"providers": out, "protocols": _PROTOCOLS}


_SLUG_RE = None


def provider_create(payload):
    """新建/更新一个自定义厂商（`[providers.<slug>]`）。返回 {ok, error}。"""
    global _SLUG_RE
    import re as _re
    from .. import config_loader
    from .. import model_keys as MK
    if _SLUG_RE is None:
        _SLUG_RE = _re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
    p = payload or {}
    slug = str(p.get("id") or p.get("slug") or "").strip().lower()
    name = str(p.get("name") or "").strip()
    base_url = str(p.get("base_url") or "").strip()
    protocol = str(p.get("protocol") or "openai").strip().lower()
    key = str(p.get("key") or p.get("api_key") or "").strip()
    if not _SLUG_RE.match(slug):
        return {"ok": False,
                "error": _ti18n("web.err.provider_id_invalid")}
    if not base_url:
        return {"ok": False, "error": _ti18n("web.err.api_url_required")}
    if not (base_url.startswith("http://") or base_url.startswith("https://")):
        return {"ok": False, "error": _ti18n("web.err.api_url_scheme")}
    if protocol not in _PROTOCOLS:
        return {"ok": False,
                "error": _ti18n("web.err.api_proto_unsupported",
                                kinds="、".join(_PROTOCOLS))}
    if key:
        _ok, _why = MK.validate_key(key)
        if not _ok:
            return {"ok": False, "error": _why}
    try:
        cfg = config_loader.load()
    except Exception as e:                                     # noqa: BLE001
        return {"ok": False, "error": _ti18n("web.err.read_config_failed", err=e)}
    provs = cfg.get("providers")
    if not isinstance(provs, dict):
        provs = {}
        cfg["providers"] = provs
    slot = provs.get(slug)
    if not isinstance(slot, dict):
        slot = {}
    slot["label"] = name or str(slot.get("label") or slug)
    slot["base_url"] = base_url
    slot["protocol"] = protocol
    if key:
        slot["api_key"] = key
    provs[slug] = slot
    try:
        ok = config_loader.save(cfg)
    except Exception as e:                                     # noqa: BLE001
        return {"ok": False, "error": _ti18n("web.err.write_config_failed", err=e)}
    if not ok:
        return {"ok": False, "error": _ti18n("web.err.write_config_failed_log")}
    return {"ok": True, "provider": {"key": slug, "label": slot["label"],
                                     "base_url": base_url,
                                     "protocol": protocol,
                                     "has_key": bool(
                                         str(slot.get("api_key") or "").strip())}}


def models_fetch(payload):
    """用给定 key/地址拉厂商真实模型列表（stdlib 实现，不引第三方）。

    返回 {ok, models:[{id,name}], error?}。
    """
    import json as _json
    import urllib.request as _rq
    from .. import model_keys as MK
    p = payload or {}
    base_url = str(p.get("base_url") or "").strip().rstrip("/")
    key = str(p.get("key") or "").strip()
    protocol = str(p.get("protocol") or "openai").strip().lower()
    if not base_url:
        return {"ok": False, "error": _ti18n("web.err.api_url_first")}
    if key:
        _ok, _why = MK.validate_key(key)
        if not _ok:
            return {"ok": False, "error": _why}
    url = base_url + ("/models" if protocol != "anthropic" else "/models")
    req = _rq.Request(url, headers={
        "Authorization": "Bearer " + key if key else "",
        "anthropic-version": "2023-06-01",
    } if key else {"anthropic-version": "2023-06-01"})
    try:
        with _rq.urlopen(req, timeout=12) as r:
            raw = r.read().decode("utf-8", "replace")
    except Exception as e:                                     # noqa: BLE001
        return {"ok": False, "error": _ti18n("web.err.fetch_models_failed", err=e)}
    try:
        data = _json.loads(raw)
    except Exception:                                          # noqa: BLE001
        return {"ok": False, "error": _ti18n("web.err.not_json", snippet=raw[:120])}
    rows = data.get("data") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        rows = data if isinstance(data, list) else []
    models = []
    for m in rows:
        if isinstance(m, dict):
            mid = str(m.get("id") or m.get("name") or "").strip()
            if mid:
                models.append({"id": mid, "name": str(m.get("name") or mid)})
        elif isinstance(m, str) and m.strip():
            models.append({"id": m.strip(), "name": m.strip()})
    return {"ok": True, "models": models[:200], "count": len(models)}

def models_add(payload):
    """把一个模型 ID 登记进目录（写 `[models.custom]`），供模型选择器显示。

    界面上的「＋ 添加模型」走这里：厂商目录可以联网拉，但中转站/自部署的
    模型 ID 往往不在任何目录里，用户得能手动登记一个。
    """
    from .. import models_catalog as mc
    from .. import model_keys as MK
    p = payload or {}
    mid = str(p.get("id") or p.get("model_id") or "").strip()
    name = str(p.get("name") or "").strip() or mid
    provider = str(p.get("provider") or "custom").strip().lower() or "custom"
    base_url = str(p.get("base_url") or "").strip()
    key = str(p.get("key") or p.get("api_key") or "").strip()
    if not mid:
        return {"ok": False, "error": _ti18n("web.err.model_id_required")}
    if len(mid) > 120 or any(ch.isspace() for ch in mid):
        return {"ok": False, "error": _ti18n("web.err.model_id_invalid")}
    if key:
        _ok, _why = MK.validate_key(key)
        if not _ok:
            return {"ok": False, "error": _why}
    ok, msg = mc.save_custom(name=name, model_id=mid, provider=provider,
                             base_url=base_url)
    if not ok:
        return {"ok": False, "error": msg}
    if key:
        _ok2, _msg2 = MK.save_key(mid, key, base_url=base_url, label=name)
        if not _ok2:
            return {"ok": False, "error": _ti18n("web.err.model_key_save_failed",
                                                 err=_msg2)}
    return {"ok": True, "message": msg}