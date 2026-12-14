"""配置管理工具：agent 自己改自己的设置。"""

from .registry import tool


def _load_cfg():
    from .. import config_loader
    return config_loader.load()


def _save_and_apply(cfg):
    from .. import config_loader, config as cfgmod
    if config_loader.save(cfg):
        cfgmod.apply(cfg)
        # 立即重置 llm 客户端（防缓存）
        try:
            from ..llm.client import reset as _r
            _r()
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "tools/config_tools:18")
        return True
    return False


@tool("apply_preset",
      "应用参数预设，一键切换所有参数。可用："
      "strong（最强/拉满）、balanced（均衡/默认）、"
      "fast（快速响应）、economy（省 token）。"
      "用户说'最强模式''省电模式''快速模式'等时用这个。",
      {"name": {"type": "string"}}, ["name"])
def _apply_preset(name):
    from .. import config_loader
    cfg = _load_cfg()
    ok, msg = config_loader.apply_preset(cfg, name)
    if not ok:
        return f"[!!] {msg}"
    if not _save_and_apply(cfg):
        return "[!!] 保存失败"
    return f"[ok] 已切换到 {msg}\n无需重启，立即生效。"


@tool("list_presets", "列出所有可用的参数预设。", {}, [])
def _list_presets():
    from .. import config_loader
    items = config_loader.list_presets()
    lines = []
    for k, label, desc in items:
        lines.append(f"- {k}  {label}  {desc}")
    return "\n".join(lines)


@tool("set_config",
      "修改单项配置。path 用点分隔，如："
      "model_params.temperature / model_params.max_tokens / "
      "agent.max_steps / agent.shell_timeout / "
      "ui.pager_lines / events.enabled。"
      "value 会自动按类型转换（数字/布尔/字符串）。",
      {"path": {"type": "string"},
       "value": {"type": "string"}}, ["path", "value"])
def _set_config(path, value):
    from .. import config_loader, config as cfgmod
    parts = path.strip().split(".")
    if len(parts) != 2:
        return "[!!] path 格式应如 'section.key'，例如 model_params.temperature"
    section, key = parts

    # 类型转换
    v = value.strip()
    lv = v.lower()
    if lv in ("true", "yes", "on"):
        new = True
    elif lv in ("false", "no", "off"):
        new = False
    else:
        try:
            new = int(v)
        except ValueError:
            try:
                new = float(v)
            except ValueError:
                new = v

    # [2026-11-07 修·B7] 占位符不是值：export_config / list_config_items 显示的
    # 是遮罩结果，用户复制回来会覆盖真 key。写入前直接拒绝。
    if config_loader.is_placeholder(new):
        return ("[!!] 这是脱敏占位符，不是真实配置值；"
                "请提供真实值（遮罩值只用于查看，不能写回）")

    # [2026-10-02] 会话级隔离：有活动会话时写「会话覆盖文件」，
    # 不碰全局 config.toml——这就是「不同会话不同配置，互不干扰」。
    # 没有活动会话（CLI 直接调、scheduler 等）时退回原来的全局写入。
    try:
        from ..state import STATE as _st
        _sn = str((_st or {}).get("session") or "")
        _ws = str((_st or {}).get("workspace") or "default")
    except Exception:
        _sn, _ws = "", "default"
    if _sn:
        _base = config_loader.load()
        if section not in _base or not isinstance(_base.get(section), dict):
            return f"[!!] 无此配置段：{section}"
        if key not in _base[section]:
            _hint = ", ".join(sorted(_base[section])[:8])
            return (f"[!!] 段 {section} 里没有配置项 '{key}'\n"
                    f"     该段可用项：{_hint}\n"
                    f"     想列全部可改项：list_config_items")  
        _old = _base[section].get(key, "(未设置)")
        _ovp = config_loader.overlay_path(_ws, _sn)
        _ok, _err = config_loader.save_overlay(_ovp, section, key, new)
        if not _ok:
            return f"[!!] 写会话覆盖失败：{_err}"
        try:
            cfgmod.apply(config_loader.load(overlay=_ovp))
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "tools/config_tools:apply")
        return (f"[ok] {section}.{key}: {_shown(section, key, _old)} -> "
                f"{_shown(section, key, new)!r}（仅本会话 {_sn}）\n"
                f"     覆盖文件：{_ovp}\n"
                f"     全局默认未改，其他会话不受影响。")

    # 加锁的原子"读-改-写"，避免并发批量修改时互相覆盖
    ok, old, err = config_loader.set_value(section, key, new)
    if err:
        return f"[!!] {err}"
    if not ok:
        return "[!!] 保存失败"
    cfgmod.apply(config_loader.load())
    try:
        from ..llm.client import reset as _r
        _r()
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "tools/config_tools:92")
    return (f"[ok] {path}: {_shown(section, key, old)} -> "
            f"{_shown(section, key, new)}")


