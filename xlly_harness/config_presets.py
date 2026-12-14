# -*- coding: utf-8 -*-
"""[2026-10-27 第二十七刀] 预设应用与按设备类型的步数缩放（A2）。

从 `config_loader.py` 整段下沉，**逐字未改**：
  · `list_presets`；
  · 设备类型识别 `_platform_key` / `device_kind` 与步数系数
    `step_scaling_map` / `platform_step_scale` / `scale_steps`；
  · `_preset_from_file`（轻量读 current_preset，不能走 load() 以免递归）；
  · `log_step_gate`（步数闸截断遥测，异常一律吞掉）；
  · `apply_preset`（预设写入 + 幂等步数缩放 + 工具档位应用）。

依赖只有 `os` / `config_data`（数据表）/ `quiet`（日志）。`apply_preset` 里的
`tools.registry` 与 `tools.platform_tools` 仍是**函数体内延迟导入**，与原来一致。
"""
from __future__ import annotations

import os

from . import config as _c
from .config_data import (
    CONFIG_PATH, DEFAULTS, PRESETS, PRESET_ALIAS, TOOL_TIERS,
)

try:
    from .quiet import note as _qnote
except Exception:                                    # pragma: no cover
    def _qnote(*_a, **_k):
        return None


def list_presets():
    return [(k, v.get("label", k), v.get("desc", ""))
            for k, v in PRESETS.items()]


# ── 按系统适配步数闸门 ────────────────────────────────────────
# [2026-10-03 新增] 主人的要求：闸门要像预设那样，不同系统不同适配。
# 桌面（有键盘、有电、屏幕大）给得宽；手机（慢、贵、屏幕小）收得紧。
# 做成**乘在预设值上**的系数，而不是另起一张全矩阵表：
#   - 对 6 个档位一致生效，不用维护 4x6 组数字；
#   - 系数 0 乘任何数仍是 0，max 档「关闭护栏」的语义不会被破坏。
# 维度是「设备类型」不是「操作系统」[2026-10-03 修订]：
#   desktop = Windows / Linux / macOS 统一一个系数
#   termux  = 手机（Android / Termux）
# 系数本身不硬编码在这儿 —— 从 config.toml 的 [step_scaling] 读，
# 缺项或非法值回落到 DEFAULT_STEP_SCALING。
DEFAULT_STEP_SCALING = {"desktop": 1.4, "termux": 1.0}
# [2026-10-05 修] termux 原来写 0.7，与 DEFAULTS 的 1.0 不一致。
# 统一到 1.0（不缩放）＝ 保持既有行为；要缩就在 config.toml 显式配。

# 参与缩放的键：都是「步数/次数」语义，缩放后行为可预期。
PLATFORM_STEP_KEYS = ("max_steps", "step_guard", "autopilot_max_steps",
                      "goal_max_steps", "subagent_max_steps")


def _platform_key():
    """当前系统标识，取法与 tools/platform_tools.current_platform 保持一致。"""
    try:
        from .platforms import get_platform_adapter
        n = (get_platform_adapter().name or "").strip().lower()
        if n:
            return n
    except Exception as _e:
        _qnote(_e, "config_loader.py:696")
    import sys as _sys
    if _sys.platform.startswith("win"):
        return "win"
    if _sys.platform == "darwin":
        return "macos"
    _pfx = os.environ.get("PREFIX", "") or ""
    if "com.termux" in _pfx or "com.termux" in os.environ.get("HOME", ""):
        return "termux"
    return "linux"


def device_kind(plat=None):
    """设备类型：desktop / termux。缩放按这个分，不按操作系统分。"""
    p = (plat or _platform_key()).strip().lower()
    if p in ("termux", "android"):
        return "termux"
    return "desktop"


def step_scaling_map(cfg=None):
    """取系数表（带默认补全）。只认 desktop / termux 两个键。"""
    out = dict(DEFAULT_STEP_SCALING)
    src = (cfg or {}).get("step_scaling")
    if isinstance(src, dict):
        for k in ("desktop", "termux"):
            try:
                v = float(src.get(k))
                if v > 0:
                    out[k] = v
            except Exception as _e:
                _qnote(_e, "config_loader.py:727")
    return out


def platform_step_scale(cfg=None, plat=None):
    """当前设备类型的步数缩放系数。cfg 里没配就回落默认。"""
    return step_scaling_map(cfg).get(device_kind(plat), 1.0)


