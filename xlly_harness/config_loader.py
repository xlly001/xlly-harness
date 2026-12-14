"""配置加载/保存。敏感字段独立存 secrets.toml。"""

# [2026-10-11 修] 这个作用域里用了 _qnote(_e, ...) 但没绑定它 ——
# except 真触发时就是 NameError（静态扫描抓到 29 处，全在这一类）。
try:
    from .quiet import note as _qnote
except Exception:                                    # pragma: no cover
    def _qnote(*_a, **_k):
        return None

import os
import sys
import threading
try:
    import fcntl
except Exception:
    fcntl = None
from . import config as _c, logger

# [2026-09-28 fix] 删除 smart_effort：4 处逐字重复且全项目零调用的死代码。


if sys.version_info >= (3, 11):
    import tomllib                    # 3.11+ 内置，零依赖
else:                                 # 3.10：tomli 是可选依赖，惰性导入（见 _toml_parser）
    tomllib = None

#: tomli 探测结果缓存：_TOMLI_TRIED=True 时 _TOMLI 就是结论（模块或 None）
_TOMLI_TRIED = False
_TOMLI = None


def _toml_parser():
    """取 TOML 解析器：3.11+ 用内置 ``tomllib``；更老版本用可选依赖 ``tomli``；都没有返回 None。

    硬约束（全仓一致）：第三方库只能在**函数体内** import，并统一经
    ``optional_deps.available`` 判断 —— 所以 ``tomli`` 不能出现在模块顶层：
    缺库机器上整个包会 import 失败。``XLLY_NO_OPTIONAL=1`` 时 tomli 视为不可用
    （表现与「没装 tomli」一致：告警并退回内置默认值）。
    """
    global _TOMLI_TRIED, _TOMLI
    if tomllib is not None:                       # 3.11+ 内置
        return tomllib
    if _TOMLI_TRIED:
        return _TOMLI
    _TOMLI_TRIED = True
    mod = None
    _disabled = False
    try:
        from .optional_deps import available, disabled
        _disabled = bool(disabled())
        if available("tomli"):
            import tomli as mod                  # 函数内 import：第三方库纪律
    except Exception:                             # pragma: no cover - 防御
        mod = None
    if mod is None and not _disabled:
        # 兜底：包外/老环境里 optional_deps 不可用时直接试一次 import。
        try:
            import tomli as mod
        except Exception:
            mod = None
    _TOMLI = mod
    return mod

#: 「没有 TOML 解析器」这件事只喊一次（见 _warn_no_toml）
_NO_TOML_WARNED = False

# [2026-10-27 第二十七刀] 路径/数据表下沉到 `config_data`，预设逻辑下沉到
# `config_presets`（A2：config_loader 1895 → ≤1200）。这里保留同名重导出。
from .config_data import CONFIG_PATH, SECRETS_PATH  # noqa: E402


# 并发保护：set_config 是"读-改-写"，多个调用并行会互相覆盖。
# 这里用进程内锁 + 文件锁把整段操作串行化。
_CONFIG_LOCK = threading.RLock()


def _lock_file():
    return os.path.join(_c.ROOT_DIR, ".config.lock")


# ══════════════════════════════════════════════════════════════
# 结构被写成字符串的「还原层」（2026-10-28 事故后新增）
# ══════════════════════════════════════════════════════════════
# 事故：dict 被 str()/JSON 文本写进 TOML 成了字符串，读回来整段配置"消失"。
# 处理原则：写入边界负责还原成结构，读边界兜底一次，历史坏文件自愈。
def coerce_structured(v):
    """把「容器被写成字符串」的值还原成 dict/list；还原不了原样返回。"""
    if not isinstance(v, str):
        return v
    s = v.strip()
    if not s or s[0] not in "{[":
        return v
    try:
        import ast
        parsed = ast.literal_eval(s)          # 手工/`str(dict)` 写出来的 Python repr
    except Exception:
        parsed = None
    if parsed is None:
        try:
            import json
            parsed = json.loads(s)            # JSON 文本
        except Exception:
            return v
    return parsed if isinstance(parsed, (dict, list)) else v


# 哪些配置段的值必须是「表」：历史坏文件就靠这张表自愈。
_STRUCT_SECTIONS = ("providers", "model_keys")


def as_list(v):
    """把配置里的「列表」读成真列表 —— 字符串不许被当成字符序列。

    现场：`mcp.servers = "[]"` 时 `list("[]")` 得到两个字符组成的列表，
    再"新增服务器"就把这两个字符写回配置，MCP 配置彻底损坏。
    读路径统一走这里：JSON/repr 能还原就还原、逗号分隔的按项切、
    None → []、单值包成一项。
    """
    if v is None:
        return []
    if isinstance(v, (list, tuple, set)):
        return list(v)
    if isinstance(v, str):
        s = v.strip()
        if not s:
            return []
        new = coerce_structured(s)
        if isinstance(new, list):
            return new
        return [x.strip() for x in s.replace("，", ",").split(",") if x.strip()]
    return [v]

