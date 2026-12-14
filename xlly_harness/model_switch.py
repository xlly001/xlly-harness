# -*- coding: utf-8 -*-
"""一键切换模型：云端（OpenAI 兼容目录 / 自定义 / 按模型存 key）与本地 janas（.jns）。

[2026-11-07 用户要求「启动菜单添加切换模型」]
之前切模型只有两条路，都不适合「启动时随手选一个」：
  · 界面里 `/models`（进对话后才行，且只认目录里的云端模型）；
  · 手改 `config.toml`（本地模型要同时改 `[openai]` 与 `[agent]` 四五处，改漏一处
    就出现「名字是本地、地址还是云端」这类 404）。

本模块把「一个模型」需要的全部配置收成一次原子写：
  云端：走 `models_catalog.activate` / `model_keys.activate_with_key`（同 /models）；
  本地：`[openai]` 指到本机端点、`[model_meta]` 记 ctx、`[agent]` 记
        `local_model_file` / `local_model_name`、`[model_params].context_window`
        对齐启动参数（默认 32768，与服务端 --ctx 一致）。

本地模型列表来自**磁盘上的 .jns**（`agent/local_launcher.local_models`），不写死
任何模型名 —— 新下载/转换一个模型丢进 models 目录，菜单里就多一行。

janas-server 不支持热换模型（`/v1/models` 只返回它启动时 --name 的那个），所以
切到本地模型后若发现**端口上跑的还是旧模型**，会明确提示；`--restart`（或交互
时按回车）才会结束旧进程并按新配置拉起 —— 绝不偷偷杀进程，也绝不假装已生效。
"""
from __future__ import annotations

import os
import time

#: 本机端点特征（与 agent/local_launcher._LOCAL_HOSTS 同口径）
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1", "0.0.0.0")
#: 没有配置时的本地端点（janas 默认端口）
LOCAL_BASE_DEFAULT = "http://127.0.0.1:8080/v1"
#: 本地模型的上下文：与服务端 --ctx 默认值一致（改这里就要改 local_launcher）
LOCAL_CTX_DEFAULT = 32768
#: 这些厂商 = 本地引擎，不按云端处理
LOCAL_PROVIDERS = ("janas", "local", "llamacpp", "lmstudio", "ollama", "vllm")
#: 非当前厂商最多列几个型号（避免一屏几十行）
_OTHER_PROVIDER_LIMIT = 4


# ── 基础读取 ───────────────────────────────────────────────────
def _load():
    from . import config_loader
    return config_loader.load()


def _agent(cfg, key, default=None):
    try:
        return (cfg.get("agent") or {}).get(key, default)
    except Exception:                                        # noqa: BLE001
        return default


def _openai(cfg):
    sec = cfg.get("openai")
    return sec if isinstance(sec, dict) else {}


def _norm(s):
    return str(s or "").strip().lower()


def is_local_base(base):
    """这个 base_url 指向本机吗（与 agent.local_launcher 同口径）。"""
    b = str(base or "").lower()
    return any(h in b for h in LOCAL_HOSTS)


def local_endpoint(cfg=None):
    """本地 janas 的 base_url：配置里的本机地址 > 目录里 janas 的地址 > 默认值。"""
    cfg = cfg if isinstance(cfg, dict) else _load()
    base = str(_openai(cfg).get("base_url") or "").strip()
    if is_local_base(base):
        return base
    try:
        from . import models_catalog as mc
        b = str(mc.provider_info("janas").get("base_url") or "").strip()
        if b:
            return b
    except Exception:                                        # noqa: BLE001
        pass
    return LOCAL_BASE_DEFAULT


def endpoint_port(base=None):
    """从 base_url 取端口（取不到按 8080）。"""
    from urllib.parse import urlparse
    try:
        u = urlparse(str(base or LOCAL_BASE_DEFAULT))
        if u.port:
            return int(u.port)
        return 443 if u.scheme == "https" else 80
    except Exception:                                        # noqa: BLE001
        return 8080


def _fmt_size(n):
    try:
        n = float(n or 0)
    except Exception:                                        # noqa: BLE001
        return "?"
    if n <= 0:
        return "?"
    if n >= float(1 << 30):
        return "%.1f GB" % (n / float(1 << 30))
    return "%.0f MB" % (n / float(1 << 20))


