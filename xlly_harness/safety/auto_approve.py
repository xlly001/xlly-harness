"""自动审批模块：在权限裁决前先过一遍规则，能自动批的直接放行，不弹窗。

为什么需要它
------------
safety/permission.py 原本只认三档（manual / auto / full）：

  - auto 档遇到「谨慎」级以上的操作要弹窗等用户拍板；
  - full 档虽然「一律放行」，但开发方向（改自身代码 / 回滚 / 装插件）
    被硬性拦下，仍然要用户点头。

无人值守跑长任务时，这两种弹窗都会把流程卡住直到超时（默认 120 秒），
超时即视为拒绝，等于任务变相失败。

这个模块提供一层「规则化自动审批」，挂在 decide() 的最前面：

    decide() -> auto_approve.evaluate() -> 命中就直接 allow，不弹窗

规则按优先级从高到低匹配，第一条命中的说了算：

    1. 模块未启用              -> pass（交回原权限逻辑，不表态）
    2. deny_tools 命中         -> ask（硬性止损名单，永远问）
    3. allow_tools 命中        -> allow（点名放行）
    4. 开发方向 且 dev=False   -> ask
    5. 敏感路径 且 protect=True-> ask（secrets / /system 等）
    6. 风险等级 <= max_risk    -> allow
    7. 其它                    -> ask（一律询问；低风险放行见规则6）

设计约束
--------
- evaluate() 是纯函数，不做 IO（审计日志除外，且失败静默），方便单测；
- 任何异常都退化成 pass，交回原权限系统——安全模块不能自己变成故障点；
- 所有自动批准写审计日志，方便事后回溯「谁批了这条命令」；
- 配置改了当场生效（每次调用现读，不缓存）。

配置（config.toml）
-------------------
    [permission.auto]
    enabled   = true          # 总开关
    default   = "allow"       # 没命中任何规则时的兜底：allow / ask
    max_risk  = "critical"    # 风险 <= 该等级就自动批
                              # 取值 safe / caution / dangerous / critical
    dev       = true          # 开发方向（改自身代码）是否也自动批
    audit     = true          # 写审计日志
    protect   = false         # 是否保护敏感路径（secrets、/system）
    deny_tools  = []          # 永远要问的工具
    allow_tools = []          # 永远自动批的工具

口语别名（人在终端里怎么说都能听懂）
------------------------------------
    "自动审批" "全自动" "别问了" "不用问" "免确认" -> enabled=true, default=allow
    "关掉自动审批" "恢复询问"                      -> enabled=false
"""
import json
import os
import re
import threading
import time
import sys
from ..quiet import note as _qnote

# 风险等级从低到高。与 safety/classifier.py 的 LEVELS 保持一致，
# 这里单独抄一份是为了不依赖导入顺序（classifier 导入失败时仍能工作）。
_RISK_ORDER = ("safe", "caution", "dangerous", "critical")

# 用户说话 -> 配置，用于 set_auto_approve 的口语解析
_ALIASES = {
    "on": {"enabled": True},
    "开": {"enabled": True},
    "开启": {"enabled": True},
    "打开": {"enabled": True},
    "自动审批": {"enabled": True, "default": "allow"},
    "全自动": {"enabled": True, "default": "allow", "max_risk": "critical"},
    "别问了": {"enabled": True, "default": "allow", "max_risk": "critical"},
    "不用问": {"enabled": True, "default": "allow", "max_risk": "critical"},
    "免确认": {"enabled": True, "default": "allow", "max_risk": "critical"},
    "off": {"enabled": False},
    "关": {"enabled": False},
    "关闭": {"enabled": False},
    "恢复询问": {"enabled": False},
    "严格": {"enabled": True, "default": "ask"},
    "保守": {"enabled": True, "default": "ask", "dev": False},
}

# 敏感路径：protect=true 时命中就问。默认关闭，因为用户可能就是要全自动。
_SENSITIVE_RE = re.compile(
    r"(\.xlly_harness/(secrets|config)|/system(/|\s|$)|\bsu\b|\bsudo\b)",
    re.I,
)