def scale_steps(agent, cfg=None, plat=None):
    """把一个 agent 配置块里的步数键按设备类型缩放（就地改），返回改动明细。"""
    s = platform_step_scale(cfg, plat)
    if s == 1.0 or not isinstance(agent, dict):
        return {}
    changed = {}
    for k in PLATFORM_STEP_KEYS:
        v = agent.get(k)
        if isinstance(v, bool) or not isinstance(v, int):
            continue
        if v <= 0:          # 0 = 关闭护栏，保持 0
            continue
        nv = max(1, int(round(v * s)))
        if nv != v:
            agent[k] = nv
            changed[k] = (v, nv)
    return changed


def _preset_from_file():
    """轻量读 current_preset：不能走 load()（会递归），只扫一行就够。"""
    try:
        import io as _io
        with _io.open(CONFIG_PATH, encoding="utf-8", errors="replace") as f:
            for ln in f:
                s = ln.strip()
                if s.startswith("current_preset"):
                    return s.split("=", 1)[1].strip().strip("\"'")
    except Exception as _e:
        _qnote(_e, "config_loader.py:765")
    return ""


def log_step_gate(kind, steps, limit, tokens=None, extra=None):
    """记一条「被步数闸截断」。

    [2026-10-03 新增] 目的：攒样本，别拍脑袋调系数。
    一行一条 JSON 落到 ROOT_DIR/step_gate_log.jsonl：
      时间 / 截断种类 / 步数 / 阈值 / 设备类型 / 系统 / 预设档位 / token 消耗
    任何异常一律吞掉 —— 遥测绝不能影响主流程。
    """
    try:
        import io as _io
        import json as _json
        import time as _time
        rec = {
            "ts": _time.strftime("%Y-%m-%d %H:%M:%S"),
            "kind": str(kind),            # step_guard | max_steps
            "steps": int(steps or 0),
            "limit": int(limit or 0),
            "device": device_kind(),
            "platform": _platform_key(),
            "preset": _preset_from_file(),
            "tokens": int(tokens or 0),
        }
        if isinstance(extra, dict):
            rec.update(extra)
        p = os.path.join(_c.ROOT_DIR, "step_gate_log.jsonl")
        with _io.open(p, "a", encoding="utf-8", newline="\n") as f:
            f.write(_json.dumps(rec, ensure_ascii=False) + "\n")
        return p
    except Exception:
        return ""


def apply_preset(cfg, name):
    name = (name or "").strip().lower()
    name = PRESET_ALIAS.get(name, name)
    if name not in PRESETS:
        avail = "、".join(PRESETS.keys())
        return False, f"未知预设：{name}。可用：{avail}"
    preset = PRESETS[name]
    for section, values in preset.items():
        if section in ("label", "desc"):
            continue
        if section not in cfg:
            cfg[section] = {}
        for k, v in values.items():
            cfg[section][k] = v
    cfg["current_preset"] = name
    # [2026-10-05 修 · 步数键复合缩放]
    # scale_steps() 是**就地乘**：新值 = 当前值 × 系数。预设声明过的键每次
    # 都会先被重置成预设值再乘，所以没问题；但**预设没声明的**步数键会拿
    # 「上一轮已经缩放过的值」再乘一遍 —— 反复切预设就指数级放大。
    # 实测（U 盘）：high 预设原未声明 subagent_max_steps，于是
    # 200 -> 280 -> 392（200×1.4²），而同样没被声明的其它键将来也会中招。
    # 这里先把未声明的步数键拉回 DEFAULTS 基准，再做缩放，保证幂等。
    _ag_dst = cfg.get("agent")
    if isinstance(_ag_dst, dict):
        _pv = (preset.get("agent") or {})
        _dflt_ag = DEFAULTS.get("agent") or {}
        for _k in PLATFORM_STEP_KEYS:
            if _k not in _pv and _k in _dflt_ag:
                _ag_dst[_k] = _dflt_ag[_k]
    # [2026-10-03] 预设值是「基准」，再按当前**设备类型**缩一次步数闸门。
    # 系数来自 cfg["step_scaling"]（config.toml 的 [step_scaling]）。
    _kind = device_kind()
    _scaled = scale_steps(cfg.get("agent"), cfg)
    _step_note = ""
    if _scaled:
        _step_note = "，步数闸门按 %s(x%s) 适配（%s）" % (
            _kind, platform_step_scale(cfg),
            " / ".join("%s %s->%s" % (k, a, b)
                       for k, (a, b) in _scaled.items()))
    # [2026-10-01] 按档位重置工具解锁集：strong 全开 / balanced 常驻档 /
    # fast·economy 只留核心。这样「省 token 模式」才真的把 schema 也省了。
    tier = (preset.get("tools") or {}).get("tier")
    tier_note = ""
    if tier:
        try:
            from .tools import registry as _reg
            if tier == "max":
                # [2026-10-01 fix] registry 里的函数名是 set_unlock_all，
                # 之前写成 unlock_all 会抛 AttributeError 被下面的
                # except 吞掉，表现成「切 strong 没全开」。
                _reg.set_unlock_all(True)
                tier_note = "，工具全开"
            else:
                names = TOOL_TIERS.get(tier) or []
                # [2026-10-03] 按平台剔除本机用不到的工具：Windows 上不发
                # termux_*/android_*，手机上不发 win_*。省的是真金白银的
                # schema token（一头 48 个、一头 57 个）。
                try:
                    from .tools.platform_tools import filter_names as _pf
                    _names_all = list(names)
                    names = _pf(names)
                except Exception:
                    _names_all = list(names)
                _dropped = len(_names_all) - len(names)
                _reg.set_baseline(names)
                tier_note = "，解锁 %d 个高频工具" % len(names)
                if _dropped:
                    tier_note += "（另 %d 个属于别的平台，已略过）" % _dropped
        except Exception as _e:
            tier_note = "（工具档位应用失败：%s）" % _e
    # [2026-10-31] 每个模型各自的预设：记住"这个模型用这个档位"，
    # 同模型再次激活时（models_catalog.activate）自动套用。
    try:
        _mk = model_key(cfg)
        if _mk:
            bind_model_preset(_mk, name)
    except Exception as _e:
        _qnote(_e, "config_presets:bind model preset")
    return True, (f"{preset.get('label', name)}：{preset.get('desc', '')}"
                  f"{tier_note}{_step_note}")