def _current_cloud_id(cfg):
    meta = cfg.get("model_meta") or {}
    mid = str(meta.get("id") or "").strip()
    if mid:
        return mid
    try:
        from . import config as _c
        return str(_c.to_api_model(str(_openai(cfg).get("model") or "")) or "").strip()
    except Exception:                                        # noqa: BLE001
        return ""


def _has_any_key(cfg, pk):
    try:
        from . import model_keys as mk
        return bool(mk.provider_has_key(cfg, pk))
    except Exception:                                        # noqa: BLE001
        return False


def _model_key_value(cfg, mid):
    """该模型单独配的 key（内存视图，绝不打印）。"""
    slot = ((cfg.get("model_keys") or {}).get(str(mid or "")) or {})
    return str(slot.get("api_key") or "") if isinstance(slot, dict) else ""


# ── 候选清单 ───────────────────────────────────────────────────
def _short_name(name):
    """去掉目录里的括号备注：`Qwen3.6-35B-A3B (本地 janas)` -> `Qwen3.6-35B-A3B`。

    菜单一行要放下「名字 + 大小 + 文件名 + 标签」，长名字会被截断得很突兀；
    括号里那半句本来就是说明（标签那栏已经写了「本地」），去掉更好读。
    """
    s = str(name or "").strip()
    for sep in (" (", "（"):
        i = s.find(sep)
        if i > 0:
            s = s[:i].strip()
    return s


def _local_candidates(cfg, files=None):
    """本地 janas 候选：目录里的 janas 条目 + 磁盘上的 .jns（按名字去重）。"""
    from .agent import local_launcher as ll
    if files is None:
        files = ll.local_models(cfg)
    by_name = {}
    for f in files:
        by_name.setdefault(_norm(f.get("name")), f)

    out = []
    used = set()
    # 1) 目录里已登记的 janas 型号（带 ctx / 校验信息）
    try:
        from . import models_catalog as mc
        entries = [e for e in mc.all_models("janas")]
    except Exception:                                        # noqa: BLE001
        entries = []
    for e in entries:
        f = by_name.pop(_norm(e.id), None)
        path = ""
        if f:
            path = f["path"]
        else:
            # 目录里登记了但磁盘上没扫到：认配置里手写的那一个
            cfg_file = str(_agent(cfg, "local_model_file", "") or "")
            cfg_name = _norm(_agent(cfg, "local_model_name", ""))
            if cfg_file and cfg_name in (_norm(e.id), _norm(e.name)):
                path = cfg_file
        used.add(_norm(e.id))
        out.append({
            "kind": "local", "id": e.id, "name": _short_name(e.name) or e.id,
            "provider": "janas", "provider_label": "Janas 本地", "engine": "janas",
            "ctx": int(e.ctx or LOCAL_CTX_DEFAULT), "out": int(e.out or 0),
            "path": path, "size": (os.path.getsize(path) if path and os.path.exists(path) else 0),
            "ready": bool(path and os.path.exists(path)),
            "detail": ("%s · %s" % (_fmt_size(os.path.getsize(path)), os.path.basename(path))
                       if path and os.path.exists(path) else "缺 .jns 文件"),
        })
    # 2) 目录里没登记、磁盘上有的（新下载的 8B / GGUF 之类就走这条）
    for f in files:
        nm = _norm(f.get("name"))
        if nm in used:
            continue
        used.add(nm)
        eng = str(f.get("engine") or "janas")
        out.append({
            "kind": "local", "id": f.get("name") or os.path.basename(f["path"]),
            "name": f.get("name") or os.path.basename(f["path"]),
            "provider": ("llamacpp" if eng == "llamacpp" else "janas"),
            "provider_label": ("llama.cpp 本地" if eng == "llamacpp" else "Janas 本地"),
            "engine": eng,
            "ctx": LOCAL_CTX_DEFAULT, "out": 0,
            "path": f["path"], "size": int(f.get("size") or 0), "ready": True,
            "detail": "%s · %s" % (_fmt_size(f.get("size")),
                                   os.path.basename(f["path"])),
        })
    return out