@tool("get_config",
      "读取当前完整配置（含 model_params）。敏感字段（API key 等）会脱敏显示。",
      {}, [])
def _get_config():
    import json
    from .. import config_loader
    # [2026-10-04 fix] 会话内改的配置写在覆盖文件里，原来的 load() 不读覆盖，
    # 结果刚 set 完再 get 又看到全局旧值，看起来像「改了没生效」。
    _ov, _ = _overlay_now()
    cfg = config_loader.load(overlay=_ov or None)
    # [2026-09-30 fix] 必须脱敏：load() 已把 secrets.toml 的明文 key 合并进来，
    # 直接 dump 会把 API key 回灌进模型上下文和日志。
    return json.dumps(config_loader.redact(cfg), ensure_ascii=False, indent=2)


# ============================================================
# [2026-10-04] 设置域补齐 part1：列出可改项 / 恢复默认
# 背景：原设置工具只有 set/get/apply_preset/list_presets，
# 缺「有哪些项可改」和「改错了怎么回去」。
# ============================================================


def _ctx():
    """当前会话 / 工作区标识（没有活动会话时返回空）。"""
    try:
        from ..state import STATE as _st
        return (str((_st or {}).get("session") or ""),
                str((_st or {}).get("workspace") or "default"))
    except Exception:
        return "", "default"


def _overlay_now():
    """本会话的配置覆盖文件路径。"""
    from .. import config_loader as cl
    sn, ws = _ctx()
    if not sn:
        return "", ""
    return cl.overlay_path(ws, sn), sn


def _reload_apply(overlay=""):
    """改了配置后重新加载并立即生效。"""
    from .. import config_loader as cl, config as cfgmod
    try:
        cfgmod.apply(cl.load(overlay=overlay or None))
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "tools/config_tools:_reload_apply")
    try:
        from ..llm.client import reset as _r
        _r()
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "tools/config_tools:_reload_apply:llm")


def _fmt_val(v, limit=44):
    s = repr(v)
    if len(s) > limit:
        s = s[:limit - 3] + "..."
    return s


def _shown(section, key, value):
    """回显用的值：敏感键走 config_loader 的脱敏唯一出口，普通键原样。

    [2026-11-07 修·B7] set_config 原来直接回显 old/new，改 api_key 时旧 key
    明文进上下文。这里不另写遮罩逻辑，只调用 redact 并取回该键。
    """
    if value == "(未设置)":
        return value
    try:
        from .. import config_loader as cl
        safe = cl.redact({section: {key: value}})
        return (safe.get(section) or {}).get(key, value)
    except Exception:                                    # noqa: BLE001
        return value


def _iter_items(only_section=""):
    """遍历所有可改配置项，产出 (section, key)。

    [2026-10-04] 以「实际生效配置」为准，不只看 DEFAULTS——DEFAULTS 曾
    漏登记 12 个键（ui.full_tool_output / hotload.* 等），照它列会漏项。
    嵌套子表与列表值不作为可改项（set_config 只支持标量）。
    """
    from .. import config_loader as cl
    ov, _ = _overlay_now()
    seen = set()
    for src in (cl.load(overlay=ov or None), cl.DEFAULTS):
        for sec, val in src.items():
            if not isinstance(val, dict):
                continue
            if only_section and sec != only_section:
                continue
            for k, v in val.items():
                if (sec, k) in seen or isinstance(v, (dict, list)):
                    continue
                seen.add((sec, k))
                yield sec, k


