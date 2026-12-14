# -*- coding: utf-8 -*-
r"""agent's lang 的能力清单（caps）：让路由知道**每台设备能干什么**。

[2026-10-17 新增·v2 M2「能力清单与路由」] 对应设计稿 §5.2.1 与 §4.3。

红线（设计稿 §5.2.1 / §8 铁律）：
  · 组装 caps **不许触发 `tools.ensure_loaded()`**（启动链大头 0.4~0.7 秒）——
    只读"完整加载过没有"的标志，如实写 `tools.loaded=false`；
    只有显式 `build(load_tools=True)`（peer_caps 工具）才加载。
  · 零新依赖：git 短哈希直接读 `.git/HEAD`（不 spawn 子进程、不引库）。
  · 不许编数字：拿不到就 null（电量/git/技能数都如实），绝不假装。

对外（懒加载；**不**进 `agents_lang/__init__` 的启动链）：
    build(load_tools=False)   组装本机 caps（60 秒内存缓存）
    cached(name, ttl=300)     读 data/agents_lang_caps.json 里某台的能力（过期回 {}）
    store(name, caps)         把某台能力写进缓存（遵循 save_json 的 (ok, why) 契约）
    probe(peer)               现场问对端要 caps（status 回信 extra.caps）并落缓存
    route(need_tags)          收名册 caps -> router.rank_peers（**建议不是命令**）
    local_version() / drift(caps)   版本漂移判定（B-05）
"""
from __future__ import annotations

import os
import time

from . import registry as R
from ..utils import io as _io

#: 本机 caps 的内存缓存有效秒数（设计稿 §5.2.1「懒构建 + 60s 内存缓存」）
MEM_TTL = 60
#: 名册缓存的默认新鲜期（秒，设计稿 §4.3）
CACHE_TTL = 300

#: 内存缓存（单进程内 best-effort：并发最坏是重建一次，没有一致性问题）
_MEM = {"ts": 0.0, "caps": None}


def _cfg(name, default=None):
    try:
        from .. import config as _c
        return getattr(_c, name, default)
    except Exception:                                            # noqa: BLE001
        return default


def store_path() -> str:
    """能力缓存文件（跟名册/outbox 同目录同口径）。"""
    return R.store_path().replace("agents_lang.json", "agents_lang_caps.json")


def _now() -> float:
    return time.time()


# ── 本机组装 ────────────────────────────────────────────────
def _platform_tag() -> str:
    try:
        from ..platforms import current_platform_name
        return str(current_platform_name() or "")
    except Exception:                                            # noqa: BLE001
        return ""


def _manual_tags() -> list:
    raw = str(_cfg("AGENTS_LANG_CAPS_TAGS", "") or "")
    out = []
    for t in raw.replace("，", ",").replace("；", ",").replace(";", ",").split(","):
        t = t.strip()
        if t and t not in out:
            out.append(t)
    return out


def _tags() -> list:
    """工具标签 = 平台固有标签 + 手填标签（确定性、零扫描）。"""
    out = []
    p = _platform_tag()
    if p:
        out.append(p)
    for t in _manual_tags():
        if t not in out:
            out.append(t)
    return out


def _python_version() -> str:
    try:
        import platform as _pf
        return str(_pf.python_version())
    except Exception:                                            # noqa: BLE001
        return ""


def _git() -> str:
    """当前代码的 git 短哈希：直接读 .git/HEAD（零子进程）。拿不到回 ""。"""
    try:
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        with open(os.path.join(root, ".git", "HEAD"), encoding="utf-8") as f:
            head = f.read().strip()
        if head.startswith("ref:"):
            ref = head.split(":", 1)[1].strip()
            with open(os.path.join(root, ".git", ref), encoding="utf-8") as f:
                head = f.read().strip()
        return head[:7] if head else ""
    except Exception:                                            # noqa: BLE001
        return ""


def _tools() -> dict:
    """工具面快照：只读"完整加载过没有"的标志（**绝不触发 ensure_loaded**）。"""
    out = {"loaded": False, "count": None}
    try:
        from ..tools import _LOADED as _tl
        from ..tools import registry as _TR
        out["loaded"] = bool(_tl)
        if _tl:
            out["count"] = len(_TR.TOOL_MAP)
    except Exception:                                            # noqa: BLE001
        pass
    return out


def _skills() -> dict:
    """技能面：数量 + 名字集摘要（digest = 排序后名字的 sha1 前 8 位）。

    只读目录结构（每个技能一个 <名字>/SKILL.md），不解析正文——它是
    "两端能力集是否一致"的对照物，不做内容级比对。读不到就如实 null。
    """
    import hashlib
    try:
        from .. import config as _c
        d = os.path.join(str(_c.ROOT_DIR), "skills")
        if not os.path.isdir(d):
            return {"count": 0, "digest": None}
        names = []
        for entry in sorted(os.listdir(d)):
            if os.path.isfile(os.path.join(d, entry, "SKILL.md")):
                names.append(entry)
        digest = None
        if names:
            h = hashlib.sha1("\n".join(names).encode("utf-8")).hexdigest()[:8]
            digest = "sha1:" + h
        return {"count": len(names), "digest": digest}
    except Exception:                                            # noqa: BLE001
        return {"count": None, "digest": None}