def _cloud_providers(cfg):
    """要列哪些云端厂商：当前厂商在前，然后是有 key 的厂商。"""
    cur_pk = str((cfg.get("model_meta") or {}).get("provider") or "").strip()
    if cur_pk in LOCAL_PROVIDERS or is_local_base(_openai(cfg).get("base_url")):
        cur_pk = ""
    order = [cur_pk] if cur_pk else []
    provs = cfg.get("providers")
    if isinstance(provs, dict):
        for pk, d in provs.items():
            pk = str(pk)
            if pk in LOCAL_PROVIDERS or pk in order:
                continue
            if isinstance(d, dict) and d.get("api_key"):
                order.append(pk)
    if not order:
        order = [str(cfg.get("provider") or "openai")]
    return order


def _cloud_candidates(cfg, local_ids):
    try:
        from . import models_catalog as mc
    except Exception:                                        # noqa: BLE001
        return []
    cur_id = _current_cloud_id(cfg)
    cur_pk = str((cfg.get("model_meta") or {}).get("provider")
                 or cfg.get("provider") or "")
    cur_is_local = is_local_base(_openai(cfg).get("base_url"))
    out = []
    seen = set()
    for pk in _cloud_providers(cfg):
        try:
            entries = mc.all_models(pk)
            info = mc.provider_info(pk)
        except Exception:                                    # noqa: BLE001
            continue
        label = str(info.get("label") or pk)
        n = 0
        for e in entries:
            if pk != cur_pk and n >= _OTHER_PROVIDER_LIMIT:
                break
            key = _norm(e.id)
            if not key or key in seen or key in local_ids:
                continue
            seen.add(key)
            n += 1
            ready = bool(_model_key_value(cfg, e.id)) or _has_any_key(cfg, e.provider)
            out.append({
                "kind": "cloud", "id": e.id, "name": e.name or e.id,
                "provider": e.provider, "provider_label": label,
                "ctx": int(e.ctx or 0), "out": int(e.out or 0),
                "path": "", "size": 0, "ready": ready, "entry": e,
                "base_url": mc.entry_alias_url(e) or str(info.get("base_url") or ""),
                "detail": "ctx %s%s" % (mc.fmt_ctx(e.ctx) if e.ctx else "?",
                                        "" if ready else " · 未配 key"),
                "current": bool((not cur_is_local) and cur_id
                                and _norm(e.id) == _norm(cur_id)),
            })
    # 目录里没有、但按模型存过 key 的（老配置/中转）
    try:
        from . import models_catalog as mc2
        known = {_norm(x.get("id")) for x in out}
        for mid, slot in (cfg.get("model_keys") or {}).items():
            if not isinstance(slot, dict):
                continue
            if _norm(mid) in known or _norm(mid) in local_ids:
                continue
            label = str(slot.get("label") or mc2.known_name(mid) or mid)
            out.append({
                "kind": "cloud", "id": str(mid), "name": label,
                "provider": "custom", "provider_label": "自定义/中转",
                "ctx": 0, "out": 0, "path": "", "size": 0,
                "ready": bool(str(slot.get("api_key") or "")),
                "entry": None, "base_url": str(slot.get("base_url") or ""),
                "detail": str(slot.get("base_url") or "未记地址"),
                "current": False,
            })
    except Exception:                                        # noqa: BLE001
        pass
    # [2026-11-11 修·用户视角] `xlly model add` 加的自定义模型只写
    # cfg["models"]["custom"]；当前厂商是云端时 all_models(pk) 会按厂商过滤掉
    # 它们，model_keys 里又没有（用户没按模型存 key）——于是 `xlly model switch`
    # 清单里根本看不到，只能靠 `model use` 或手改配置。这里补上自定义项；
    # to_json 字段不变（同一套键），只是多几条候选。
    try:
        from . import models_catalog as mc3
        for e in mc3.custom_models():
            if _norm(e.id) in local_ids:
                continue
            _key = _norm(e.id)
            if any(_norm(x.get("id")) == _key
                   and _norm(x.get("name")) == _norm(e.name) for x in out):
                continue
            _base = mc3.entry_alias_url(e) or ""
            _ready = (bool(_model_key_value(cfg, e.id))
                      or _has_any_key(cfg, e.provider)
                      or _has_any_key(cfg, "custom"))
            _label = str((mc3.provider_info(e.provider) or {}).get("label")
                         or "自定义/中转")
            out.append({
                "kind": "cloud", "id": e.id, "name": e.name or e.id,
                "provider": e.provider, "provider_label": _label,
                "ctx": int(e.ctx or 0), "out": int(e.out or 0),
                "path": "", "size": 0, "ready": _ready, "entry": e,
                "base_url": _base,
                "detail": "ctx %s%s" % (
                    mc3.fmt_ctx(e.ctx) if e.ctx else "?",
                    "" if _ready else " · 未配 key"),
                "current": bool((not cur_is_local) and cur_id
                                and _norm(e.id) == _norm(cur_id)),
            })
    except Exception:                                        # noqa: BLE001
        pass
    return out