@tool("list_config_items",
      "列出所有可修改的配置项（按段分组，带当前值和是否已改）。"
      "不知道有哪些配置可改时用这个。section 只看某一段，"
      "keyword 按关键词过滤（如 'timeout'）。",
      {"section": {"type": "string"},
       "keyword": {"type": "string"}}, [])
def _list_config_items(section="", keyword=""):
    from .. import config_loader as cl
    sec = (section or "").strip()
    kw = (keyword or "").strip().lower()
    ov, _ = _overlay_now()
    # [2026-11-07 修·B7] 列表原来读 load() 的明文值，api_key 直接进上下文。
    # 现在整份走 redact（脱敏唯一出口）：敏感键被遮罩，普通键原样可见。
    cfg = cl.redact(cl.load(overlay=ov or None))
    dflt = cl.redact(cl.DEFAULTS)
    lines, cur, n = [], "", 0
    for s, k in _iter_items(sec):
        if kw and kw not in (s + "." + k).lower():
            continue
        if s != cur:
            cur = s
            lines.append("")
            lines.append("[" + s + "]")
        now = (cfg.get(s) or {}).get(k, "(未设)")
        d = (dflt.get(s) or {}).get(k, "(未设)")
        mark = "  (默认)" if now == d else "  (已改, 默认 " + _fmt_val(d, 22) + ")"
        lines.append("  " + k + " = " + _fmt_val(now) + mark)
        n += 1
    if not n:
        return "[!!] 没有匹配的配置项" + ("（段 " + sec + "）" if sec else "")
    head = "共 " + str(n) + " 项可改。改法：set_config path=段.键 value=新值"
    return head + "\n" + "\n".join(lines)


@tool("reset_config",
      "把配置恢复成默认值。path 传 'model_params.temperature' 重置单项；"
      "section 传 'ui' 重置整段；all=true 全部恢复。"
      "会话内重置只影响本会话（删掉会话覆盖），不动全局。",
      {"path": {"type": "string"},
       "section": {"type": "string"},
       "all": {"type": "boolean"}}, [])
def _reset_config(path="", section="", all=False):
    import os
    from .. import config_loader as cl
    p = (path or "").strip()
    sec = (section or "").strip()
    if all:
        targets = list(_iter_items())
    elif p:
        if "." not in p:
            return "[!!] path 应形如 'section.key'，或改用 section 参数"
        s, k = p.split(".", 1)
        targets = [(s, k)]
    elif sec:
        targets = list(_iter_items(sec))
        if not targets:
            return "[!!] 无此配置段：" + sec
    else:
        return "[!!] 请给 path、section 或 all=true"

    ov, sn = _overlay_now()
    done, skipped = [], []
    for s, k in targets:
        _d = cl.DEFAULTS.get(s)
        _has = isinstance(_d, dict) and k in _d
        _has_ov = bool(sn and ov and os.path.exists(ov))
        # 会话内：删掉覆盖键即可回落；全局：必须有登记默认值才能写回
        if not _has and not _has_ov:
            skipped.append(s + "." + k + "(无登记默认值)")
            continue
        if _has_ov:
            try:
                cur = cl._read_toml(ov)
                _s2 = cur.get(s)
                if isinstance(_s2, dict) and k in _s2:
                    del _s2[k]
                    if not _s2:
                        cur.pop(s, None)
                cl._write_file(ov, cl._toml_dumps(cur), chmod=0o600)
            except Exception:
                skipped.append(s + "." + k)
                continue
        else:
            ok, _old, err = cl.set_value(s, k, _d[k])
            if err or not ok:
                skipped.append(s + "." + k)
                continue
        done.append(s + "." + k)

    _reload_apply(ov)
    msg = "[ok] 已恢复默认 " + str(len(done)) + " 项"
    if sn:
        msg += "（仅本会话 " + sn + "，全局未动）"
    if len(done) <= 12:
        msg += "\n     " + ", ".join(done)
    if skipped:
        msg += "\n     跳过 " + str(len(skipped)) + " 项：" + ", ".join(skipped[:8])
    return msg