def _resources() -> dict:
    """资源面：电量（只有 Termux 上的既有读取器，其它平台如实 null）。"""
    out = {"battery_pct": None, "charging": None}
    try:
        if _platform_tag() == "termux":
            from ..tools.android import get_battery
            pct, st = get_battery()
            if isinstance(pct, (int, float)):
                out["battery_pct"] = int(pct)
            if st:
                out["charging"] = str(st).lower() in ("charging", "full")
    except Exception:                                            # noqa: BLE001
        pass
    return out


def _assemble() -> dict:
    """真正组装一份新 caps（build() 的缓存层在它外面）。"""
    out = {
        "v": 2,
        "version": "",
        "git": "",
        "platform": "",
        "python": "",
        "model": "",
        "arch": "",
        "role": str(_cfg("AGENTS_LANG_ROLE", "master")),
        "busy": "",
        "tools": {"loaded": False, "count": None, "tags": _tags()},
        "skills": {"count": None, "digest": None},
        "resources": {"battery_pct": None, "charging": None},
        "ts": round(_now(), 3),
    }
    try:
        from .. import __version__
        out["version"] = str(__version__)
    except Exception:                                            # noqa: BLE001
        pass
    out["git"] = _git()
    out["platform"] = _platform_tag()
    out["python"] = _python_version()
    try:
        from .. import config as _c
        out["model"] = str(getattr(_c, "MODEL", "") or "")
    except Exception:                                            # noqa: BLE001
        pass
    try:
        from ..arch import current_name
        out["arch"] = str(current_name() or "")
    except Exception:                                            # noqa: BLE001
        pass
    try:
        from . import service as _S
        out["busy"] = str((_S._BUSY.get("task") or ""))[:80]
    except Exception:                                            # noqa: BLE001
        pass
    out["tools"].update(_tools())
    out["skills"] = _skills()
    out["resources"] = _resources()
    return out


def build(load_tools: bool = False) -> dict:
    """组装**本机** caps（60 秒内存缓存，多数调用应走缓存）。

    `load_tools=True`：显式请求把工具面加载完整（peer_caps 工具专用；慢但诚实）。
    默认 False 时**绝不**触发 ensure_loaded —— 这是性能红线（设计稿 §5.2.1）。
    """
    now = _now()
    if not load_tools:
        c = _MEM.get("caps")
        try:
            fresh = c is not None and (now - float(_MEM.get("ts") or 0)) < MEM_TTL
        except (TypeError, ValueError):
            fresh = False
        if fresh:
            return dict(c)
    if load_tools:
        try:
            from ..tools import ensure_loaded
            ensure_loaded()
        except Exception:                                        # noqa: BLE001
            # 加载失败不拦 caps：tools.loaded 会如实为 false（调用方看得见）
            pass
    caps = _assemble()
    _MEM["caps"] = caps
    _MEM["ts"] = _now()
    return dict(caps)


# ── 名册缓存（data/agents_lang_caps.json）────────────────────
def _load_store() -> dict:
    d = _io.load_json(store_path(), {}) or {}
    return d if isinstance(d, dict) else {}


def _rec_of(name: str) -> dict:
    n = R.clean_name(name)
    if not n:
        return {}
    peers = _load_store().get("peers")
    if not isinstance(peers, dict):
        return {}
    rec = peers.get(n)
    return rec if isinstance(rec, dict) else {}


def store(name: str, caps: dict) -> bool:
    """把某台的能力写进缓存。返回是否**真的**写盘成功（R8 口径）。"""
    n = R.clean_name(name)
    if not n or not isinstance(caps, dict) or not caps:
        return False
    data = _load_store()
    peers = data.get("peers")
    if not isinstance(peers, dict):
        peers = {}
    peers[n] = {"caps": dict(caps), "fetched": round(_now(), 3), "ttl": CACHE_TTL}
    data["peers"] = peers
    data["updated"] = R._now_str()
    try:
        ok, _why = _io.save_json(store_path(), data)
    except Exception:                                            # noqa: BLE001
        return False
    if not ok:
        return False
    return True


def cached(name: str, ttl: int = CACHE_TTL) -> dict:
    """读某台的能力缓存。过期/没有/坏记录一律回 {}（空=没数据，不是"它没能力"）。"""
    rec = _rec_of(name)
    if not rec:
        return {}
    caps = rec.get("caps")
    if not isinstance(caps, dict) or not caps:
        return {}
    try:
        age = _now() - float(rec.get("fetched") or 0)
    except (TypeError, ValueError):
        return {}
    if age > float(ttl):
        return {}
    return dict(caps)


def age(name: str):
    """缓存的年龄（秒）；没有缓存/坏记录回 None（不编数字）。"""
    rec = _rec_of(name)
    if not rec:
        return None
    try:
        return max(0.0, _now() - float(rec.get("fetched") or 0))
    except (TypeError, ValueError):
        return None