def candidates(cfg=None, files=None):
    """当前可选的全部模型（已排好序：当前模型第一，然后本地、云端）。

    `files` 可注入（测试用），默认从磁盘扫 .jns。
    """
    cfg = cfg if isinstance(cfg, dict) else _load()
    cur_local = is_local_base(_openai(cfg).get("base_url"))
    cur_name = _norm(_openai(cfg).get("model"))
    cur_id = _norm(_current_cloud_id(cfg))
    cfg_file = str(_agent(cfg, "local_model_file", "") or "")
    cfg_file_nc = (os.path.normcase(os.path.abspath(cfg_file))
                   if cfg_file else "")
    cfg_local_name = _norm(_agent(cfg, "local_model_name", ""))

    locals_ = _local_candidates(cfg, files=files)
    local_ids = {_norm(c.get("id")) for c in locals_}
    for c in locals_:
        path_nc = (os.path.normcase(os.path.abspath(c["path"]))
                   if c.get("path") else "")
        names = {_norm(c.get("name")), _norm(c.get("id"))}
        c["current"] = bool(cur_local and (
            (path_nc and cfg_file_nc and path_nc == cfg_file_nc)
            or (cur_name and cur_name in names)
            or (cfg_local_name and cfg_local_name in names)
            or (cur_id and cur_id in names)
        ))
    clouds = _cloud_candidates(cfg, local_ids)

    ordered = [c for c in locals_ + clouds if c.get("current")]
    ordered += [c for c in locals_ if not c.get("current")]
    ordered += [c for c in clouds if not c.get("current")]
    return ordered


# ── 展示 ───────────────────────────────────────────────────────
def render(cands=None, cfg=None):
    """给终端/菜单看的清单文本（纯文本，无 ANSI，GBK 控制台也不会炸）。"""
    from . import models_catalog as mc
    cands = cands if cands is not None else candidates(cfg)
    cfg = cfg if isinstance(cfg, dict) else _load()
    name, mid, label, ctx, _src = mc.current()
    lines = ["当前模型：%s（%s%s）" % (
        name, label,
        " · id %s" % mid if mid and _norm(mid) != _norm(name) else "")]
    lines.append("-" * 58)
    if not cands:
        lines.append("（没有可选模型：先 xlly init 配云端，或把 .jns 放进 models 目录）")
        return "\n".join(lines)
    for i, c in enumerate(cands, 1):
        tags = []
        if c.get("current"):
            tags.append("当前")
        if c["kind"] == "local":
            tags.append("本地·llama" if c.get("engine") == "llamacpp" else "本地")
        else:
            tags.append(c.get("provider_label") or "云端")
        if not c.get("ready"):
            tags.append("未配 key" if c["kind"] == "cloud" else "缺文件")
        nm = str(c.get("name") or "?")
        if len(nm) > 26:
            nm = nm[:25] + "…"
        lines.append("  %2d) %s %s  [%s]" % (i, nm.ljust(26),
                                             str(c.get("detail") or ""),
                                             "/".join(tags)))
    lines.append("-" * 58)
    try:
        from .agent import local_launcher as ll
        dirs = ll.local_model_dirs(cfg)
    except Exception:                                        # noqa: BLE001
        dirs = []
    lines.append("本地模型目录（.jns 走 janas / .gguf 走 llama.cpp）："
                 + ("；".join(dirs) if dirs else "（没找到，放一个模型再重跑）"))
    lines.append("切换：xlly model switch <编号|名字>    （--restart 切到本地时重启本地服务）")
    return "\n".join(lines)