# ============================================================
# [2026-10-04] 设置域补齐 part2：清覆盖 / 导出 / 导入
# ============================================================


@tool("clear_session_overlay",
      "清空本会话的配置覆盖，让配置回到全局默认。"
      "本会话配置改乱了、想从干净状态开始时用。",
      {}, [])
def _clear_session_overlay():
    import os
    import shutil
    import time as _t
    ov, sn = _overlay_now()
    if not sn:
        return "[!!] 当前没有活动会话，无需清理"
    if not ov or not os.path.exists(ov):
        return "[ok] 本会话没有配置覆盖，已经是全局默认"
    bak = ov + ".bak-" + _t.strftime("%m%d-%H%M%S")
    try:
        shutil.copy2(ov, bak)
        os.remove(ov)
    except Exception as _e:
        return "[!!] 清理失败：" + str(_e)
    _reload_apply("")
    return ("[ok] 已清空会话 " + sn + " 的配置覆盖，全局默认已生效\n"
            "     备份：" + bak)


@tool("export_config",
      "导出当前配置为 JSON 文件（自动脱敏，不含 API key 明文）。"
      "脱敏值带不可回灌标记，导入时会被拒绝；换设备迁移、备份、排查问题时用。"
      "path 留空则存到项目根目录。",
      {"path": {"type": "string"}}, [])
def _export_config(path=""):
    import json
    import os
    import time as _t
    from .. import config_loader as cl, config as cfgmod
    ov, _sn = _overlay_now()
    # [2026-11-07 修·B7] mark=True：遮罩值加上不可回灌前缀，避免「导出再导入
    # 把真 key 覆盖成占位符」——遮罩值和真值在文件里必须长得不一样。
    cfg = cl.redact(cl.load(overlay=ov or None), mark=True)
    dest = (path or "").strip()
    if not dest:
        dest = os.path.join(cfgmod.ROOT_DIR,
                            "config-export-" + _t.strftime("%Y%m%d-%H%M%S") + ".json")
    try:
        _d = os.path.dirname(dest)
        if _d:
            os.makedirs(_d, exist_ok=True)
        # [2026-10-18 修·非原子写] 原来直接 open("w") 截断重写，写一半失败就留半截
        # JSON（下次读直接崩）。统一走 utils.io.save_json（tmp -> fsync -> replace）。
        from ..utils.io import save_json
        _ok, _why = save_json(dest, cfg, backup=False)
        if not _ok:
            return "[!!] 导出失败：" + str(_why)
    except Exception as _e:
        return "[!!] 导出失败：" + str(_e)
    n = sum(1 for v in cfg.values() if isinstance(v, dict))
    return ("[ok] 已导出 " + str(n) + " 个配置段\n"
            "     文件：" + dest + "\n"
            "     已脱敏：API key 等敏感字段不在里面\n"
            "     脱敏值带标记 " + cl.REDACTED_PREFIX + "，导入时会被拒绝回灌\n"
            "     （迁移到新设备请重新填写真实密钥）")


def _deep_merge(base, incoming):
    """深合并：incoming 覆盖同名叶子/列表，dict 递归保留未被覆盖的子项。

    [2026-11-07 修·B7] 原实现遇到 `isinstance(v, dict)` 直接跳过，
    `models.custom` / `permission.auto` 这类嵌套表整段丢失。
    """
    if not isinstance(base, dict) or not isinstance(incoming, dict):
        return incoming
    out = dict(base)
    for k, v in incoming.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _drop_placeholders(node):
    """去掉占位符叶子，其余结构原样保留（能导的先导，占位符单独报）。"""
    from .. import config_loader as cl
    if isinstance(node, dict):
        out = {}
        for k, v in node.items():
            if isinstance(v, (dict, list)):
                cv = _drop_placeholders(v)
                if cv or not v:
                    out[k] = cv
            elif not cl.is_placeholder(v):
                out[k] = v
        return out
    if isinstance(node, list):
        return [v for v in node if not cl.is_placeholder(v)]
    return {} if cl.is_placeholder(node) else node