def normalize_structured(cfg):
    """就地修正「本该是表/数组、却被写成字符串」的配置项，返回修正过的路径列表。

    [2026-10-28 第二次扩展] 改成**按 DEFAULTS 的结构驱动**：默认值是 dict/list 的键、
    实际值却是字符串时统一尝试还原；历史坏文件（permission.auto / mcp.servers 等）
    自愈，不必再补名单。
    """
    fixed = []
    if not isinstance(cfg, dict):
        return fixed

    def _fix(container, key, default_val, path):
        if not isinstance(container, dict):
            return None
        cur = container.get(key)
        if not isinstance(cur, str):
            return cur
        new = coerce_structured(cur)
        if isinstance(new, (dict, list)):
            container[key] = new
            fixed.append(path)
            return new
        return cur

    def _merge_double_written(node, dflt):
        """处理「整段被当成一个键又写了一遍」的损坏（如 [permission.auto] 下多出
        auto = "{...}"，真值被塞进同名键、子项静默失效）。只在多余键解析出的 dict
        键集是本节默认键的子集时才并入，避免误伤用户自定义键。"""
        if not isinstance(node, dict) or not isinstance(dflt, dict):
            return
        for key in list(node.keys()):
            if key in dflt:
                continue
            raw = node[key]
            if not isinstance(raw, str):
                continue
            parsed = coerce_structured(raw)
            if not isinstance(parsed, dict) or not parsed:
                continue
            if not set(parsed).issubset(set(dflt)):
                continue
            for k2, v2 in parsed.items():
                # 关键：如果该键当前仍是**默认值**（说明被损坏值覆盖后只剩默认），
                # 必须用解析出来的真值盖回去；用户自己改过的值（!= 默认）保留。
                if k2 not in node or node.get(k2) == dflt.get(k2):
                    node[k2] = v2
            del node[key]
            fixed.append(key + "（整段重复写入，已并入本节）")

    def _walk(node, dflt, prefix):
        if not isinstance(node, dict) or not isinstance(dflt, dict):
            return
        for key, dval in dflt.items():
            path = prefix + key
            if isinstance(dval, (dict, list)):
                cur = _fix(node, key, dval, path)
                if isinstance(dval, dict) and isinstance(cur, dict):
                    _merge_double_written(cur, dval)
                    _walk(cur, dval, path + ".")
            # 表数组（如 mcp.servers=[{...}]）：外层修好即可，项内不再逐字段比对

    _walk(cfg, DEFAULTS, "")

    # 兜底：DEFAULTS 没登记、但历史确实出过事的结构段
    models = cfg.get("models")
    if isinstance(models, dict) and isinstance(models.get("custom"), str):
        new = coerce_structured(models["custom"])
        if isinstance(new, dict):
            models["custom"] = new
            fixed.append("models.custom")
    for sec in ("providers", "model_keys"):
        d = cfg.get(sec)
        if not isinstance(d, dict):
            continue
        for k, v in list(d.items()):
            if isinstance(v, str):
                new = coerce_structured(v)
                if isinstance(new, dict):
                    d[k] = new
                    fixed.append("%s.%s" % (sec, k))
    return fixed

def set_value(section, key, value):
    """原子地设置单个配置项并落盘。
    返回 (ok, old, err)。err 非空表示出错。"""
    with _CONFIG_LOCK:
        lf = None
        try:
            if fcntl is not None:
                try:
                    lf = open(_lock_file(), "w")
                    fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
                except Exception:
                    lf = None
            cfg = load()
            if section not in cfg or not isinstance(cfg.get(section), dict):
                return False, None, f"无此配置段：{section}"
            old = cfg[section].get(key, "(未设置)")
            # [2026-11-07 修·B7] 占位符是「不可用的遮罩值」，写进去就会覆盖真
            # 密钥（历史事故：export_config -> import_config 回灌）。这里一处
            # 拦截，覆盖 set_config / import_config / 其他所有写入方。
            _ph = find_placeholders(value)
            if _ph:
                return (False, old,
                        "%s.%s 的值是脱敏占位符（%s），不是真实配置；"
                        "请重新提供真实值后再写入"
                        % (section, key, ", ".join(_ph[:3])))
            # [2026-10-28] 整个 dict 被 `str()` 成文本传进来时还原成结构再写，
            # 否则 TOML 里就成了字符串，读回来整段配置"消失"（见上面长注释）。
            value = coerce_structured(value)
            if not isinstance(value, (dict, list)):
                dflt = (DEFAULTS.get(section) or {})
                dflt = dflt.get(key) if isinstance(dflt, dict) else None
                if isinstance(old, dict) or isinstance(dflt, (dict, list)):
                    return (False, old,
                            f"{section}.{key} 是结构（表/数组），不能当字符串写；"
                            f"要整段替换请传 dict/list，要改单项请用对应子键")
                # [2026-11-10 新增·类型闸] 数值/布尔键写入非对应类型时，
                # config.apply 会**静默回退默认值**（实测 `max_steps="abc"`
                # 运行时仍是 60），而 CLI 已经回了「写入成功」——用户以为生效，
                # 实际被忽略。校验逻辑在 config_value_guard（本文件行数预算）。
                from .config_value_guard import coerce_scalar as _coerce
                _ok_v, _val = _coerce(section, key, value, dflt)
                if not _ok_v:
                    return (False, old, _val)
                value = _val
            # [2026-10-28] api_key 形状闸：现场是用户把一整段聊天文本粘进 Key 框，
            # 结果 `[openai]` / `[providers.deepseek]` / `[model_keys.*]` 三处凭据
            # 同时被这 1883 个字覆盖，真 key 丢掉。这里写盘前拦一道。
            if str(key).endswith("api_key") and isinstance(value, str) and value.strip():
                _bad = [c for c in value if c.isspace() or ord(c) < 32 or ord(c) > 126]
                if len(value) > 200 or _bad:
                    return (False, old,
                            f"{section}.{key} 看起来不是 API Key（长度 {len(value)}、"
                            f"含{'空白/换行/非 ASCII' if _bad else '超长文本'}）；"
                            f"已拒绝写入，避免覆盖原有凭据")
            cfg[section][key] = value
            ok = save(cfg)
            return ok, old, None
        finally:
            if lf is not None:
                try:
                    fcntl.flock(lf.fileno(), fcntl.LOCK_UN)
                    lf.close()
                except Exception as _e:
                    from .quiet import note as _qnote
                    _qnote(_e, "config_loader:59")

# 敏感字段列表：section, key
SENSITIVE_PATHS = [
    ("openai", "api_key"),
    ("vault", "password"),
]

# [2026-09-30] 按厂商分别记忆凭据：所有 OpenAI 兼容厂商共用 [openai] 一段，
# 切厂商会覆盖 key，故按厂商 key 单独存一份，切换时自动回填。
PROVIDER_CREDS_SECTION = "providers"

# [2026-10-26] 按**模型 id** 各存一份凭据：label/base_url 在 config.toml，
# api_key 在 secrets.toml（save/load 负责搬）；与 providers 同一套纪律。
MODEL_KEYS_SECTION = "model_keys"


# [2026-11-07] 遮罩实现移到 config_masks（本文件已逼近 1200 行门禁），这里
# re-export，调用方仍然 `from config_loader import mask_secret / redact`，
# 脱敏实现仍只有一份。`redact` 留在本文件是因为它依赖 SENSITIVE_PATHS/_deep_copy。
from .config_masks import (                      # noqa: E402
    REDACTED_PREFIX, find_placeholders, is_placeholder, is_secret_key,
    mask_secret, mask_value as _masked, redact_tree as _redact_tree,
)