def to_json(cands=None, cfg=None):
    """`--json` 输出：不含 entry 内部对象，字段都是 JSON 可序列化的。"""
    cands = cands if cands is not None else candidates(cfg)
    out = []
    for c in cands:
        out.append({k: c.get(k) for k in (
            "kind", "id", "name", "provider", "provider_label", "ctx",
            "ready", "current", "path", "base_url", "detail")})
    return out


# ── 切换 ───────────────────────────────────────────────────────
def _resolve(cands, target):
    t = str(target or "").strip()
    if not t:
        return None
    if t.isdigit():
        i = int(t)
        return cands[i - 1] if 1 <= i <= len(cands) else None
    low = _norm(t)
    for c in cands:
        if low in (_norm(c.get("id")), _norm(c.get("name"))):
            return c
    hits = [c for c in cands if _norm(c.get("name")).startswith(low)
            or _norm(c.get("id")).startswith(low)]
    return hits[0] if len(hits) == 1 else None


def _reload_config():
    """写完配置后的热加载（与 /models use 同口径）。返回 (ok, err)。"""
    try:
        from . import config as _c, config_loader as _cl
        _c.apply(_cl.load())
        try:
            _c.refresh_model_ids()
        except Exception:                                    # noqa: BLE001
            pass
        return True, ""
    except Exception as e:                                   # noqa: BLE001
        return False, str(e)


def _apply_cloud(c):
    """切云端模型：优先用它自己存的 key，否则走厂商凭据。"""
    from . import config_loader as cl, model_keys as mk, models_catalog as mc
    cfg = cl.load()
    key = _model_key_value(cfg, c.get("id"))
    entry = c.get("entry")
    if entry is not None and key:
        ok, msg = mk.activate_with_key(entry.id, key,
                                       base_url=c.get("base_url") or "",
                                       label=entry.name or entry.id)
    elif entry is not None:
        if not c.get("ready"):
            return False, ("没有可用的 key：%s 所属厂商和它自己都没配 key。\n"
                           "先在界面里配：/models key %s <key>（或设置 → 模型与出口）"
                           % (c.get("name"), c.get("name")))
        ok, msg = mc.activate(entry)
    else:
        if not key:
            return False, ("%s 没有单独存 key，也没在目录里；先 /models key %s <key>"
                           % (c.get("name"), c.get("name")))
        ok, msg = mk.activate_with_key(c.get("id"), key,
                                       base_url=c.get("base_url") or "",
                                       label=c.get("name"))
    if not ok:
        return False, msg
    ok2, err = _reload_config()
    if not ok2:
        msg += "（配置已写，但热加载失败：%s；重启后生效）" % err
    return True, msg


def _model_matches(loaded, sid, path=""):
    """服务端报的模型名是不是我们要的那个。

    janas 报 `--name`（我们写的 sid）；llama.cpp 报的是**完整文件路径**，
    所以还要比 basename / 文件名前缀，否则切完会被误判成"旧模型还在跑"。
    """
    a = _norm(loaded)
    b = _norm(sid)
    if not a:
        return True
    if a == b:
        return True
    if b and (b in a):
        return True
    base = _norm(os.path.basename(str(loaded or "")))
    if b and base and (base == b or base.startswith(b) or b in base):
        return True
    if path:
        pb = _norm(os.path.basename(str(path)))
        if pb and (pb in a or a in pb):
            return True
    return False


