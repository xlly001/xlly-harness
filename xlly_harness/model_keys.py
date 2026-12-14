# -*- coding: utf-8 -*-
"""按模型分别保存 API Key / Base URL（`[model_keys]` 表）。

[2026-10-26 用户要求「所有模型都能配 key，设置里能看所有模型配 key」]
背景：`[openai]` 段只有一份 api_key，切模型时后一个覆盖前一个 —— 用户切回
老模型就得重新贴 key。这里按**模型 id**（接口真正认的那个值）各存一份。

存储约定（单一真源见 `config_loader` 的 MODEL_KEYS_SECTION 处理）：
  config.toml  :  [model_keys.<model_id>]  label = "..."   base_url = "..."
  secrets.toml :  [model_keys.<model_id>]  api_key = "..."（0600 权限）

为什么 key 在 secrets.toml 而不是 config.toml：
  项目既有纪律是「敏感字段只进 secrets.toml」（见 config_loader.save 对
  openai.api_key / providers.*.api_key 的处理）。api_key 若明文躺在
  config.toml，任何读取配置的调试输出/同步脚本都会带出去。

模型 id 与显示名是两个概念（见 models_catalog 模块头）：本表**只用 id**，
因为 id 是发请求那个值，也是 /v1/models 返回的 `id` 字段。
"""
from __future__ import annotations

from . import config_loader

#: config.toml / secrets.toml 里的表名
SECTION = "model_keys"

#: 单个模型的内存视图字段（缺省空串，调用方不用判 None）
_FIELDS = ("api_key", "base_url", "label")


def _norm(mid):
    return str(mid or "").strip()


def _blank():
    return {k: "" for k in _FIELDS}


def load_all(cfg=None):
    """读全部模型凭据：{model_id: {api_key, base_url, label}}。

    传 cfg 可复用一份已读到的配置（界面一次渲染里别重复读盘）。
    永远返回新 dict/list，调用方改了不会污染缓存。
    """
    if cfg is None:
        try:
            cfg = config_loader.load()
        except Exception:                                   # noqa: BLE001
            return {}
    raw = (cfg or {}).get(SECTION) if isinstance(cfg, dict) else None
    if not isinstance(raw, dict):
        return {}
    out = {}
    for mid, d in raw.items():
        if not isinstance(d, dict):
            continue
        mid = _norm(mid)
        if not mid:
            continue
        slot = out.setdefault(mid, _blank())
        for f in _FIELDS:
            v = d.get(f)
            if v:
                slot[f] = str(v)
    return out


def get(mid, cfg=None):
    """单个模型的凭据视图（没有就是全空字段）。**不返回明文 key 给界面**。"""
    return dict(load_all(cfg).get(_norm(mid)) or _blank())


def has_key(mid, cfg=None):
    """该模型是否单独存过 key。"""
    return bool(get(mid, cfg).get("api_key"))


def current_model_id(cfg=None):
    """当前生效模型对应的接口 id（`model_meta.id` 优先，其次按名字反查）。"""
    if cfg is None:
        try:
            cfg = config_loader.load()
        except Exception:                                   # noqa: BLE001
            return ""
    if not isinstance(cfg, dict):
        return ""
    meta = cfg.get("model_meta") or {}
    if isinstance(meta, dict) and meta.get("id"):
        return _norm(meta.get("id"))
    pk = str(cfg.get("provider") or "openai")
    sec = cfg.get("ollama" if pk == "ollama" else "openai") or {}
    name = str((sec or {}).get("model") or "")
    if not name:
        return ""
    try:
        from . import config as _c
        return _norm(_c.to_api_model(name))
    except Exception:                                       # noqa: BLE001
        return name


def _current_has_key(cfg):
    """当前模型现在能不能直接用（本地 ollama 不需要 key）。"""
    pk = str((cfg or {}).get("provider") or "openai")
    if pk == "ollama":
        return True
    sec = (cfg or {}).get("openai") or {}
    return bool(isinstance(sec, dict) and sec.get("api_key"))