def _session_safe(value, base):
    """会话覆盖只写「导入带来的变化」：base 里已有的密钥值不回写覆盖文件。"""
    from .. import config_loader as cl
    if not isinstance(value, dict) or not isinstance(base, dict):
        return value
    out = {}
    for k, v in value.items():
        b = base.get(k)
        if isinstance(v, dict) and isinstance(b, dict):
            sub = _session_safe(v, b)
            if sub:
                out[k] = sub
        elif v == b and cl.is_secret_key(k):
            continue
        else:
            out[k] = v
    return out


def _write_item(section, key, value, ov, sn, base=None):
    """写一项：会话写覆盖文件，非会话写全局；返回 (ok, err)。"""
    from .. import config_loader as cl
    if sn:
        if base is not None:
            value = _session_safe(value, base)
            if not value:
                return True, ""          # 没有新变化，不算失败
        return cl.save_overlay(ov, section, key, value)
    _ok, _old, _err = cl.set_value(section, key, value)
    return _ok, _err


@tool("import_config",
      "从 JSON 文件导入配置（export_config 导出的格式）。"
      "只认已知的配置段和键，未知项自动跳过；嵌套表按深合并保留未被覆盖的子项。"
      "文件里的脱敏占位符会被拒绝写入（需重新提供真实值），不会覆盖现有密钥。",
      {"path": {"type": "string"},
       "merge": {"type": "boolean"}}, ["path"])
def _import_config(path, merge=True):
    import json
    import os
    from .. import config_loader as cl
    src = (path or "").strip()
    if not src or not os.path.exists(src):
        return "[!!] 文件不存在：" + (src or "(空路径)")
    if merge is False:
        # [2026-11-07 修·B7] merge 原来完全未使用（传 false 也照常写），是
        # 「看起来有效但没作用」的参数。导入语境里唯一安全的语义是深合并，
        # 所以显式拒绝 false，而不是假装支持。
        return ("[!!] merge=false 未启用：为避免整段覆盖丢配置，导入一律深合并；"
                "请传 merge=true 或不传该参数")
    try:
        with open(src, encoding="utf-8") as f:
            data = json.load(f)
    except Exception as _e:
        return "[!!] 解析失败：" + str(_e)
    if not isinstance(data, dict):
        return "[!!] 文件内容不是配置对象"

    ov, sn = _overlay_now()
    cur = cl.load(overlay=ov or None)
    ok_n, refused, skip = [], [], []
    for s, kv in data.items():
        if not isinstance(kv, dict) or not isinstance(cl.DEFAULTS.get(s), dict):
            skip.append(str(s))
            continue
        known = cl.DEFAULTS.get(s) or {}
        for k, v in kv.items():
            if k not in known:
                skip.append(s + "." + k)
                continue
            if isinstance(v, dict) or isinstance(known.get(k), dict):
                if not isinstance(known.get(k), dict) or not isinstance(v, dict):
                    skip.append(s + "." + k)
                    continue
                bad = cl.find_placeholders(v)
                if bad:
                    refused.extend(s + "." + k + "." + b for b in bad)
                    v = _drop_placeholders(v)      # 其余字段照常导入
                if not v:
                    continue
                base = (cur.get(s) or {}).get(k)
                value = _deep_merge(base if isinstance(base, dict) else {}, v)
                _ok, _err = _write_item(s, k, value, ov, sn, base=base)
            else:
                if cl.find_placeholders(v):
                    refused.append(s + "." + k)
                    continue
                _ok, _err = _write_item(s, k, v, ov, sn)
            (ok_n if _ok else skip).append(s + "." + k)

    _reload_apply(ov)
    if not ok_n and not refused and not skip:
        return "[!!] 文件里没有可导入的配置项"
    msg = ("[ok] 已导入 " + str(len(ok_n)) + " 项"
           "（深合并，未覆盖的嵌套项保留）")
    if sn:
        msg += "（写入本会话覆盖，全局未动）"
    if refused:
        msg += ("\n     拒绝写入 " + str(len(refused)) + " 项：检测到脱敏占位符，"
                "请重新提供真实值")
        msg += "\n       " + ", ".join(refused[:8])
    if skip:
        msg += "\n     跳过 " + str(len(skip)) + " 项（未知或失败）：" + ", ".join(skip[:8])
    return msg