def local_age():
    """[2026-10-17 新增·v2 M3] 本机 caps 内存快照的年龄（秒）。

    peers 端点扩展字段 `caps_age` 用它：告诉对端"我对自己的认知有多旧"。
    从没组装过（内存里没有）/坏记录回 None（不编数字）。
    """
    if _MEM.get("caps") is None:
        return None
    try:
        return max(0.0, _now() - float(_MEM.get("ts") or 0))
    except (TypeError, ValueError):
        return None


# ── 现场取（问对端要 status 回信的 extra.caps）────────────────
def probe(peer: dict, timeout=None) -> dict:
    """问对端要能力清单并落缓存。返回：
        {"ok":True, "caps":{...}, "stale_peer":False, "stored":bool}
        {"ok":True, "caps":None,  "stale_peer":True}   对端是老版本（没带 caps）
        {"ok":False, "error":..., "caps":None}          连不上/被拒（reachable=True 时=
                                                        在线但组装失败，不当作离线）
    """
    p = peer or {}
    if not p:
        return {"ok": False, "error": "没有这个 peer", "caps": None}
    try:
        from . import transport as _T
        r = _T.fetch_caps(p, timeout=timeout)
    except Exception as e:                                       # noqa: BLE001
        return {"ok": False, "error": "%s: %s" % (type(e).__name__, e), "caps": None,
                "peer": p.get("name")}
    if not r.get("ok"):
        return {"ok": False, "error": str(r.get("error") or "?"), "caps": None,
                "peer": p.get("name")}
    caps = r.get("caps")
    if isinstance(caps, dict) and caps:
        stored = store(str(p.get("name") or ""), caps)
        return {"ok": True, "caps": caps, "stale_peer": False, "stored": stored,
                "peer": p.get("name")}
    if r.get("error"):
        return {"ok": False, "error": str(r.get("error")), "caps": None,
                "reachable": True, "peer": p.get("name")}
    return {"ok": True, "caps": None, "stale_peer": True, "stored": False,
            "peer": p.get("name")}


# ── 路由（收集 + 交给纯函数 router.rank_peers）────────────────
def route(need_tags=(), timeout=None) -> dict:
    """收集名册能力 -> 派活建议。**建议不是命令**（最终由 peer_task name= 决定）。

    缓存优先；没有缓存的现场问（每台最多 timeout 秒，默认 AGENTS_LANG_FLEET_TIMEOUT=3）——
    探活失败会如实进 errors 并标记 online=False（router 会把它排除出建议）。
    """
    from . import router as RT
    need = [str(t).strip() for t in (need_tags or []) if str(t).strip()]
    try:
        to = float(timeout if timeout else _cfg("AGENTS_LANG_FLEET_TIMEOUT", 3) or 3)
    except (TypeError, ValueError):
        to = 3.0
    peers = []
    caps_by = {}
    errors = []
    for p in R.list_peers(include_disabled=False):
        if R.is_self(p):
            continue
        q = dict(p)
        name = str(q.get("name") or "")
        c = cached(name)
        if c:
            caps_by[name] = c
        else:
            r = probe(q, timeout=to)
            if r.get("ok"):
                q["online"] = True
                if isinstance(r.get("caps"), dict):
                    caps_by[name] = r["caps"]
            else:
                # reachable=True：网络上通了、只是 caps 组装失败 → 不算离线
                q["online"] = True if r.get("reachable") else False
                errors.append({"name": name, "error": r.get("error")})
        peers.append(q)
    ranked = RT.rank_peers(peers, caps_by, need_tags=need)
    drift_map = {}
    for name, c in caps_by.items():
        w = drift(c)
        if w:
            drift_map[name] = w
    return {"ok": True, "ranked": ranked, "errors": errors, "drift": drift_map,
            "need_tags": need, "local": local_version()}


# ── 版本漂移判定（B-05）────────────────────────────────────
def local_version() -> tuple:
    """本机 (version, git短哈希)；拿不到的部分回 ""。"""
    v = ""
    try:
        from .. import __version__
        v = str(__version__)
    except Exception:                                            # noqa: BLE001
        pass
    return v, _git()


def drift(caps: dict) -> str:
    """对端 caps 与本机的版本漂移判定。

    一致（或对端没报版本=未知）回空串；不一致回人话提示（调用方"显著提示"）。
    """
    if not isinstance(caps, dict) or not caps:
        return ""
    lv, lg = local_version()
    rv = str(caps.get("version") or "")
    rg = str(caps.get("git") or "")
    if not rv:
        return ""
    lb = " (%s)" % lg if lg else ""
    rb = " (%s)" % rg if rg else ""
    if lv and rv != lv:
        return ("版本漂移：本机 %s%s vs 对端 %s%s —— 先同步两端代码，再互派活"
                % (lv, lb, rv, rb))
    if lv and rv == lv and rg and lg and rg != lg:
        return ("版本相同但代码不同（git %s vs %s）—— 建议两端同步后再互派活"
                % (lg, rg))
    return ""