def configured_ids(cfg=None):
    """现在能直接发请求的模型 id 集合（界面/下拉用它判断要不要拦）。

    两类都算「已配置」：
      1. `[model_keys]` 里单独存过 key 的；
      2. 当前模型（`openai.api_key` 有值，或 provider=ollama 不需要 key）。
    第二种是为了让「一直用手写在 [openai] 里的 key」的老用户不被新逻辑挡住。
    """
    if cfg is None:
        try:
            cfg = config_loader.load()
        except Exception:                                   # noqa: BLE001
            cfg = {}
    ids = {mid for mid, d in load_all(cfg).items() if d.get("api_key")}
    if _current_has_key(cfg):
        cur = current_model_id(cfg)
        if cur:
            ids.add(cur)
    return ids


def provider_has_key(cfg, pk):
    """该**厂商**段有没有可用 key（不要求是当前模型）。

    [2026-10-28 修·设置里"两个都配了 key 只显示一个"] 根因：`configured_ids`
    只把「当前模型」的 id 加进去（靠 `_current_has_key`），同厂商/其他厂商段里的
    key 完全没算。实测现场：`providers.deepseek / opencode / gemini` 三段都有
    35 字符的 key，但只有当前模型 `deepseek-flash` 被判成"已配置"，其余全显示
    "未配置"——明明能用。界面判断改成「模型单独配过 key」**或**「它所属厂商
    段有 key」。
    """
    pk = str(pk or "").strip()
    if not pk:
        return False
    if pk == "ollama":
        return True
    cfg = cfg or {}
    provs = cfg.get("providers") or {}
    if isinstance(provs, dict):
        d = provs.get(pk)
        if isinstance(d, dict) and d.get("api_key"):
            return True
    # 老用户的 key 可能只写在 [openai] 段里（当前 provider 别名）
    if pk == str(cfg.get("provider") or ""):
        sec = cfg.get("openai") or {}
        if isinstance(sec, dict) and sec.get("api_key"):
            return True
    return False


def is_configured(mid, cfg=None):
    """单个模型是否可直接用（单独配过 key，或是当前模型且有全局 key）。"""
    mid = _norm(mid)
    if not mid:
        return False
    if has_key(mid, cfg):
        return True
    return mid in configured_ids(cfg)


def masked(mid, cfg=None):
    """给界面/日志用的一句话状态：只有「已配置 / 未配置」，不含任何 key 片段。"""
    return "已配置 key" if has_key(mid, cfg) else "未配置 key"


#: [2026-10-28 修·真缺陷：用户的 DeepSeek key 被一整段聊天文本顶掉]
#: 现场：`[openai] api_key` / `[providers.deepseek] api_key` /
#: `[model_keys.deepseek-v4-pro] api_key` 三处同时被写成 1883 个汉字（一条助手
#: 回复），真 key 丢了。原因是 key 输入框没有任何校验，粘错一段话就原样落盘，
#: 而 `activate_with_key` 会把它同时写进三个凭据槽位。
#: 这里做**形状校验**（不联网、不猜真伪）：空串=清空放行；含空白/换行/控制字符、
#: 非 ASCII、或长度离奇的，一律拒绝并说清楚，避免把凭据槽写成垃圾。
MAX_KEY_LEN = 200


def validate_key(api_key):
    """校验一个 API Key 的形状。返回 (ok, 说明)。空串视为"清空"，放行。"""
    v = str(api_key or "").strip()
    if not v:
        return True, ""
    if len(v) > MAX_KEY_LEN:
        return False, ("这看起来不是 API Key：长度 %d（上限 %d），"
                       "像是粘进了整段文本。已拒绝写入，避免覆盖原有 key。"
                       % (len(v), MAX_KEY_LEN))
    bad_chars = [c for c in v if c.isspace() or ord(c) < 32 or ord(c) > 126]
    if bad_chars:
        return False, ("这看起来不是 API Key：含有空白/换行/非 ASCII 字符（%r）。"
                       "Key 是连续的一段可见 ASCII，请只粘贴 key 本身。"
                       % (bad_chars[0],))
    return True, ""