def _start_or_restart_server(endpoint):
    """结束端口上的旧本地服务，再按当前配置拉起（返回 (ok, 说明)）。"""
    from .agent import local_launcher as ll
    from .capabilities.host import proc as P
    from . import config_loader as cl
    port = endpoint_port(endpoint)
    pid = P.port_owner_pid(port)
    if pid:
        nm = P.proc_name(pid) or ""
        # janas-server / llama-server 都是我们自己的本地引擎；别的程序不杀。
        if nm and not any(k in nm for k in ("janas", "llama")):
            return False, ("端口 %d 被 %s(pid %d) 占着，看着不像本地推理服务；"
                           "先关掉它再切本地模型。" % (port, nm, pid))
        killed = P.kill(pid, force=True)
        if "已结束" not in killed:
            return False, "结束旧服务失败：%s" % killed
        for _ in range(40):
            if not P.port_owner_pid(port):
                break
            time.sleep(0.25)
        if P.port_owner_pid(port):
            return False, "旧服务没退干净（端口 %d 仍被占用）。" % port
    cfg = cl.load()
    model = str(_agent(cfg, "local_model_file", "") or "")
    if ll.model_engine(model) == "llamacpp":
        # llama.cpp 不需要 janas 的专家缓存预算；ctx 用本地默认
        plan = {"ok": True, "ctx": LOCAL_CTX_DEFAULT, "cache_gib": 0.0,
                "avail_gib": 0.0, "reserve_gib": 0.0, "reason": ""}
    else:
        # [2026-11-07 实跑修] 刚结束一个 5GB 级的引擎后，物理内存统计要滞后
        # 一两秒才回落；不重试会把"刚杀完旧的"误判成"内存不够"，切换直接失败。
        plan = {}
        for _ in range(6):
            plan = ll.plan_memory()
            if plan.get("ok"):
                break
            time.sleep(1.0)
        if not plan.get("ok"):
            return False, "没法启动本地服务：%s" % (plan.get("reason") or "内存预算不足")
    ok, msg = ll.start_server(plan, wait=True)
    if not ok:
        return False, msg
    loaded = ll.loaded_model_name(endpoint)
    if loaded:
        msg += "（服务已加载 %s）" % os.path.basename(loaded)
    return True, msg


def _is_dense_qwen3(sid):
    """是不是 Qwen3 系 dense 型号（这类才有同词表的 0.6B 草案档可用）。"""
    low = _norm(sid)
    if not low.startswith("qwen3-"):
        return False
    return ("a3b" not in low and "a4b" not in low and "moe" not in low)


def _pick_draft(cfg):
    """给 dense Qwen3 找一个同词表小模型（qwen3-0.6b）：janas `--draft` 用。

    优先**正牌** `qwen3-0.6b`（量化后缀已去掉的名字），而不是
    `qwen3-0.6b-q8.derived-tied` 这类实验变体 —— 目录列举是排序的，
    变体的文件名恰好排在前面（`.` < `j`），第一版就踩了这个坑。
    只认 `.jns`（janas 的草案档格式；GGUF 不能当 janas 的 --draft）。
    """
    try:
        from .agent import local_launcher as ll
        cands = [f for f in ll.local_models(cfg)
                 if _norm(f.get("name")).startswith("qwen3-0.6b")
                 and ll.model_engine(f.get("path")) == "janas"]
    except Exception:                                        # noqa: BLE001
        return ""
    if not cands:
        return ""
    exact = [f for f in cands if _norm(f.get("name")) == "qwen3-0.6b"]
    return str((exact or cands)[0].get("path") or "")