_AUDIT_LOCK = threading.Lock()
_AUDIT_MAX_BYTES = 1024 * 1024      # 超过 1MB 就轮转，防止无限增长


# ── 配置读取 ────────────────────────────────────────────────

def _defaults():
    return {
        "enabled": True,
        # [2026-11-01 安全 P0] 兜底一律询问，dangerous/critical 不静默放行。
        "default": "ask",
        # [2026-10-15 修·实跑发现] 原为 "critical"（风险最高的也自动批）→ 与 full 档
        # 无差别。现在默认 "caution"：危险/极危必须问。要全放行就显式配 critical。
        "max_risk": "caution",
        # [2026-10-05 修] 原来是 True —— 于是"开发方向任何档位都要确认"这条承诺（代码注释与
        # get_permission 的文案都写着）被默认值悄悄推翻：self_write_file / plugin_create 这类
        # 直接改自身的工具会被自动放行。改成 False：要自动批必须**显式**配 dev = true。
        "dev": False,
        "audit": True,
        "protect": False,
        "deny_tools": [],
        "allow_tools": [],
    }


def _coerce_bool(v, fallback):
    if isinstance(v, bool):
        return v
    if v is None:
        return fallback
    s = str(v).strip().lower()
    if s in ("1", "true", "yes", "y", "on", "是", "开", "开启"):
        return True
    if s in ("0", "false", "no", "n", "off", "否", "关", "关闭"):
        return False
    return fallback


def _coerce_list(v):
    if v is None:
        return []
    if isinstance(v, (list, tuple, set)):
        return [str(x).strip() for x in v if str(x).strip()]
    s = str(v).strip()
    if not s:
        return []
    # 支持 "a,b,c" 和 '["a","b"]' 两种写法
    if s.startswith("["):
        try:
            got = json.loads(s)
            if isinstance(got, list):
                return [str(x).strip() for x in got if str(x).strip()]
        except Exception:
            _qnote(sys.exc_info()[1], "safety/auto_approve:134")
            pass
    return [p.strip() for p in s.replace("，", ",").split(",") if p.strip()]


def get_config():
    """读自动审批配置。任何异常都回退到默认值。"""
    cfg = _defaults()
    try:
        from .. import config as _cfg
        raw = getattr(_cfg, "PERMISSION_AUTO", None) or {}
        if not isinstance(raw, dict):
            return cfg
    except Exception:
        return cfg

    cfg["enabled"] = _coerce_bool(raw.get("enabled"), cfg["enabled"])
    cfg["dev"] = _coerce_bool(raw.get("dev"), cfg["dev"])
    cfg["audit"] = _coerce_bool(raw.get("audit"), cfg["audit"])
    cfg["protect"] = _coerce_bool(raw.get("protect"), cfg["protect"])

    d = str(raw.get("default", cfg["default"]) or "").strip().lower()
    cfg["default"] = "ask" if d == "ask" else "allow"

    mr = str(raw.get("max_risk", cfg["max_risk"]) or "").strip().lower()
    cfg["max_risk"] = mr if mr in _RISK_ORDER else cfg["max_risk"]

    cfg["deny_tools"] = _coerce_list(raw.get("deny_tools"))
    cfg["allow_tools"] = _coerce_list(raw.get("allow_tools"))
    return cfg


def is_enabled():
    return bool(get_config().get("enabled"))


# ── 审计日志 ────────────────────────────────────────────────

def _audit_path():
    try:
        from .. import config as _cfg
        root = getattr(_cfg, "ROOT_DIR", None) or os.path.expanduser("~/.xlly_harness")
    except Exception:
        root = os.path.expanduser("~/.xlly_harness")
    return os.path.join(root, "auto_approve.log")