def save_key(mid, api_key, base_url="", label=""):
    """保存某模型的 key（可选一并存 base_url/label）。返回 (ok, 提示串)。

    提示串里**不含 key 明文**；只报模型名与「已设置」。
    """
    mid = _norm(mid)
    key = str(api_key or "").strip()
    if not mid:
        return False, "模型 id 不能为空"
    if not key:
        return False, "key 不能为空（留空不会覆盖已有 key）"
    _ok, _why = validate_key(key)
    if not _ok:
        return False, _why   # 形状不对就**不写**，别把凭据槽写成垃圾
    try:
        cfg = config_loader.load()
    except Exception as e:                                  # noqa: BLE001
        return False, "读不到配置：%s" % e
    sec = cfg.setdefault(SECTION, {})
    if not isinstance(sec, dict):
        sec = {}
        cfg[SECTION] = sec
    slot = sec.setdefault(mid, {})
    if not isinstance(slot, dict):
        slot = {}
        sec[mid] = slot
    slot["api_key"] = key
    if base_url:
        slot["base_url"] = str(base_url)
    if label:
        slot["label"] = str(label)
    try:
        if not config_loader.save(cfg):
            return False, "写入配置失败"
    except Exception as e:                                  # noqa: BLE001
        return False, "写入配置失败：%s" % e
    return True, "已保存 %s 的 key（已设置）" % (label or mid)


def forget(mid):
    """删掉某模型单独存的 key。返回 (ok, 提示串)。"""
    mid = _norm(mid)
    if not mid:
        return False, "模型 id 不能为空"
    try:
        cfg = config_loader.load()
        sec = cfg.get(SECTION)
        if not isinstance(sec, dict) or mid not in sec:
            return False, "没有为 %s 单独存过 key" % mid
        del sec[mid]
        if not config_loader.save(cfg):
            return False, "写入配置失败"
    except Exception as e:                                  # noqa: BLE001
        return False, "删除失败：%s" % e
    return True, "已删除 %s 的 key" % mid


def activate_with_key(mid, api_key, base_url="", label=""):
    """保存该模型 key，并把它设为当前模型（同步 `openai.*`，老路径立刻生效）。

    - 目录里认识的模型：走 `models_catalog.activate()`，兼容它既有的一整套
      model_meta / providers 凭据记忆 / ctx 记录逻辑。
    - 目录里没有的（用户只给了个 id）：直接写 `[openai]` 段 + model_meta。
    返回 (ok, 提示串)；提示串不含 key。
    """
    from . import models_catalog as mc

    mid = _norm(mid)
    if not mid:
        return False, "模型 id 不能为空"
    entry = mc.get_model(mid) or mc.get_model(label or "")
    name = str((entry.name if entry is not None else "") or label or mid)
    ok, msg = save_key(mid, api_key, base_url=base_url, label=name)
    if not ok:
        return False, msg
    if entry is not None:
        ok2, msg2 = mc.activate(entry, api_key=str(api_key or "").strip(),
                                base_url=base_url or "")
        if not ok2:
            return False, "key 已保存，但切换模型失败：%s" % msg2
        return True, "已保存 %s 的 key（已设置）并切为当前模型" % name
    # 目录外：直接写配置，语义与 mc.activate 对齐（存 name，id 进 model_meta）
    try:
        cfg = config_loader.load()
        sec = cfg.setdefault("openai", {})
        if not isinstance(sec, dict):
            sec = {}
            cfg["openai"] = sec
        cfg["provider"] = "openai"
        sec["api_key"] = str(api_key or "").strip()
        sec["model"] = name
        if base_url:
            sec["base_url"] = base_url
        cfg["model_meta"] = {
            "provider": "openai", "id": mid, "name": name,
            "ctx": 0, "out": 0, "vision": False, "source": "custom",
        }
        if not config_loader.save(cfg):
            return False, "key 已保存，但写当前模型失败"
    except Exception as e:                                  # noqa: BLE001
        return False, "key 已保存，但写当前模型失败：%s" % e
    return True, "已保存 %s 的 key（已设置）并切为当前模型" % name