def redact(cfg, mark=False):
    """返回一份脱敏副本（脱敏唯一出口）。

    [2026-09-30 fix] load() 合并 secrets 后，任何把 cfg 丢给模型/前端/日志处
    必须先过此函数，避免明文 key 回灌上下文与日志。
    [2026-11-07] 新增 mark：导出物给遮罩值加 REDACTED_PREFIX，让「遮罩值」和
    「真值」在文件里形态不同，导入侧据此拒绝回灌。
    """
    out = _deep_copy(cfg)
    for sec, key in SENSITIVE_PATHS:
        d = out.get(sec)
        if isinstance(d, dict) and d.get(key):
            d[key] = _masked(d[key], mark)
    _redact_tree(out, mark)
    return out


def remember_provider_creds(provider, api_key="", base_url=""):
    """把某厂商的 key/base_url 记到 [providers][<provider>]，供以后切回来。

    只写非空字段，避免用空值抹掉已存的 key。
    返回 True/False 表示是否写入成功。
    """
    pk = str(provider or "").strip()
    if not pk:
        return False
    try:
        cfg = load()
        provs = cfg.setdefault(PROVIDER_CREDS_SECTION, {})
        if not isinstance(provs, dict):
            provs = {}
            cfg[PROVIDER_CREDS_SECTION] = provs
        slot = provs.setdefault(pk, {})
        if not isinstance(slot, dict):
            slot = {}
            provs[pk] = slot
        if api_key:
            slot["api_key"] = str(api_key)
        if base_url:
            slot["base_url"] = str(base_url)
        return bool(save(cfg))
    except Exception as _e:
        from .quiet import note as _qnote
        _qnote(_e, "config_loader:remember_provider_creds")
        return False


def recall_provider_creds(provider):
    """取回某厂商存过的凭据，返回 (api_key, base_url)。没有则空串。"""
    pk = str(provider or "").strip()
    if not pk:
        return "", ""
    try:
        cfg = load()
        slot = ((cfg.get(PROVIDER_CREDS_SECTION) or {}).get(pk) or {})
        if not isinstance(slot, dict):
            return "", ""
        return str(slot.get("api_key") or ""), str(slot.get("base_url") or "")
    except Exception as _e:
        from .quiet import note as _qnote
        _qnote(_e, "config_loader:recall_provider_creds")
        return "", ""

from .config_data import (  # noqa: E402
    CONFIG_PATH, SECRETS_PATH, DEFAULTS, TOOL_TIERS, PRESETS, PRESET_ALIAS,
)

# ── [2026-10-27 第二十七刀] 工具档位/预设数据与预设应用逻辑已下沉到
#   config_data.py / config_presets.py（A2：1895 → ≤1200 行）。本文件只保留重导出。
from .config_presets import (  # noqa: E402
    list_presets, DEFAULT_STEP_SCALING, PLATFORM_STEP_KEYS, device_kind,
    step_scaling_map, platform_step_scale, scale_steps, log_step_gate,
    apply_preset,
)