def _write_audit(rec):
    """写一条审计记录。失败静默——审计不能把主流程拖垮。

    [D4.5] 落盘前统一过 logger.redact：审计记录可能夹带命令/工具参数里的
    凭据（sk-xxx、Authorization、token= 等），序列化后抹一遍再写。
    """
    try:
        path = _audit_path()
        line = json.dumps(rec, ensure_ascii=False, default=str)
        line = _redact(line)
        with _AUDIT_LOCK:
            try:
                if os.path.exists(path) and os.path.getsize(path) > _AUDIT_MAX_BYTES:
                    os.replace(path, path + ".1")
            except Exception:
                _qnote(sys.exc_info()[1], "safety/auto_approve:189")
                pass
            with open(path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
    except Exception:
        _qnote(sys.exc_info()[1], "safety/auto_approve:193")
        pass


def _redact(text):
    """审计落盘脱敏（复用 logger 的规则，避免 import 环）。"""
    try:
        from ..logger import redact as _r
        return _r(text)
    except Exception:
        return str(text)


def recent(n=20):
    """读最近 n 条审计记录（给人看的）。"""
    try:
        with open(_audit_path(), "r", encoding="utf-8") as f:
            lines = f.readlines()[-max(1, int(n)):]
        out = []
        for ln in lines:
            ln = ln.strip()
            if not ln:
                continue
            try:
                out.append(json.loads(ln))
            except Exception:
                continue
        return out
    except FileNotFoundError:
        return []
    except Exception:
        return []


# ── 核心裁决 ────────────────────────────────────────────────

def _allow(rule, reason, cfg, tool_name, args):
    if cfg.get("audit"):
        _write_audit({
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            "action": "allow",
            "rule": rule,
            "tool": tool_name,
            "args": _brief(args),
            "reason": reason,
        })
    return {"action": "allow", "rule": rule, "reason": reason}


def _ask(rule, reason):
    return {"action": "ask", "rule": rule, "reason": reason}


def _brief(args, limit=200):
    """参数摘要，别把整个文件内容塞进日志。"""
    if not args:
        return ""
    try:
        s = json.dumps(args, ensure_ascii=False, default=str)
    except Exception:
        s = str(args)
    return s if len(s) <= limit else s[:limit] + "…"


def _force_ask28(name, args):
    """四类高危操作是否必须询问用户（0.28）。

    纯判定，任何异常都返回 False（不表态）：安全机制不该变成新的故障点，
    与 evaluate() 里其它兜底的取舍一致。可用 config.toml 的
    [safety] force_ask = false 关掉——那是知情选择。
    """
    try:
        from .. import config as _c
        if not getattr(_c, "SAFETY_FORCE_ASK", True):
            return False
        from .classifier import classify_ex
        return bool(classify_ex(name, args).get("force_ask"))
    except Exception:                                   # noqa: BLE001
        return False


def _level_full():
    """当前权限级别是不是 full（全部权限）。

    [2026-10-16 修·用户实测] 用户 `permission.level = full`，但 `deny_tools` /
    `protect` / `force_ask` **三层照样弹确认** —— 与 `safety/permission.py` 写死的口径
    （"full 一律放行、不打扰用户，**唯一例外是开发方向**"）自相矛盾：文档一套、实现一套。
    用户的原话是"明明是 full 完全权限，但是还要用户确认，非常耽误工作"。

    这里把 full 真正贯通：上述三层在 full 下**不打断用户**，但**绝不静默** ——
    每条都以 `rule="full_auto"` 交给 `_allow()` 记录（audit=true 时会写审计），
    事后查得到"当时自动批了什么"。开发方向**不在豁免之列**（改自身代码改坏了，
    agent 连自救能力都没有，这是文档里明确的唯一例外）。
    """
    try:
        from .. import config as _c
        lv = str(getattr(_c, "PERMISSION_LEVEL", "") or "").strip().lower()
        return lv == "full"
    except Exception:                                   # noqa: BLE001
        return False


def evaluate(tool_name, args=None, risk=None, dev=None):
    """自动审批裁决。返回 dict：

      {"action": "allow", "rule": ..., "reason": ...}  自动批准
      {"action": "ask",   "rule": ..., "reason": ...}  强制询问
      {"action": "pass",  "rule": ..., "reason": ...}  不表态，交回原逻辑

    纯函数（除审计写盘），任何异常都返回 pass。
    """
    try:
        cfg = get_config()
        if not cfg["enabled"]:
            return {"action": "pass", "rule": "disabled", "reason": "自动审批未启用"}

        name = str(tool_name or "")
        args = args or {}

        # 风险等级：没传就自己算
        if risk is None:
            try:
                from .classifier import classify
                risk, _ = classify(name, args)
            except Exception:
                risk = "safe"
        risk = str(risk or "safe").lower()
        if risk not in _RISK_ORDER:
            risk = "safe"

        # 开发方向：没传就自己判
        if dev is None:
            try:
                from .permission import is_dev_action
                dev = bool(is_dev_action(name, args))
            except Exception:
                dev = False

        # 2. 硬性止损名单（[2026-10-16] full 下不打断，但仍记录）
        if name in cfg["deny_tools"]:
            if _level_full():
                return _allow("full_auto",
                              f"{name} 在强制询问名单里；full 权限下放行并记账",
                              cfg, name, args)
            return _ask("deny_tools", f"{name} 在强制询问名单里，必须用户拍板")

        # 3. 点名放行
        if name in cfg["allow_tools"]:
            return _allow("allow_tools", f"{name} 在自动放行名单里", cfg, name, args)

        # 4. 开发方向（**full 也不能豁免**：文档里唯一的例外）
        if dev and not cfg["dev"]:
            return _ask("dev_off", "开发方向（改自身代码/结构/回滚），按配置必须询问")

        # 5. 敏感路径保护（[2026-10-16] full 下不打断，但仍记录）
        if cfg["protect"]:
            blob = _brief(args, 500)
            if blob and _SENSITIVE_RE.search(blob):
                if _level_full():
                    return _allow("full_auto", "命中敏感路径；full 权限下放行并记账",
                                  cfg, name, args)
                return _ask("protect", "命中敏感路径/提权特征，按配置询问")

        # 5.5 [0.28 新增] 四类高危（批量删除/改系统配置/内网穿透/网络扫描）
        # [2026-10-16 改] 原来**优先于** max_risk 与 default=allow，任何权限都要拍板 ——
        # 与 "full 一律放行、不打扰用户" 的口径冲突。现在 full 下放行（仍记账），
        # 非 full 时保持原样（必须问）。
        if _force_ask28(name, args):
            if _level_full():
                return _allow("full_auto",
                              "高危操作（穿透/扫描/批量删除/改系统配置）；"
                              "full 权限下放行并记账", cfg, name, args)
            return _ask("force_ask",
                        "高危操作（穿透/扫描/批量删除/改系统配置），必须用户拍板")

        # 6. 风险等级
        try:
            if _RISK_ORDER.index(risk) <= _RISK_ORDER.index(cfg["max_risk"]):
                reason = f"风险 {risk} 未超过上限 {cfg['max_risk']}"
                if dev:
                    reason += "（含开发方向）"
                return _allow("max_risk", reason, cfg, name, args)
        except ValueError:
            pass

        # 7. 兜底：超过 max_risk 的操作一律询问，不允许静默自动批准
        # [2026-11-01 安全 P0] 原逻辑 default=="allow" 会放行 dangerous/critical，
        # 属 fail-open（rm -rf / 这类危险操作可能被自动批准）。改为一律询问；
        # 低风险放行已由规则6（risk<=max_risk）覆盖。对应决策：交互兜底「仅低风险 allow」。
        return _ask("default", "风险超过上限，兜底询问用户")

    except Exception as e:                                  # noqa: BLE001
        # 自身出问题绝不能升级成新故障点：不表态，交回原权限系统
        return {"action": "pass", "rule": "error",
                "reason": f"自动审批异常（{type(e).__name__}: {e}），已交回原权限逻辑"}


# ── 配置写入 ────────────────────────────────────────────────

def apply_alias(word):
    """按口语词应用一组配置。返回 (ok, msg)。"""
    key = str(word or "").strip().lower()
    patch = _ALIASES.get(key)
    if not patch:
        return False, (f"没听懂「{word}」。可用："
                       "开启 / 关闭 / 全自动 / 别问了 / 恢复询问 / 严格")
    ok_all, msgs = True, []
    for k, v in patch.items():
        ok, msg = set_option(k, v)
        ok_all = ok_all and ok
        if not ok:
            msgs.append(msg)
    if ok_all:
        desc = "，".join(f"{k}={v}" for k, v in patch.items())
        return True, f"自动审批已更新：{desc}"
    return False, "；".join(msgs) or "写入失败"


def _coerce_value(key, value):
    """按配置项类型归一，避免把字符串写进 toml 造成下次读取歧义。"""
    if key in ("deny_tools", "allow_tools"):
        return _coerce_list(value)
    if key in ("enabled", "dev", "audit", "protect"):
        return _coerce_bool(value, bool(_defaults().get(key)))
    return str(value).strip().lower()


def set_option(key, value):
    """改单项配置并落盘。返回 (ok, msg)。"""
    key = str(key or "").strip()
    if key not in _defaults():
        return False, (f"未知配置项「{key}」。可选："
                       + "、".join(sorted(_defaults().keys())))
    if key in ("deny_tools", "allow_tools"):
        value = _coerce_list(value)
    elif key in ("enabled", "dev", "audit", "protect"):
        value = _coerce_bool(value, bool(_defaults()[key]))
    else:
        value = str(value).strip().lower()

    value = _coerce_value(key, value)
    try:
        from .. import config_loader
        # set_value(section, key, value) 只认单层段名，传 "permission.auto"
        # 会被判成「无此配置段」。所以整段读出、改一项、整体写回，
        # 复用 config_loader 的进程内锁 + 文件锁，避免并发覆盖。
        cur = {}
        try:
            _all = config_loader.load() or {}
            _perm = _all.get("permission", {}) or {}
            cur = dict(_perm.get("auto", {}) or {})
        except Exception:
            cur = {}
        cur[key] = value
        ok, _old, err = config_loader.set_value("permission", "auto", cur)
        if err:
            return False, f"落盘失败：{err}"
        if not ok:
            return False, "落盘失败：写入返回 False"
    except Exception as e:                                  # noqa: BLE001
        return False, f"落盘异常：{type(e).__name__}: {e}"

    # 内存里也更新，保证不用重启就生效
    try:
        from .. import config as _cfg
        cur = dict(getattr(_cfg, "PERMISSION_AUTO", None) or {})
        cur[key] = value
        _cfg.PERMISSION_AUTO = cur
    except Exception:
        _qnote(sys.exc_info()[1], "safety/auto_approve:394")
        pass
    return True, f"{key} 已设为 {value!r}"


def status_text():
    """给人看的状态。"""
    cfg = get_config()
    lines = [
        "自动审批：" + ("已启用" if cfg["enabled"] else "已关闭"),
        f"  兜底策略：{'自动批准' if cfg['default'] == 'allow' else '询问用户'}",
        f"  风险上限：{cfg['max_risk']}（该等级及以下自动批准）",
        f"  开发方向：{'也自动批准' if cfg['dev'] else '仍要询问'}",
        f"  敏感路径保护：{'开' if cfg['protect'] else '关'}",
        f"  审计日志：{'开' if cfg['audit'] else '关'}",
        f"  强制询问名单：{cfg['deny_tools'] or '（空）'}",
        f"  点名放行名单：{cfg['allow_tools'] or '（空）'}",
    ]
    if not cfg["enabled"]:
        lines.append("  说明：关闭后完全按 permission.level 三档的原逻辑走。")
    return "\n".join(lines)