# ── 每个模型各自的预设（2026-10-31）────────────────────────────
# 需求原话："每一个模型的预设都不一样，因为模型本身配置不一样"。
# 做法：预设与模型解耦，另存一张 sidecar 映射（model id -> 预设名）：
#   ① models_catalog.activate() 切模型时，自动套回该模型存过的档位；
#   ② apply_preset() 每次手动切档位，顺手记到当前模型名下。
# 为什么不写进 config.toml：预设键是"全量落盘"的，塞进主配置会让
# preset_drift / preset_audit 与设置界面字段校验全部要跟着改；sidecar
# 只是纯映射，读不到就当没有，出错也不影响启动。
MODEL_PRESETS_PATH = os.path.join(os.path.dirname(CONFIG_PATH),
                                  "model_presets.json")


def _load_model_presets():
    """{model_id: preset_name}；文件不存在或坏了都当空表。"""
    try:
        import json
        with open(MODEL_PRESETS_PATH, encoding="utf-8") as f:
            d = json.load(f)
        return ({str(k): str(v) for k, v in d.items()}
                if isinstance(d, dict) else {})
    except FileNotFoundError:
        return {}
    except Exception as _e:
        _qnote(_e, "config_presets:load model presets")
        return {}


def _save_model_presets(d):
    try:
        import json
        p = MODEL_PRESETS_PATH
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(d, f, ensure_ascii=False, indent=1, sort_keys=True)
            # [2026-11-03 健康检查] tmp+replace 还不够：rename 可能先于数据落盘，
            # 断电会留下"文件在、内容空"。与 utils/io.save_json 同口径补 flush+fsync。
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        os.replace(tmp, p)
        return True
    except Exception as _e:
        _qnote(_e, "config_presets:save model presets")
        return False


def model_key(cfg):
    """当前模型的稳定身份：只认 model_meta.id。

    不退回显示名：显示名跟着界面文案变（"Qwen3.6-35B-A3B (本地 janas)"），
    拿它当键，改名一次就丢一次绑定；拿不到 id 就当"没有模型"，不写。
    """
    try:
        meta = (cfg or {}).get("model_meta") or {}
        return str(meta.get("id") or "").strip()
    except Exception:
        return ""


def preset_for_model(mid):
    """该模型存过的预设名；没有则空串。"""
    return str(_load_model_presets().get(str(mid or "").strip(), ""))


def bind_model_preset(mid, name):
    """把「这个模型用这个档位」记下来。返回是否落盘成功。"""
    mid = str(mid or "").strip()
    name = str(name or "").strip().lower()
    if not mid or not name:
        return False
    d = _load_model_presets()
    if d.get(mid) == name:
        return True
    d[mid] = name
    return _save_model_presets(d)


def list_model_presets():
    """[(model_id, preset_name)]，给状态栏与调试看。"""
    return sorted(_load_model_presets().items())