def _apply_local(c, restart=False, interactive=None):
    """切本地 .jns：一次写完 [openai]/[model_meta]/[agent]/[model_params]。"""
    from . import config_loader as cl
    from .agent import local_launcher as ll

    cfg = cl.load()
    endpoint = local_endpoint(cfg)
    name = str(c.get("name") or c.get("id") or "").strip()
    sid = str(c.get("id") or name).strip()
    path = str(c.get("path") or "").strip()
    engine = str(c.get("engine") or ll.model_engine(path) or "janas")
    label = "llama.cpp 本地" if engine == "llamacpp" else "Janas 本地"
    if not name:
        return False, "这个本地模型没有名字"
    if path and not os.path.exists(path):
        return False, "模型文件不存在：%s" % path
    if not path:
        return False, ("没找到 %s 的模型文件（.jns/.gguf）；把模型放进 models 目录后重跑"
                       % name)
    ctx = int(c.get("ctx") or LOCAL_CTX_DEFAULT) or LOCAL_CTX_DEFAULT

    sec = cfg.get("openai")
    if not isinstance(sec, dict):
        sec = {}
        cfg["openai"] = sec
    sec["model"] = name
    sec["base_url"] = endpoint
    # 视觉模型名是云端型号（如 DeepSeek-V4.1-Flash），本地端点收到它会 404/无效；
    # 去掉后 config.apply 回落到「跟随主模型」，本地就是 --name 那个名字。
    sec.pop("vision_model", None)
    cfg["provider"] = "openai"
    cfg["provider_label"] = label
    cfg["model_meta"] = {
        "provider": ("llamacpp" if engine == "llamacpp" else "janas"),
        "id": sid, "name": name,
        "ctx": ctx, "out": int(c.get("out") or 0),
        "vision": False, "source": "local",
    }
    ag = cfg.get("agent")
    if not isinstance(ag, dict):
        ag = {}
        cfg["agent"] = ag
    ag["local_model_file"] = path
    ag["local_model_name"] = sid
    # [2026-11-07 新增·dense 提速] 自动挂同词表草案档（投机解码）。
    # 只对 Qwen3 dense 生效（MoE 用草稿收益很小，且跨词表会拖慢/报错）；
    # 切到随便一个本地模型都会重算这一项，绝不把上一个模型的草稿带过来。
    draft = ""
    if engine == "janas" and _is_dense_qwen3(sid):
        cur = str(ag.get("local_draft_file") or "").strip()
        if cur and os.path.exists(cur):
            draft = cur
        else:
            draft = _pick_draft(cfg)
    ag["local_draft_file"] = draft
    mp = cfg.get("model_params")
    if not isinstance(mp, dict):
        mp = {}
        cfg["model_params"] = mp
    mp["context_window"] = ctx
    clamped = 0
    try:
        mt = int(mp.get("max_tokens") or 0)
    except Exception:                                        # noqa: BLE001
        mt = 0
    if mt >= ctx:
        # 输出上限 >= 窗口时服务端会判超长；本地档一律收到半个窗口
        mp["max_tokens"] = max(1, ctx // 2)
        clamped = mt
    if not cl.save(cfg):
        return False, "写配置失败（见上方错误）"
    ok2, err = _reload_config()
    lines = ["已切换：%s（%s · %s）" % (name, label, _fmt_size(c.get("size")))]
    lines.append("模型文件：%s" % path)
    if draft:
        lines.append("草案档（投机解码）：%s" % os.path.basename(draft))
    lines.append("端点：%s ｜ 上下文：%s" % (endpoint, ctx))
    if clamped:
        lines.append("输出上限按窗口收窄：%d -> %d" % (clamped, mp["max_tokens"]))
    if not ok2:
        lines.append("（配置已写，但热加载失败：%s；重启后生效）" % err)
    # 预设提示：本地模型配 max 档的固定开销很大（首次提示词要按万字符算）
    preset = str(cfg.get("current_preset") or "").strip().lower()
    if preset not in ("", "local", "low"):
        lines.append("提示：当前档位「%s」的固定开销偏大；本地模型建议进界面用 /preset "
                     "选「本地（janas）」档。" % preset)

    # 服务里装的还是旧模型？两种引擎都不支持热换，必须重启才生效
    try:
        healthy = ll.is_healthy(endpoint)
        loaded = ll.loaded_model_name(endpoint) if healthy else ""
    except Exception:                                        # noqa: BLE001
        healthy, loaded = False, ""
    if loaded and not _model_matches(loaded, sid, path):
        lines.append("")
        lines.append("[!!] 本地服务正在跑 %s，新模型要重启服务才生效。" % loaded)
        do_restart = bool(restart)
        if not do_restart and (interactive if interactive is not None
                               else _stdin_isatty()):
            try:
                ans = input("现在重启本地服务？[Y/n] ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                ans = "n"
            do_restart = ans in ("", "y", "yes")
        if do_restart:
            ok3, msg3 = _start_or_restart_server(endpoint)
            lines.append(("[ok] " if ok3 else "[!!] ") + msg3)
        else:
            lines.append("已跳过重启：旧的还在跑。稍后执行 `xlly model switch --restart` "
                         "或在菜单里重切一次并选重启。")
    elif not healthy:
        lines.append("本地服务当前没运行：第一次请求会按新配置自动拉起。")
    return True, "\n".join(lines)


def _stdin_isatty():
    try:
        import sys
        return bool(sys.stdin.isatty())
    except Exception:                                        # noqa: BLE001
        return False


def apply(target, restart=False, interactive=None):
    """切换模型。返回 (ok, 给人看的多行说明)。"""
    cands = candidates()
    c = _resolve(cands, target)
    if c is None:
        return False, "没有这个模型：%s\n运行 xlly model switch 看清单" % target
    if c.get("current"):
        return True, "已经是当前模型：%s（未改动）" % c.get("name")
    if c.get("kind") == "local":
        return _apply_local(c, restart=restart, interactive=interactive)
    return _apply_cloud(c)