# ── 内部工具 ─────────────────────────────────
def _merge(base, override):
    out = dict(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def _ensure_secrets_file():
    """首次访问时创建空 secrets.toml 并设权限。"""
    if os.path.exists(SECRETS_PATH):
        return
    try:
        with open(SECRETS_PATH, "w", encoding="utf-8") as f:
            f.write(
                "# XLLY 敏感配置（勿上传/分享/提交到版本库）\n"
                "# 此文件在部署到新环境时自动生成，请手动填入 API key。\n"
                "# 文件权限已设为 600（仅本用户可读写）。\n"
                "\n"
                "[openai]\n"
                "api_key = \"\"\n"
            )
        try:
            _apply_mode(SECRETS_PATH, 0o600)
        except Exception as _e:
            from .quiet import note as _qnote
            _qnote(_e, "config_loader:215")
    except Exception as _e:
        from .quiet import note as _qnote
        _qnote(_e, "config_loader:217")


def _load_secrets():
    _ensure_secrets_file()
    if not os.path.exists(SECRETS_PATH) or _toml_parser() is None:
        return {}
    # [2026-10-02 废除加密] 只读明文，失败返回空 dict（绝不崩），缺 Key 引导由
    # ensure_api_key() 负责。[2026-10-18] 改走 _toml_load_path 以兼容 UTF-8 BOM。
    return _toml_load_path(SECRETS_PATH)


def _toml_dumps(cfg):
    lines = []

    def _val(v):
        if isinstance(v, bool):
            return "true" if v else "false"
        if isinstance(v, (int, float)):
            return str(v)
        if isinstance(v, (list, tuple)):
            # [2026-09-30 fix] 数组直接序列化成 TOML 数组，避免被 str() 成 repr
            # 字符串（如 `deny_tools` 读回变字符串而非列表）。
            return "[" + ", ".join(_val(x) for x in v) + "]"
        return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'

    def _key(k):
        """TOML 键：裸键只允许 A-Za-z0-9_-，否则加引号。

        [2026-10-26 修] model_id 带点/斜杠（gpt-4.1、openai/gpt-4o）时原写法
        会被解析成多层嵌套表、键名变形；统一加引号后往返一致，普通键不变。
        """
        s = str(k)
        if s and all(ch.isalnum() and ch.isascii() or ch in "-_" for ch in s):
            return s
        return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'

    def _emit(d, prefix=""):
        for k, v in d.items():
            # [2026-10-16 修] None 在 TOML 无对应写法，原会写成字符串"None"导致类型
            # 被悄悄改掉；语义应为「未设置=不写」，故直接跳过。
            if v is None:
                continue
            if not isinstance(v, dict):
                lines.append(f"{_key(k)} = {_val(v)}")
        for k, v in d.items():
            if isinstance(v, dict):
                lines.append(f"\n[{prefix}{_key(k)}]")
                _emit(v, prefix=f"{prefix}{_key(k)}.")

    _emit(cfg)
    return "\n".join(lines) + "\n"


def _apply_mode(path, mode):
    """给刚落盘的文件设权限，返回 (ok, detail)。

    [2026-10-20 0.34 A.4] 0o600 一律走平台适配器 secure_file()：POSIX 走 chmod，
    Windows 走 icacls 断继承（直接 os.chmod 在 Windows 上对密钥文件等于没生效）。
    """
    if int(mode) == 0o600:
        try:
            from .platforms import get_platform_adapter
            return get_platform_adapter().secure_file(path)
        except Exception as _e:                                  # noqa: BLE001
            from .quiet import note as _qnote
            _qnote(_e, "config_loader:secure_file")
    try:
        os.chmod(path, mode)
        return (True, "chmod %o" % int(mode))
    except Exception as _e:
        from .quiet import note as _qnote
        _qnote(_e, "config_loader:262")
        return (False, str(_e))


def _write_file(path, text, chmod=None):
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        if chmod is not None:
            _apply_mode(path, chmod)
        return True
    except Exception as e:
        logger.error("写入失败 %s: %s" % (path, e))
        return False


# ── 配置写盘后的广播（缓存失效等）─────────────────────────────
# [2026-10-16 新增] 「唯一的写盘成功处」广播一次：reset_config_cache() 全仓无调用者，
# 改配置后当前进程不生效、需重启。核心不 import CLI，由 CLI 侧注册回调。
_SAVED_HOOKS = []


def on_config_saved(fn):
    """注册"配置写盘成功后"的回调（缓存失效等）。返回是否新注册。"""
    if callable(fn) and fn not in _SAVED_HOOKS:
        _SAVED_HOOKS.append(fn)
        return True
    return False


def _notify_saved():
    """广播一次。回调出错只记账，**绝不影响写盘结果**（缓存坏了不能拖累保存）。"""
    for fn in list(_SAVED_HOOKS):
        try:
            fn()
        except Exception as _e:                                 # noqa: BLE001
            from .quiet import note as _qnote
            _qnote(_e, "config_loader:on_config_saved")


def _deep_copy(d):
    import copy
    return copy.deepcopy(d)


# ── 最小化落盘（[2026-10-05 修 · P0]）──────────────
# 病根：save() 原把整份合并配置写进 config.toml，每个 DEFAULTS 键都被"显式化"，
# 导致 load() 预设补缺失效、current_preset 退化成纯标签（实测：high 预设 8000、
# 落盘后变 4000，闸门按比 low 还紧的值切，且无声）。修法：只写与 DEFAULTS 的差异，
# 没动过的键不落盘（预设能补进来），真改过的键落盘（尊重用户）。
_MISSING = object()


def _diff_from_defaults(base, cur):
    """递归求 cur 相对 base 的差异；无差异返回 _MISSING。

    base 里没有的键一律保留（例如 [providers.deepseek]、[models.custom]）。
    """
    if isinstance(cur, dict):
        if not isinstance(base, dict):
            return cur or _MISSING
        out = {}
        for k, v in cur.items():
            d = _diff_from_defaults(base.get(k, _MISSING), v)
            if d is not _MISSING:
                out[k] = d
        return out or _MISSING
    if base is _MISSING:
        # DEFAULTS 没声明过这个键 —— 用户加的，保留；但空值不写
        return cur if cur not in (None, "", [], {}) else _MISSING
    try:
        if cur == base:
            return _MISSING
    except Exception as _e:
        _qnote(_e, "config_loader.py:1014")
    return cur


def _effective_baseline(cfg):
    """「什么都不写的话，本该得到什么」= DEFAULTS + 当前预设 + 平台缩放。

    [2026-10-05] 不能只拿 DEFAULTS 当基准：预设值（如 high=12000 ≠ DEFAULTS=4000）
    只对 DEFAULTS 求差会被写进 config.toml，落盘后 load() 预设补缺失效、预设被冻住。
    正确基准 = 假设用户什么都没写时最终会得到的值，只有用户真正的覆盖才落盘。
    """
    base = _deep_copy(DEFAULTS)
    name = (cfg.get("current_preset") or "").strip().lower()
    name = PRESET_ALIAS.get(name, name)
    preset = PRESETS.get(name)
    if isinstance(preset, dict):
        for sec, vals in preset.items():
            if sec in ("label", "desc") or not isinstance(vals, dict):
                continue
            dst = base.setdefault(sec, {})
            if isinstance(dst, dict):
                dst.update(vals)
        # 步数键按当前设备缩放 —— 缩放后的值才是"本该得到的值"
        try:
            ag = base.get("agent")
            if isinstance(ag, dict):
                scale_steps(ag, cfg or base)
        except Exception as _e:
            from .quiet import note as _qnote
            _qnote(_e, "config_loader:_effective_baseline:scale")
    return base


def _minimal_cfg(cfg):
    """把一份完整配置压成「只含与『默认+预设』不同的部分」。

    也就是**只留用户真正的覆盖**。
    """
    d = _diff_from_defaults(_effective_baseline(cfg or {}), cfg or {})
    return {} if d is _MISSING else d


# ── 公共 API ─────────────────────────────────
#: 最近一次 load() 发现的问题（路径 + 原因），给 /health、启动日志、诊断用。
#: [2026-10-18 新增] 起因：`[budget]` 段重复写两遍让 tomllib 抛错、读取处吞成 {}、
#: 整份配置静默回默认（goal_selfdrive=False、轮数=20、白跑 265s）。与 BOM 同类失败。
_LOAD_WARNINGS = []


def load_warnings():
    """最近一次 load() 期间发现的问题（空列表表示干净）。"""
    return list(_LOAD_WARNINGS)


def _toml_load_path(path):
    """读一个 TOML 文件（**容忍 UTF-8 BOM**），失败返回 {}。

    [2026-10-18 修·静默失效] Windows 记事本存文件带 UTF-8 BOM（EF BB BF），tomllib
    遇 BOM 直接抛错、原读取处吞成 {}，整份配置静默作废（用户改动全不生效、界面正常）。
    这里剥掉 BOM 再解析并留审计。真语法错误仍回默认，但须记 _LOAD_WARNINGS 让用户可见。
    """
    if not path or _toml_parser() is None or not os.path.exists(path):
        return {}
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as _e:
        from .quiet import note as _qnote
        _qnote(_e, "config_loader:toml_read")
        _LOAD_WARNINGS.append("读不了配置文件 %s：%s" % (path, _e))
        return {}
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
        try:
            from .quiet import note as _qnote
            _qnote(RuntimeError("配置文件带 UTF-8 BOM，已兼容读取：%s" % path),
                   "config_loader:bom")
        except Exception:                                        # noqa: BLE001
            pass
    try:
        return _toml_parser().loads(raw.decode("utf-8")) or {}
    except Exception as _e:
        from .quiet import note as _qnote
        _qnote(_e, "config_loader:toml_parse")
        # 这条必须让**用户**看到：语法错误的配置文件等于没配，但原来毫无提示。
        _LOAD_WARNINGS.append(
            "配置文件解析失败，已按内置默认值运行（你的设置都不生效）：%s：%s"
            % (path, str(_e).splitlines()[0][:200] if str(_e) else "未知错误"))
        return {}


def _read_toml(path):
    """读一个 toml 文件，失败返回 {}（容忍 BOM，见 `_toml_load_path`）。"""
    return _toml_load_path(path)


def overlay_path(workspace="", session=""):
    """会话级配置覆盖文件路径。

    [2026-10-02] 不同会话不同配置互不干扰：基础 config.toml 全局共享，会话覆盖
    SESSION_DIR/<ws>/<sn>.cfg.toml 只影响本会话；读取深合并、写入只动覆盖文件。
    """
    if not session:
        return ""
    safe = "".join(c if (c.isalnum() or c in "-_.") else "_" for c in str(session))
    # SESSION_DIR 定义在 config 模块里（config_loader 只 import 了它）
    base = os.path.join(_c.SESSION_DIR, str(workspace or "default"))
    return os.path.join(base, safe + ".cfg.toml")


def save_overlay(path, section, key, value):
    """把一项配置写进会话覆盖文件（读-改-写，带锁）。"""
    if not path:
        return False, "没有会话覆盖路径"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
    except Exception as _e:
        return False, "建目录失败：%s" % _e
    with _CONFIG_LOCK:
        lf = None
        try:
            # 与 set_value 同样的加锁方式：进程内 threading 锁 + 跨进程 flock
            if fcntl is not None:
                try:
                    lf = open(_lock_file(), "w")
                    fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
                except Exception:
                    lf = None
            cur = _read_toml(path)
            # [2026-11-07 修·B7] 与会话外的 set_value 同一条防线：占位符不许落盘。
            _ph = find_placeholders(value)
            if _ph:
                return False, ("%s.%s 的值是脱敏占位符（%s），请重新提供真实值"
                               % (section, key, ", ".join(_ph[:3])))
            sec = cur.get(section)
            if not isinstance(sec, dict):
                sec = {}
                cur[section] = sec
            # [2026-10-28] 与 set_value 同一条防线：结构值不许以字符串形态落盘
            sec[key] = coerce_structured(value)
            _write_file(path, _toml_dumps(cur), chmod=0o600)
        finally:
            if lf is not None:
                try:
                    fcntl.flock(lf.fileno(), fcntl.LOCK_UN)
                    lf.close()
                except Exception as _e:
                    _qnote(_e, "config_loader.py:1123")
    _notify_saved()
    return True, ""


def _warn_no_toml(path):
    """Python 3.10 且没装 tomli 时的**响亮告警**（只喊一次）。

    为什么要喊：`load()` 会跳过 config.toml/secrets.toml 退回内置默认 —— 实测
    Ubuntu 22.04 上显示 gpt-4o-mini、密钥为空，而人以为已传配置。静默降级难查。
    """
    global _NO_TOML_WARNED
    if _NO_TOML_WARNED:
        return
    _NO_TOML_WARNED = True
    msg = ("[!!] 这台机器的 Python 没有 TOML 解析器（%s 无 tomllib，也没装 tomli）"
           "—— %s **没有被读取**，现在用的是内置默认（模型/密钥都不对）。\n"
           "     修法：apt-get install -y python3-tomli  ｜ 或改用 python3.11+\n"
           % (".".join(str(x) for x in sys.version_info[:2]), path))
    try:
        sys.stderr.write(msg)
        sys.stderr.flush()
    except Exception:                                            # noqa: BLE001
        pass
    try:
        from .quiet import note as _qnote
        _qnote("config_loader: no toml parser, config.toml skipped", "config")
    except Exception:                                            # noqa: BLE001
        pass


def _fill_from_preset(cfg, user):
    """老 config.toml 缺预设键时按 current_preset 补齐（A3 下沉，逐字迁移）。

    缺 step_guard/reasoning_max_chars 等键会落到 DEFAULTS、与当前预设不符（切了预设
    闸门没变）。用户显式设过的键不覆盖，刚补的步数键才按系统缩放。
    """
    _cp = (cfg.get("current_preset") or "").strip()
    _preset = PRESETS.get(_cp)
    if not isinstance(_preset, dict):
        return
    _usec_all = user if isinstance(user, dict) else {}
    _filled_steps = set()
    for _sec, _vals in _preset.items():
        if _sec in ("label", "desc") or not isinstance(_vals, dict):
            continue
        _dst = cfg.setdefault(_sec, {})
        if not isinstance(_dst, dict):
            continue
        _usec = _usec_all.get(_sec) if isinstance(_usec_all.get(_sec), dict) else {}
        for _k, _v in _vals.items():
            # [2026-11-05 用户「任何模型都可以使用这个模式，本地也能使用各个预设」]
            # simple_mode 是**预设所有权**的键：它决定"工具集 + 系统提示"这一整档，
            # 跟模型是不是本机无关。旧 config.toml 里残留的 lite/on 如果不覆盖，
            # 换成云端模型还会是简易档（工具被砍、提示词变短）。这里按预设盖回来，
            # 与 agent/simple_mode.mode() 同一口径。其余键仍遵守"用户显式设过的不动"。
            if _sec == "agent" and _k == "simple_mode":
                _dst[_k] = _v
                continue
            if _k not in _usec:
                _dst[_k] = _v
                # 记下「刚从预设补进来的」步数键 —— 只有这些才按系统缩放。
                # 用户显式设过的键（在 _usec 里）一律不动，免得把人工值
                # 又乘一遍。
                if _sec == "agent" and _k in PLATFORM_STEP_KEYS:
                    _filled_steps.add(_k)
    if _filled_steps:
        _s = platform_step_scale(cfg)
        _ag = cfg.get("agent")
        if _s != 1.0 and isinstance(_ag, dict):
            for _k in _filled_steps:
                _v = _ag.get(_k)
                if isinstance(_v, bool) or not isinstance(_v, int) or _v <= 0:
                    continue
                _ag[_k] = max(1, int(round(_v * _s)))


def _apply_catalog_default_model(cfg, user):
    """全新数据根没有 config.toml 时，默认模型跟随模型目录的当前首选。

    [2026-11-10 修·新用户首跑死角] 目录的在线快照（2026-09-30 核对）已换成
    GPT-6 系列，而 DEFAULTS 仍写 `gpt-4o-mini`。`xlly model list` 只显示快照里的
    模型，于是「当前模型」不在列表里，`xlly model key gpt-4o-mini ...` 报
    「目录里没找到」——新用户无法给默认模型配 key，第一次 `xlly run` 必然失败。

    只对**全新数据根**生效（没有 config.toml，也没有任何用户配置）：
    已有配置的用户保持原样，不因目录快照更新而被静默换模型。
    """
    if user or os.path.exists(CONFIG_PATH):
        return
    try:
        from . import models_catalog as _mc
        mid, vision = _mc.default_model_for(str(cfg.get("provider") or "openai"))
    except Exception as _e:                                  # noqa: BLE001
        from .quiet import note as _qnote
        _qnote(_e, "config_loader:_apply_catalog_default_model")
        return
    if not mid:
        return
    sec = cfg.setdefault("openai", {})
    if isinstance(sec, dict):
        sec["model"] = mid
        sec["vision_model"] = mid if vision else (mid or "")


def load(overlay=None):
    """读 config.toml + secrets.toml，合并；可选再叠一层会话覆盖。

    overlay 传会话覆盖文件路径（见 overlay_path）。优先级：
      基础 config.toml < secrets.toml < 会话覆盖
    覆盖只影响本次读到的结果，不改基础文件。
    """
    _ensure_secrets_file()
    # 每次 load() 重新收集告警（见 load_warnings()），避免跨轮污染。
    del _LOAD_WARNINGS[:]

    # [2026-10-22 修] _merge(DEFAULTS, {}) 是浅拷贝，cfg["ui"] 会指向 DEFAULTS["ui"]，
    # 改 cfg 会污染基线、导致 save() 判定"无差异"不落盘（实测：改完退出再回原配置）。
    # 改用深拷贝，调用方改 cfg 不再污染基线。
    cfg = _deep_copy(DEFAULTS)
    user = {}
    # [2026-10-11 修·静默失效] 无 tomllib/未装 tomli 时 config.toml 一个都不读、退回默认
    # （实测 Ubuntu 22.04 显示 gpt-4o-mini、密钥为空）。必须喊出来（只喊一次）。
    if _toml_parser() is None and os.path.exists(CONFIG_PATH):
        _warn_no_toml(CONFIG_PATH)
    if os.path.exists(CONFIG_PATH) and _toml_parser() is not None:
        try:
            # [2026-10-18] 走 _toml_load_path：带 BOM 的 config.toml 原来会被整份忽略
            # （用户用记事本保存就带 BOM），且没有任何提示。
            user = _toml_load_path(CONFIG_PATH)
            cfg = _merge(cfg, user)
        except Exception as _e:
            from .quiet import note as _qnote
            _qnote(_e, "config_loader:286")

    # [2026-11-10 修] 全新数据根：默认模型跟随目录（见函数 docstring）。
    _apply_catalog_default_model(cfg, user)

    # [2026-10-02 fix] 预设键补齐（见 `_fill_from_preset`）：老 config.toml 在
    # 新增预设键之前写的，缺键会落到 DEFAULTS，与 current_preset 不符。
    _fill_from_preset(cfg, user)

    # 合并敏感字段
    secrets = _load_secrets()
    for sec, key in SENSITIVE_PATHS:
        if sec in secrets and key in secrets[sec]:
            cfg.setdefault(sec, {})[key] = secrets[sec][key]

    # [2026-09-30] 按厂商凭据的 api_key 也存在 secrets.toml 里
    # （config.toml 权限是默认的，不设 600，明文放那儿不合适）
    sec_provs = secrets.get(PROVIDER_CREDS_SECTION)
    if isinstance(sec_provs, dict):
        tgt = cfg.setdefault(PROVIDER_CREDS_SECTION, {})
        if not isinstance(tgt, dict):
            tgt = {}
            cfg[PROVIDER_CREDS_SECTION] = tgt
        for pk, pv in sec_provs.items():
            if isinstance(pv, dict) and pv.get("api_key"):
                slot = tgt.setdefault(pk, {})
                if not isinstance(slot, dict):
                    slot = {}
                    tgt[pk] = slot
                slot["api_key"] = pv["api_key"]

    # [2026-10-26] 按模型凭据的 api_key 同样只在 secrets.toml 里（见 save()）
    sec_mkeys = secrets.get(MODEL_KEYS_SECTION)
    if isinstance(sec_mkeys, dict):
        tgt = cfg.setdefault(MODEL_KEYS_SECTION, {})
        if not isinstance(tgt, dict):
            tgt = {}
            cfg[MODEL_KEYS_SECTION] = tgt
        for mid, mv in sec_mkeys.items():
            if isinstance(mv, dict) and mv.get("api_key"):
                slot = tgt.setdefault(mid, {})
                if not isinstance(slot, dict):
                    slot = {}
                    tgt[mid] = slot
                slot["api_key"] = mv["api_key"]

    # 会话级覆盖最后叠：优先级 基础 < secrets < 会话覆盖
    if overlay:
        _ov = _read_toml(overlay)
        if _ov:
            cfg = _merge(cfg, _ov)

    # [2026-10-05 新增·P0] 预设一致性检查（只警告不改值）；[2026-10-28] 历史坏文件自愈：
    # 把被写成字符串的表型段还原回 dict（只修正内存副本，下次 save() 写回正确结构）。
    try:
        normalize_structured(cfg)
    except Exception as _e:                                  # noqa: BLE001
        from .quiet import note as _qnote
        _qnote(_e, "config_loader:normalize_structured")

    if not overlay:          # 会话覆盖是临时的，不参与一致性判定
        _warn_preset_drift(cfg)
    return cfg


_DRIFT_WARNED = set()


def preset_drift(cfg=None, strict=False):
    """当前值与 `current_preset` 声明不一致的键（**只看病态的那种**）。

    返回 [(section, key, 实际值, 预设值), ...]。

    [2026-10-05 判据收紧] 只报「全量落盘」留下的病态残留：实际值==DEFAULTS 且
    !=预设值（停在旧默认、没跟上预设）；用户手调的放行（strict=True 才报）。
    `PLATFORM_STEP_KEYS` 始终不参与——会被 scale_steps() 按设备缩放（桌面×1.4），
    如 max_steps=84 相对预设 60 属正常，第一版没排除导致 3 项假阳性。
    """
    cfg = cfg if cfg is not None else load()
    name = (cfg.get("current_preset") or "").strip().lower()
    name = PRESET_ALIAS.get(name, name)
    preset = PRESETS.get(name)
    if not isinstance(preset, dict):
        return []
    out = []
    for sec, vals in preset.items():
        if sec in ("label", "desc") or not isinstance(vals, dict):
            continue
        cur_sec = cfg.get(sec)
        if not isinstance(cur_sec, dict):
            continue
        base = DEFAULTS.get(sec)
        base = base if isinstance(base, dict) else {}
        for k, want in vals.items():
            if sec == "agent" and k in PLATFORM_STEP_KEYS:
                continue          # 会被平台缩放，不参与一致性判定
            got = cur_sec.get(k, _MISSING)
            if got is _MISSING:
                continue
            if _eq(got, want):
                continue
            dflt = base.get(k, _MISSING)
            looks_stale = (dflt is not _MISSING and _eq(got, dflt))
            if looks_stale or strict:
                out.append((sec, k, got, want))
    return out


def _eq(a, b):
    """宽松相等；bool 只和 bool 比（避免 1 == True 混淆）。"""
    try:
        if isinstance(a, bool) != isinstance(b, bool):
            return False
        return a == b
    except Exception:
        return False


def _warn_preset_drift(cfg):
    """发现漂移就打一条日志（每种情况只打一次，避免刷屏）。"""
    try:
        drift = preset_drift(cfg)
        if not drift:
            return
        cp = cfg.get("current_preset")
        sig = "%s|%d" % (cp, len(drift))
        if sig in _DRIFT_WARNED:
            return
        _DRIFT_WARNED.add(sig)
        from . import logger
        _items = ", ".join("%s.%s=%s(预设%s)" % (s, k, g, w)
                           for s, k, g, w in drift[:6])
        logger.warn(
            "参数预设与实际值不一致：current_preset=%s，但有 %d 项不同 —— %s"
            "。多为「旧版全量落盘」留下的残留。用 apply_preset('%s') 或 "
            "resync_preset() 可一键对齐。" % (cp, len(drift), _items, cp),
            tag="config")
    except Exception as _e:
        from .quiet import note as _qnote
        _qnote(_e, "config_loader:_warn_preset_drift")


def resync_preset(cfg=None, name=""):
    """把当前（或指定）预设的值重新写回配置，消除漂移。

    返回 (ok, msg, 修正项数)。**只改预设声明过的键**，用户自加的键不动。
    """
    cfg = _deep_copy(cfg) if cfg is not None else load()
    nm = (name or cfg.get("current_preset") or "").strip().lower()
    nm = PRESET_ALIAS.get(nm, nm)
    if nm not in PRESETS:
        return False, "未知预设：%r" % (name or cfg.get("current_preset")), 0
    drift = preset_drift(cfg)
    # 直接套用预设（apply_preset 会写全部预设键），再落盘
    ok, msg = apply_preset(cfg, nm)
    if not ok:
        return False, msg, 0
    if not save(cfg):
        return False, "保存失败", 0
    _DRIFT_WARNED.clear()
    return True, "已把 %d 项对齐到预设「%s」" % (len(drift), nm), len(drift)


def _test_write_blocked(path: str) -> str:
    """[2026-10-11 新增·数据保护] 测试进程**不许**写便携版真正的 data/（fail-closed）。

    起因：跑回归时 XLLY_DATA 误指到 U 盘 data/，会保存配置的用例把 [agents] 段连
    同用户设置重写没了。放行条件：设 XLLY_ALLOW_TEST_WRITE=1，或目标不在仓库/便携根
    的 data/ 下（即测试自己的临时根）。返回空串=允许；非空=拒绝原因。
    """
    if os.environ.get("XLLY_ALLOW_TEST_WRITE") == "1":
        return ""
    argv0 = os.path.basename(sys.argv[0] or "")
    if not (argv0.endswith("_test.py") or argv0.startswith("test_")
            or argv0 in ("pytest", "py.test")):
        return ""                       # 不是测试进程，照旧
    try:
        here = os.path.dirname(os.path.abspath(__file__))       # .../xlly_harness
        repo_data = os.path.join(os.path.dirname(here), "data")  # <根>/data
        tgt = os.path.abspath(str(path))
        if tgt == os.path.abspath(os.path.join(repo_data, "config.toml")) \
                or tgt.startswith(os.path.abspath(repo_data) + os.sep):
            return ("测试进程拒绝写便携版真实配置：%s"
                    "（想真写请设 XLLY_ALLOW_TEST_WRITE=1；"
                    "测试请把 XLLY_DATA 指到临时目录）" % tgt)
    except Exception:                                            # noqa: BLE001
        return ""
    return ""


def save(cfg):
    """拆分成 config.toml（非敏感）+ secrets.toml（敏感）。
    安全规则：新的敏感值为空但旧值非空时，保留旧值（防止误清空）。

    [2026-10-05 修 · P0] config.toml 现在只写**与 DEFAULTS 的差异**，
    不再全量落盘 —— 详见 `_minimal_cfg` 上方的长注释。
    """
    cfg_copy = _deep_copy(cfg)
    existing_secrets = _load_secrets()
    secrets = {}
    for sec, key in SENSITIVE_PATHS:
        if sec in cfg_copy and key in cfg_copy[sec]:
            new_val = cfg_copy[sec][key]
            old_val = (existing_secrets.get(sec) or {}).get(key, "")
            if not new_val and old_val:
                # 保留旧值，只在内存里清空 config 副本
                secrets.setdefault(sec, {})[key] = old_val
            else:
                secrets.setdefault(sec, {})[key] = new_val
            cfg_copy[sec][key] = ""

    # [2026-09-30] 按厂商凭据的 api_key 同样搬去 secrets.toml（新空旧非空则保留旧值）。
    provs = cfg_copy.get(PROVIDER_CREDS_SECTION)
    if isinstance(provs, dict):
        old_provs = existing_secrets.get(PROVIDER_CREDS_SECTION) or {}
        for pk, pv in provs.items():
            if not isinstance(pv, dict) or "api_key" not in pv:
                continue
            new_val = pv.get("api_key") or ""
            old_val = ((old_provs.get(pk) or {}).get("api_key")
                       if isinstance(old_provs.get(pk), dict) else "") or ""
            keep = old_val if (not new_val and old_val) else new_val
            secrets.setdefault(PROVIDER_CREDS_SECTION, {})[pk] = {"api_key": keep}
            pv["api_key"] = ""

    # [2026-10-26] [model_keys.<id>] 的 api_key 同样搬去 secrets.toml（config.toml 只留
    # label/base_url）；新空旧非空保留旧值；slot 只剩空 api_key 时摘掉键避免留空表。
    mk = cfg_copy.get(MODEL_KEYS_SECTION)
    if isinstance(mk, dict):
        old_mk = existing_secrets.get(MODEL_KEYS_SECTION) or {}
        for mid, mv in list(mk.items()):
            if not isinstance(mv, dict) or "api_key" not in mv:
                continue
            new_val = str(mv.get("api_key") or "")
            old_slot = old_mk.get(mid) if isinstance(old_mk.get(mid), dict) else {}
            old_val = str((old_slot or {}).get("api_key") or "")
            keep = old_val if (not new_val and old_val) else new_val
            if keep:
                secrets.setdefault(MODEL_KEYS_SECTION, {})[mid] = {"api_key": keep}
            mv.pop("api_key", None)
            if not mv:
                del mk[mid]

    # [2026-10-11 数据保护] 测试进程不许覆盖便携版真实配置（见 _test_write_blocked）
    _blocked = _test_write_blocked(CONFIG_PATH)
    if _blocked:
        logger.warning("[!!] " + _blocked)
        return False
    # [2026-10-05 修 · P0] 只落盘差异，让 load() 的预设补缺重新生效。
    _minimal = _minimal_cfg(cfg_copy)
    ok1 = _write_file(
        CONFIG_PATH,
        "# XLLY 配置（不含敏感字段）\n"
        "# 说明：这里只保存**与内置默认值不同**的项。没写的项走 DEFAULTS\n"
        "# 或 current_preset 对应的预设值 —— 所以想用预设值就别在这儿写死。\n"
        + _toml_dumps(_minimal))
    ok2 = _write_file(
        SECRETS_PATH,
        "# XLLY 敏感配置（勿上传/分享/提交到版本库）\n"
        "# 文件权限已设为 600（仅本用户可读写）。\n" + _toml_dumps(secrets),
        chmod=0o600,
    )
    if ok1 and ok2:
        _notify_saved()
    return ok1 and ok2


def get_secrets_path():
    return SECRETS_PATH


def get_config_path():
    return CONFIG_PATH


def preset_order():
    """按 max_steps 升序返回预设 key 列表。

    [2026-10-02 新增] 界面按预设自身 max_steps 决定强度上色，改数值/加档/删档时
    界面自动跟随，不用改渲染代码。
    """
    items = []
    for k, v in PRESETS.items():
        ms = ((v.get("agent") or {}).get("max_steps")) or 0
        try:
            ms = int(ms)
        except Exception:
            ms = 0
        items.append((ms, k))
    return [k for _, k in sorted(items)]


def preset_ratio(name):
    """预设强度占比 0.0~1.0（最低档 0，最高档 1）。认不出返回 None。

    别名先规范化（strong -> max），否则拿旧档名去查会落空。
    """
    key = (name or "").strip()
    key = PRESET_ALIAS.get(key, key)
    order = preset_order()
    if not order or key not in order:
        return None
    if len(order) == 1:
        return 0.0
    return order.index(key) / (len(order) - 1)


def ensure_api_key(interactive: bool = True, prompt_fn=None) -> bool:
    """确保存在可用的模型 API Key；没有就给交互引导（无加密版，[2026-10-02] 新增）。

      1. 已有 Key -> True  2. 没有且能交互 -> 提示粘贴并明文写入 secrets.toml 立即生效
      3. 任何情况都不抛异常（没 Key 也不该崩）。返回 True 表示已有或已成功写入。
    """
    try:
        cfg = load()
    except Exception:
        cfg = {}
    try:
        cur = str(((cfg.get("openai") or {}).get("api_key")) or "").strip()
    except Exception:
        cur = ""
    if cur:
        return True
    if not interactive:
        return False
    try:
        import sys
        if not sys.stdin.isatty():
            return False
        sys.stderr.write("\n[!] 还没有配置模型 API Key。\n")
        sys.stderr.write("    粘贴你的 Key（直接回车可跳过，之后用 /models 或设置菜单再配）\n")
        ask = prompt_fn or input
        k = str(ask("API Key: ") or "").strip()
    except (EOFError, KeyboardInterrupt):
        sys.stderr.write("\n")
        return False
    except Exception:
        return False
    if not k:
        return False
    try:
        cfg.setdefault("openai", {})
        cfg["openai"]["api_key"] = k
        save(cfg)                       # 明文写入 secrets.toml
        try:
            from . import config as _c
            _c.apply(load())
        except Exception as _e:
            _qnote(_e, "config_loader.py:1463")
        sys.stderr.write("[ok] API Key 已写入 secrets.toml（明文），立即生效。\n")
        return True
    except Exception as e:
        sys.stderr.write("[!!] 写入失败：%s\n" % e)
        return False
