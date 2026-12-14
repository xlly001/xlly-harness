# -*- coding: utf-8 -*-
r"""agent's lang 的**名册**：设置里那个「agents 组」就是它。

一条 peer 长这样：
    {"name": "phone", "host": "192.168.1.7", "port": 8765,
     "tags": ["phone"], "enabled": true, "note": "家里的手机"}

两处来源（合并，JSON 覆盖 config）：
  1. `config.toml` 的 `[agents] peers = "phone@192.168.1.7:8765, usb@1.2.3.4:8765"` —— 好写；
  2. `data/agents_lang.json` —— 给设置界面/命令增删改用，JSON 里有的以 JSON 为准。

本机自己的名字（self_name）也从这里出：设置里的 `[agents] self_name`，
没有就用平台名（win/linux/macos/termux），再没有就用主机名。
"""
from __future__ import annotations

import os
import re
import socket
import threading

from ..utils import io as _io

DEFAULT_PORT = 8765
_BAD_NAME = re.compile(r"[^\w\u4e00-\u9fa5.-]")


def store_path() -> str:
    try:
        from .. import config as _c
        return os.path.join(_c.ROOT_DIR, "agents_lang.json")
    except Exception:                                            # noqa: BLE001
        return os.path.join(os.path.expanduser("~"), ".xlly_harness", "agents_lang.json")


def _cfg(name, default=None):
    try:
        from .. import config as _c
        return getattr(_c, name, default)
    except Exception:                                            # noqa: BLE001
        return default


def self_name() -> str:
    """本机在群里的名字：配置 > 平台名 > 主机名。"""
    n = str(_cfg("AGENTS_LANG_SELF_NAME", "") or "").strip()
    if n:
        return clean_name(n)
    try:
        from ..platforms import current_platform_name
        p = str(current_platform_name() or "").strip()
        if p:
            return clean_name(p)
    except Exception:                                            # noqa: BLE001
        pass
    try:
        return clean_name(socket.gethostname() or "self")
    except Exception:                                            # noqa: BLE001
        return "self"


def clean_name(name: str) -> str:
    n = _BAD_NAME.sub("-", str(name or "").strip())[:32]
    return n or "peer"


def normalize_host(host: str) -> str:
    """host 允许：IP（v4/v6 字面量）、域名、`host:port`、带 http(s):// 前缀。"""
    h = str(host or "").strip()
    h = re.sub(r"^https?://", "", h, flags=re.I).strip().rstrip("/")
    return h


def parse_target(target: str) -> dict:
    """`name@host:port` / `host:port` / `host` -> peer 草稿。

    [IPv6 / 多地址] host 部分可以是**地址列表**，用 `|` 分隔（`,` 是 peer 之间的分隔符，
    所以列表内不能再有逗号）：`cloud@[2402:...:0]:8765|cloud.example:8765`
    顺序即优先级（v6 写前面，通不过才回落后面的）。
    """
    t = normalize_host(target)
    name = ""
    if "@" in t:
        name, t = t.split("@", 1)
        name = clean_name(name)
    addr = t.strip()
    first = addr.replace("|", ",").split(",")[0].strip()
    port = DEFAULT_PORT
    host = first
    if first.startswith("["):                 # IPv6 字面量 [::1]:8765
        m = re.match(r"^\[(.+)\](?::(\d+))?$", first)
        if m:
            host, port = m.group(1), int(m.group(2) or DEFAULT_PORT)
    elif first.count(":") == 1:
        h, _, p = first.partition(":")
        if p.isdigit():
            host, port = h, int(p)
    elif first.count(":") > 1:                # 裸 IPv6
        host = first
    if not host:
        raise ValueError("目标里没有主机：%r" % target)
    return {"name": name or clean_name(host), "host": addr,
            "port": int(port), "tags": [], "enabled": True, "note": ""}


def parse_config_peers(raw) -> list:
    """config 里的紧凑写法 -> peer 列表：`phone@192.168.1.7:8765, usb@a.b.c:8765`。

    也接受 JSON 数组（想写细一点时用）。
    """
    # [2026-10-28 修·真缺陷] 支持 `[agents.peers]` 写成 TOML 表的形态：
    #   [agents.peers]
    #   devB = "http://127.0.0.1:8765"
    # 原来只认紧凑串/JSON 数组，表进来被 str() 成 Python repr，解析出 0 个 peer。
    if isinstance(raw, dict):
        # 逐项交给 parse_target：它负责剥 scheme、拆 host:port、IPv6 方括号等，
        # 返回的才是 list_peers/_fill 认得的 {name, host, port, ...} 形状。
        _out = []
        for _name, _target in raw.items():
            _t = str(_target or "").strip()
            if not _t:
                continue
            _t = re.sub(r"^[A-Za-z][A-Za-z0-9+.-]*://", "", _t)
            try:
                _out.append(parse_target("%s@%s" % (str(_name), _t)))
            except ValueError:
                continue
        return _out
    s = str(raw or "").strip()
    if not s:
        return []
    if s.startswith("{") and ":" in s:
        try:
            from ..config_loader import coerce_structured
            _d = coerce_structured(s)
            if isinstance(_d, dict):
                return [{"name": str(_n), "url": str(_u)}
                        for _n, _u in _d.items() if str(_u or "").strip()]
        except Exception:                                    # noqa: BLE001
            pass
    if s.startswith("["):
        try:
            import json
            arr = json.loads(s)
            return [p for p in (arr if isinstance(arr, list) else []) if isinstance(p, dict)]
        except Exception:                                        # noqa: BLE001
            return []
    out = []
    for part in re.split(r"[,;\n]+", s):
        part = part.strip()
        if not part:
            continue
        try:
            out.append(parse_target(part))
        except ValueError:
            continue
    return out


def _load_raw() -> dict:
    d = _io.load_json(store_path(), {}) or {}
    return d if isinstance(d, dict) else {}


def save_raw(data: dict) -> bool:
    """存名册，**返回真实成败**。

    [2026-10-13 修·审计发现] 原来是 `_io.save_json(...); return True` ——
    把写盘的返回值丢掉了，于是签名写着 `-> bool` 却恒为 True：盘满/只读时
    上层以为"名册已存"，而盘上什么都没变（`list_peers` 读不到、跨设备就找不到
    对端，但没有任何报错）。`utils.io.save_json` 现在返回 `(ok, why)`，照实返回。
    """
    try:
        ok, why = _io.save_json(store_path(), data or {})
        if not ok:
            from ..quiet import note as _qnote
            _qnote(RuntimeError("名册写入失败：%s" % why),
                   "agents_lang/registry:save_raw")
        return bool(ok)
    except Exception:                                            # noqa: BLE001
        return False


def list_peers(include_disabled: bool = True) -> list:
    """名册 = config 里的 + JSON 里的（同名以 JSON 为准），按名字排序。"""
    out = {}
    for p in parse_config_peers(_cfg("AGENTS_LANG_PEERS", "")):
        out[clean_name(p.get("name"))] = _fill(p)
    raw = _load_raw()
    for p in raw.get("peers") or []:
        if isinstance(p, dict):
            out[clean_name(p.get("name"))] = _fill(p)
    items = list(out.values())
    if not include_disabled:
        items = [p for p in items if p.get("enabled", True)]
    return sorted(items, key=lambda p: str(p.get("name")))


def _fill(p: dict) -> dict:
    q = {"name": clean_name(p.get("name")), "host": normalize_host(p.get("host")),
         "port": int(p.get("port") or DEFAULT_PORT), "tags": list(p.get("tags") or []),
         "enabled": bool(p.get("enabled", True)), "note": str(p.get("note") or "")}
    # [2026-10-11] TLS 固定指纹：这两个字段要能随名册存（紧凑写法表达不了，用 JSON 名册）
    sc = str(p.get("scheme") or "").strip().lower()
    if sc in ("http", "https"):
        q["scheme"] = sc
    ca = str(p.get("ca") or "").strip()
    if ca:
        q["ca"] = ca
    # [2026-10-17 v2 M1] per-peer 子口令：只从 JSON 名册读；显示层永远打码；
    # 不落审计、不进日志、不在 peers 端点回显（见 routes 的脱敏）。
    sx = str(p.get("secret") or "").strip()
    if sx:
        q["secret"] = sx
    # [2026-10-17 v2 M6] 自动发现标记：只有信标入册的条目才有这两个键；
    # 手填/config 条目没有 -> 与以前逐字节一致（TTL 清理也只看这两个字段）。
    if p.get("discovered") is True:
        q["discovered"] = True
        try:
            q["last_seen"] = float(p.get("last_seen") or 0)
        except (TypeError, ValueError):
            q["last_seen"] = 0.0
    return q


def get(name: str) -> dict:
    n = clean_name(name)
    for p in list_peers():
        if p["name"] == n:
            return p
    return {}


def upsert(name: str, host: str, port: int = 0, tags=None, enabled: bool = True,
           note: str = "", secret=None) -> dict:
    """加/改一个 peer，写进 JSON 名册。返回写好的那条。

    [2026-10-17 v2 M1] `secret` 参数：None=不动原有子口令（enable/改地址不会顺手清掉）；
    空串=显式清除；非空=设置。子口令只存 JSON 名册，永远不回显。
    """
    peer = _fill({"name": name, "host": host, "port": port or DEFAULT_PORT,
                  "tags": tags or [], "enabled": enabled, "note": note})
    if secret is None:
        old = get(peer["name"])
        if old.get("secret"):
            peer["secret"] = old["secret"]
    else:
        sx = str(secret or "").strip()
        if sx:
            peer["secret"] = sx
    # 允许"只记名、没有地址"的条目（enabled=False）：从机自动登记主时，
    # 主的地址可能是 NAT 后的私网地址、甚至拿不到 —— 记下来是为了"谁找过我"看得见。
    if not peer["host"] and peer.get("enabled", True):
        raise ValueError("host 不能为空")
    if not (0 < int(peer["port"]) < 65536):
        raise ValueError("端口不合法：%r" % port)
    raw = _load_raw()
    peers = [p for p in (raw.get("peers") or []) if isinstance(p, dict)
             and clean_name(p.get("name")) != peer["name"]]
    peers.append(peer)
    raw["peers"] = peers
    raw["updated"] = _now_str()
    # [2026-10-13 修·审计发现] `save_raw` 现在会如实返回成败，这里**必须**接住：
    # 原来写盘失败也照旧 `return peer`，调用方（工具层/自动登记）以为设备已加进名册，
    # 而盘上没有 —— 重启后名册空，"刚才明明加上了"就成了无解的怪事。
    # 失败就如实抛，让工具层把真实原因报给用户。
    if not save_raw(raw):
        raise RuntimeError("名册写入失败（%s 未能落盘）" % peer["name"])
    return peer


def remove(name: str) -> bool:
    n = clean_name(name)
    raw = _load_raw()
    peers = [p for p in (raw.get("peers") or []) if isinstance(p, dict)
             and clean_name(p.get("name")) != n]
    changed = len(peers) != len(raw.get("peers") or [])
    raw["peers"] = peers
    raw["updated"] = _now_str()
    # [2026-10-13 修·审计发现] 同 upsert：写盘失败就不能说"已删除/已改动"。
    # 原来照样 `return changed`，调用方（/agents rm）以为删掉了，实际盘上还在 ——
    # 下次启动它又回来了。失败即如实报 False（并把原因写进审计，见 save_raw）。
    if not save_raw(raw):
        return False
    return changed


def enable(name: str, on: bool) -> bool:
    p = get(name)
    if not p:
        return False
    upsert(p["name"], p["host"], p["port"], p["tags"], bool(on), p["note"])
    return True


def set_secret(name: str, value) -> bool:
    """设/清某台的 per-peer 子口令（空串=清除）。返回是否写盘成功。"""
    p = get(name)
    if not p:
        return False
    upsert(p["name"], p["host"], p["port"], p["tags"], p["enabled"], p["note"],
           secret=str(value or ""))
    return True


def self_port() -> int:
    """本机 agent 服务端口（用来判断"这个回环地址是不是我自己"）。"""
    try:
        from .. import config as _c
        return int(getattr(_c, "AGENTS_LANG_PORT", DEFAULT_PORT) or DEFAULT_PORT)
    except Exception:                                            # noqa: BLE001
        return DEFAULT_PORT


def is_self(peer: dict) -> bool:
    """是不是指向本机自己 —— 自我发消息会造成回环风暴，必须拦住。

    判据（两条，任一成立即算自己）：
      · 名字就是本机的 self_name；
      · 回环地址 **且端口也是本机端口**（同一台机器上跑两个实例、
        端口不同时，那是"另一个 agent"，应该允许互联 —— 实测测试就是这么跑的）。
    """
    if not peer:
        return False
    if clean_name(peer.get("name")) == self_name():
        return True
    h = str(peer.get("host") or "").strip().lower()
    if h in ("127.0.0.1", "localhost", "::1", "0.0.0.0"):
        try:
            return int(peer.get("port") or DEFAULT_PORT) == self_port()
        except (TypeError, ValueError):
            return True
    return False


def _now_str() -> str:
    import time
    return time.strftime("%Y-%m-%d %H:%M:%S")


def learn_peer(name: str, host: str = "", port: int = 0, note: str = "",
               tags=None) -> dict:
    """[主从模式] 谁来找过我，就把它记进名册（auto_learn）。

    为什么要它：主人的口径是「主 agent 在设置里加设备就能用」——
    从机**不该**还得手工把主加一遍。收到主的第一条消息时自动登记，
    这样 `/agents` 里能看见"谁找过我"，也能反向主动找它（如果地址可达）。
    """
    n = clean_name(name)
    if not n:
        return {}
    old = get(n)
    if old:
        return old                                   # 已有就不覆盖（别把用户填的 IP 冲掉）
    if host or port:
        return upsert(n, host, port or DEFAULT_PORT, tags or ["auto"],
                      note=note or "自动登记", enabled=bool(host))
    return upsert(n, "", DEFAULT_PORT, tags or ["auto"], note=note or "自动登记（地址未知）",
                  enabled=False)


# ── [2026-10-17 v2 M6·F 发现与延迟] 信标入册 / TTL 清理 / 来源 IP 更新 ──
# 设计稿 §5.6：信标是明文无认证的，只影响"看得见谁"；入册绝不覆盖已有条目。
def learn_discovered(name: str, host: str, port: int = 0,
                     seen_at: float = None) -> dict:
    """收到一个 UDP 信标时入册（设计稿 §5.6.1）。返回名册条目或 {}。

    规则（钉死）：
      · 已有同名条目（手填/config/自动登记）-> **绝不覆盖**（F-03）；若它本身是
        discovered 条目，只刷新 last_seen（TTL 续期）与地址（自动拿到的，允许跟随）；
      · 新增时 tags=["discovered"] + JSON 带 "discovered": true + last_seen；
      · 名字是本机自己 -> 不入册（信标回路会把本机列进自己的名册）。
    """
    import time as _t
    n = clean_name(name)
    if not n or n == self_name():
        return {}
    now = float(seen_at if seen_at is not None else _t.time())
    old = get(n)
    if old:
        if old.get("discovered"):
            return _update_discovered(n, host, port, now) or old
        return old
    raw = _load_raw()
    peers = [p for p in (raw.get("peers") or []) if isinstance(p, dict)]
    rec = {"name": n, "host": normalize_host(host), "port": int(port or DEFAULT_PORT),
           "tags": ["discovered"], "enabled": True, "note": "UDP 信标自动发现",
           "discovered": True, "last_seen": round(now, 3)}
    peers.append(rec)
    raw["peers"] = peers
    raw["updated"] = _now_str()
    if not save_raw(raw):
        return {}
    return _fill(rec)


def _update_discovered(name: str, host: str, port: int, now: float) -> dict:
    """刷新 discovered 条目的地址与 last_seen（只对它自己）。写失败返回 {}。"""
    raw = _load_raw()
    peers = [p for p in (raw.get("peers") or []) if isinstance(p, dict)]
    hit = None
    for p in peers:
        if clean_name(p.get("name")) == name and p.get("discovered") is True:
            h = normalize_host(host)
            if h:
                p["host"] = h
            if port:
                p["port"] = int(port)
            p["last_seen"] = round(now, 3)
            hit = p
            break
    if hit is None:
        return {}
    raw["peers"] = peers
    raw["updated"] = _now_str()
    if not save_raw(raw):
        return {}
    return _fill(hit)


def prune_discovered(ttl: float = None, now: float = None) -> list:
    """清掉 TTL 过期的 discovered 条目（设计稿 §5.6.1）。

    **只动 discovered 条目**：手填/config/自动登记（auto）条目一个不碰。
    返回被清掉的名字列表；没得清返回 []；写盘失败什么都不动（如实返回 []）。
    """
    import time as _t
    if ttl is None:
        try:
            ttl = float(_cfg("AGENTS_LANG_DISCOVERY_TTL", 60) or 60)
        except (TypeError, ValueError):
            ttl = 60.0
    n0 = float(now if now is not None else _t.time())
    raw = _load_raw()
    peers = [p for p in (raw.get("peers") or []) if isinstance(p, dict)]
    gone = []
    keep = []
    for p in peers:
        if p.get("discovered") is True:
            try:
                ls = float(p.get("last_seen") or 0)
            except (TypeError, ValueError):
                ls = 0.0
            if ls > 0 and (n0 - ls) > float(ttl):
                gone.append(clean_name(p.get("name")))
                continue
        keep.append(p)
    if not gone:
        return []
    raw["peers"] = keep
    raw["updated"] = _now_str()
    if not save_raw(raw):
        return []
    return gone


def update_from_source(name: str, ip: str, port: int = 0) -> bool:
    """收到**验签通过**的消息时，用来源 IP 更新该 peer 的地址（设计稿 §5.6.2）。

    三态（F-04）：
      · 地址为空的条目 -> 填上来源 IP（name-only 条目第一次"看见"它从哪来）；
      · 带 auto/discovered 的条目 -> 跟到来源 IP（DHCP 换址自动跟随）；
      · 手填的地址 -> **永不覆盖**（与 learn_peer「已有不覆盖」同口径）。
    仅 http：条目带 scheme=https（经代理）时不更新（来源 IP 是代理的，不可信）。
    返回是否真的改了盘。
    """
    import time as _t
    n = clean_name(name)
    src = normalize_host(ip)
    if not n or not src:
        return False
    old = get(n)
    if not old:
        return False
    if str(old.get("scheme") or "").lower() == "https":
        return False
    tags = [str(x) for x in (old.get("tags") or [])]
    auto = bool(old.get("discovered")) or ("auto" in tags) or ("discovered" in tags)
    if old.get("host") and not auto:
        return False
    want_port = int(port) if port else int(old.get("port") or 0)
    if str(old.get("host") or "") == src and int(old.get("port") or 0) == want_port \
            and not old.get("discovered"):
        return False
    # 直接改 raw 保住所有字段（scheme/ca/secret/tags/note 一律不动）
    raw = _load_raw()
    peers = [p for p in (raw.get("peers") or []) if isinstance(p, dict)]
    hit = None
    for p in peers:
        if clean_name(p.get("name")) == n:
            p["host"] = src
            if want_port:
                p["port"] = want_port
            if p.get("discovered") is True:
                p["last_seen"] = round(_t.time(), 3)
            hit = p
            break
    if hit is None:
        return False
    raw["peers"] = peers
    raw["updated"] = _now_str()
    return save_raw(raw)


# ── long-poll 唤醒（v2 M6，设计稿 §5.6.3）──────────────────────
_WAKE = None
_WAKE_LOCK = threading.Lock()


def _wake_event():
    """进程内唤醒闸：queue_task 落盘后 set；fetch_queued 等它（跨进程靠重读文件兜底）。"""
    global _WAKE
    with _WAKE_LOCK:
        if _WAKE is None:
            _WAKE = threading.Event()
        return _WAKE


def fetch_queued(to: str, limit: int = 5, wait: float = 0.0, poll: float = 0.5) -> tuple:
    """取给 `to` 的待办：返回 (tasks, cancels)；wait>0 时长轮询、超时回空。

    唤醒路径两条（照设计稿 §5.6.3）：
      · 本进程新活：queue_task 落盘后 set 打包 Event（立即醒）；
      · 跨进程新活：每 poll 秒重读 outbox 兜底（0.5s 默认，够跨设备/跨进程场景）。
    拿到任一条（或 wait=0）即返回；wait 秒内什么都没有 -> ([], [])。
    """
    import time as _t
    limit = max(1, int(limit or 5))
    wait = max(0.0, float(wait or 0.0))
    t0 = _t.time()
    ev = _wake_event()
    while True:
        got = take_queued(to, limit=limit)
        cancels = take_cancels(to)
        if got or cancels or wait <= 0:
            return got, cancels
        left = wait - (_t.time() - t0)
        if left <= 0:
            return [], []
        ev.wait(timeout=min(max(0.05, float(poll or 0.5)), left))
        ev.clear()


# ── 队列（pull 模式：主连不到从时，把活排队等从自己来取）──────
def outbox_path() -> str:
    return store_path().replace("agents_lang.json", "agents_lang_outbox.jsonl")


def _outbox_all() -> list:
    p = outbox_path()
    if not os.path.isfile(p):
        return []
    import json
    out = []
    try:
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            for ln in f:
                ln = ln.strip()
                if ln:
                    try:
                        out.append(json.loads(ln))
                    except ValueError:
                        continue
    except Exception:                                            # noqa: BLE001
        return []
    return out


def _outbox_write(items: list) -> bool:
    """写队列 outbox，返回 True/False。

    [2026-10-14 修·审计发现] 原来是直写、无 flush/fsync：U 盘掉电会得到半截队列。
    补 flush+fsync；失败仍返回 False —— 调用方**必须接住**（见 queue_task/
    take_queued/put_result）。
    """
    try:
        import json
        os.makedirs(os.path.dirname(outbox_path()) or ".", exist_ok=True)
        with open(outbox_path(), "w", encoding="utf-8") as f:
            for it in items:
                f.write(json.dumps(it, ensure_ascii=False) + "\n")
            f.flush()
            try:
                os.fsync(f.fileno())
            except Exception:                                    # noqa: BLE001
                pass
        return True
    except Exception:                                            # noqa: BLE001
        return False


def queue_task(to: str, text: str, kind: str = "task", task_id: str = "") -> dict:
    """把一条要发给 `to` 的活排进本机队列（等它来取）。返回这条记录。

    [2026-10-17 v2 M1] 新增租约/重投/取消/进度字段；旧记录缺这些字段时按默认值读
    （见 _reclaim_items / take_cancels），格式向后兼容。
    """
    import time as _t
    try:
        _maxa = max(1, int(_cfg("AGENTS_LANG_MAX_ATTEMPTS", 3) or 3))
    except (TypeError, ValueError):
        _maxa = 3
    items = _outbox_all()
    rid = task_id or ("q" + _t.strftime("%H%M%S") + str(_t.time_ns() % 10000))
    if not task_id:
        # [2026-10-17 修·M3 E-02 逮住] 本机时钟粒度粗：连发两条会撞 id
        # （win 上实测 300 次里 276 次同秒同尾号），撞了 put_result 会一次
        # 标中两条任务。只在真撞时才加后缀 —— 不撞时 id 与以前逐字节一致。
        _seen = {str(x.get("id") or "") for x in items}
        _base = rid
        _n = 1
        while rid in _seen:
            _n += 1
            rid = "%s-%d" % (_base, _n)
    rec = {"id": rid,
           "to": clean_name(to), "kind": kind, "text": str(text),
           "ts": _now_str(), "status": "pending", "result": "",
           "attempts": 0, "max_attempts": _maxa, "lease_until": 0,
           "cancel_requested": False, "progress": []}
    items.append(rec)
    # [2026-10-14 修·审计发现] 原实现忽略返回值：写盘失败上层仍以为已入队。
    if not _outbox_write(items):
        from ..quiet import note as _qnote
        _qnote(RuntimeError("队列 outbox 写入失败：任务并未真正入队"),
               "agents_lang/registry:queue_task")
        rec["stored"] = False
    else:
        rec["stored"] = True
        # [v2 M6] 叫醒本进程里正在 long-poll 的 fetch（跨进程由文件轮询兜底）
        _wake_event().set()
    return rec


def _reclaim_items(items: list, now: float = None) -> bool:
    """[v2 M1] 把**租约过期的 delivered** 回收成 pending；超 max_attempts 记 failed。

    就地修改 items，返回有没有改动。v1 旧记录没有 lease_until（=0）——不回收，
    行为与以前一致（delivered 永久）。取件/列表/回收三处都走它，规则只有一份。
    """
    import time as _t
    n = now if now is not None else _t.time()
    changed = False
    for it in items:
        if it.get("status") != "delivered":
            continue
        try:
            lu = float(it.get("lease_until") or 0)
        except (TypeError, ValueError):
            lu = 0
        if lu <= 0 or n <= lu:
            continue
        try:
            attempts = int(it.get("attempts") or 1)
        except (TypeError, ValueError):
            attempts = 1
        try:
            maxa = max(1, int(it.get("max_attempts") or 3))
        except (TypeError, ValueError):
            maxa = 3
        if attempts >= maxa:
            it["status"] = "failed"
            it["result"] = "重投 %d 次仍未完成（取件方可能反复掉线或崩溃）" % attempts
            it["done_ts"] = _now_str()
        else:
            it["status"] = "pending"
            it["lease_until"] = 0
        changed = True
    return changed


def reclaim(now: float = None) -> int:
    """显式执行一次回收。返回被回收（pending/failed）的条数；无改动返回 0。"""
    items = _outbox_all()
    before = sum(1 for it in items if it.get("status") == "delivered")
    if not _reclaim_items(items, now=now):
        return 0
    if not _outbox_write(items):
        from ..quiet import note as _qnote
        _qnote(RuntimeError("队列 outbox 写入失败：租约回收未落盘"),
               "agents_lang/registry:reclaim")
        return 0
    after = sum(1 for it in items if it.get("status") == "delivered")
    return max(0, before - after)


def take_queued(to: str, limit: int = 5, lease: int = None) -> list:
    """取出给 `to` 的待办（取走标记 delivered + 租约；不重复给）。

    [v2 M1] 取件先回收过期租约；交付时 attempts+=1、lease_until=now+lease。
    lease=0（或 AGENTS_LANG_LEASE_SECONDS=0）= 与 v1 一致：delivered 永久，不回收。
    """
    if lease is None:
        try:
            lease = int(_cfg("AGENTS_LANG_LEASE_SECONDS", 600) or 0)
        except (TypeError, ValueError):
            lease = 600
    lease = max(0, int(lease or 0))
    items = _outbox_all()
    changed = _reclaim_items(items)
    got = []
    import time as _t
    now = _t.time()
    for it in items:
        if it.get("to") == clean_name(to) and it.get("status") == "pending":
            try:
                it["attempts"] = int(it.get("attempts") or 0) + 1
            except (TypeError, ValueError):
                it["attempts"] = 1
            it["lease_until"] = round(now + lease, 3) if lease > 0 else 0
            it["status"] = "delivered"
            got.append(dict(it))
            changed = True
            if len(got) >= max(1, int(limit)):
                break
    if changed:
        # [2026-10-14 修·审计发现] 原实现忽略返回值：delivered 标记没落盘时会重复投递。
        if not _outbox_write(items):
            from ..quiet import note as _qnote
            _qnote(RuntimeError("队列 outbox 写入失败：delivered 标记未落盘，可能重复投递"),
                   "agents_lang/registry:take_queued")
    return got


def put_result(task_id: str, text: str, status: str = "done") -> bool:
    """把某条队列任务的结果写回去（从机跑完回传）。"""
    items = _outbox_all()
    hit = False
    for it in items:
        if it.get("id") == task_id:
            it["status"] = status
            it["result"] = str(text or "")[:8000]
            it["done_ts"] = _now_str()
            # [v2 M1] 完成回传即清取消标记（工作已结束，再标没有意义）
            it["cancel_requested"] = False
            hit = True
    if hit:
        # [2026-10-14 修·审计发现] 原实现忽略返回值：结果写盘失败上层仍以为已回传。
        if not _outbox_write(items):
            from ..quiet import note as _qnote
            _qnote(RuntimeError("队列 outbox 写入失败：任务结果未落盘"),
                   "agents_lang/registry:put_result")
    return hit


# ── [v2 M1] 取消 / 进度 / 单条查询（主侧 outbox 视角）──────────
def get_task(task_id: str) -> dict:
    """按 id 取一条队列记录（找不到返回空 dict）。"""
    for it in _outbox_all():
        if it.get("id") == task_id:
            return dict(it)
    return {}


def request_cancel(task_id: str) -> bool:
    """给一条还没跑完的队列任务打取消标记。找不到/已完成 -> False。"""
    items = _outbox_all()
    hit = False
    for it in items:
        if it.get("id") == task_id and it.get("status") in ("pending", "delivered"):
            it["cancel_requested"] = True
            hit = True
    if hit:
        if not _outbox_write(items):
            from ..quiet import note as _qnote
            _qnote(RuntimeError("队列 outbox 写入失败：取消标记未落盘"),
                   "agents_lang/registry:request_cancel")
            return False
    return hit


def take_cancels(to: str) -> list:
    """给 `to` 的、还没跑完但被要求取消的任务 id 列表（fetch 响应里下发）。"""
    return [str(it.get("id")) for it in _outbox_all()
            if it.get("to") == clean_name(to)
            and it.get("cancel_requested")
            and it.get("status") in ("pending", "delivered")]


def add_progress(task_id: str, text: str, phase: str = "", step=None) -> bool:
    """把一条进度写进任务的环形缓冲（保留最近 5 条）。找不到 -> False。"""
    items = _outbox_all()
    hit = False
    for it in items:
        if it.get("id") == task_id:
            ring = list(it.get("progress") or [])
            entry = {"ts": _now_str(), "text": str(text or "")[:500]}
            if phase:
                entry["phase"] = str(phase)[:40]
            if step is not None:
                entry["step"] = step
            ring.append(entry)
            it["progress"] = ring[-5:]
            hit = True
    if hit:
        if not _outbox_write(items):
            from ..quiet import note as _qnote
            _qnote(RuntimeError("队列 outbox 写入失败：进度未落盘"),
                   "agents_lang/registry:add_progress")
            return False
    return hit


def list_outbox(status: str = "", limit: int = 20) -> list:
    """看队列（谁排了活、有没有跑完、结果是什么）。顺带回收过期租约。"""
    items = _outbox_all()
    if _reclaim_items(items):
        _outbox_write(items)          # 失败也只是晚一轮回收，不打断查看
    if status:
        items = [x for x in items if x.get("status") == status]
    return items[-max(1, int(limit)):]


def outbox_counts() -> dict:
    """[2026-10-17 新增·v2 M3] 队列状态计数（peers 扩展 / `/fleet` 一屏用）。

    对应设计稿 §4.5：`outbox_summary` 给对端一个"这台机器队列健不健康"的快照。
    返回六个状态计数 + `last_done_ts`（最近一次完成的时间戳，没有就是 None）。
    读取前先回收过期租约（与 list_outbox 同口径；回收写盘失败只是晚一轮回收，
    不打断统计 —— 计数器只如实反映此刻盘上看到的，不补数）。
    """
    items = _outbox_all()
    if _reclaim_items(items):
        _outbox_write(items)
    out = {"pending": 0, "delivered": 0, "done": 0, "error": 0,
           "failed": 0, "cancelled": 0, "last_done_ts": None}
    for it in items:
        st = str(it.get("status") or "")
        if st in ("pending", "delivered", "done", "error", "failed", "cancelled"):
            out[st] += 1
        if st == "done":
            ts = str(it.get("done_ts") or "")
            if ts and (out["last_done_ts"] is None or ts > out["last_done_ts"]):
                out["last_done_ts"] = ts
    return out


# ── [v2 M1] 幂等存档（done）：跑过的 task 结果留一份，重复投递回缓存 ──
# 口径（设计稿 §4.2/§5.1.2）：执行完成/失败/取消都写；写盘**先于**回信发货
# （掉电不丢，宁可重发也不谎报）；task 文本应可安全重放。
def done_path() -> str:
    return store_path().replace("agents_lang.json", "agents_lang_done.json")


def done_get(task_id: str) -> dict:
    """查一条执行存档（没有返回空 dict）。"""
    d = _io.load_json(done_path(), {}) or {}
    t = (d.get("tasks") or {}).get(str(task_id or ""))
    return dict(t) if isinstance(t, dict) else {}


def done_put(task_id: str, rec: dict, keep: int = None) -> bool:
    """写一条执行存档（LRU 保留最近 keep 条）。返回是否真落了盘。"""
    tid = str(task_id or "")
    if not tid:
        return False
    if keep is None:
        try:
            keep = int(_cfg("AGENTS_LANG_DONE_KEEP", 200) or 200)
        except (TypeError, ValueError):
            keep = 200
    keep = max(1, int(keep))
    d = _io.load_json(done_path(), {}) or {}
    if not isinstance(d, dict):
        d = {}
    tasks = d.get("tasks")
    if not isinstance(tasks, dict):
        tasks = {}
    r = dict(rec or {})
    r.setdefault("ts", _now_str())
    tasks[tid] = r
    while len(tasks) > keep:              # dict 保序：最早的先出（LRU 淘汰）
        tasks.pop(next(iter(tasks)), None)
    d["tasks"] = tasks
    d["updated"] = _now_str()
    try:
        ok, why = _io.save_json(done_path(), d)
        if not ok:
            from ..quiet import note as _qnote
            _qnote(RuntimeError("幂等存档写入失败：%s（结果不会走缓存路径）" % why),
                   "agents_lang/registry:done_put")
        return bool(ok)
    except Exception:                                            # noqa: BLE001
        return False


# ── 每台设备一条独立会话（云上的跨设备历史）────────────────────
# 口径（主人 2026-10-11）：「云 agent 永久运行，只不过所有 cli 独立运行」——
# 每台设备在云上各有一条**自己的**上下文，互不串味；云本机 CLI 的会话也不受影响。
SESSION_MAX = 24          # 每条会话最多留多少条消息（12 轮），防无限膨胀


def sessions_path() -> str:
    return store_path().replace("agents_lang.json", "agents_lang_sessions.json")


def load_session(peer: str) -> list:
    """取某台设备在云上的历史（[{role, content}]）。取不到就返回空。"""
    n = clean_name(peer)
    d = _io.load_json(sessions_path(), {}) or {}
    msgs = (d.get(n) or {}).get("messages") if isinstance(d.get(n), dict) else None
    return list(msgs) if isinstance(msgs, list) else []


def save_session(peer: str, messages: list) -> bool:
    """写回某台设备的历史（只留最后 SESSION_MAX 条）。"""
    n = clean_name(peer)
    if not n:
        return False
    d = _io.load_json(sessions_path(), {}) or {}
    if not isinstance(d, dict):
        d = {}
    d[n] = {"updated": _now_str(), "messages": list(messages)[-SESSION_MAX:]}
    try:
        # [2026-10-13 修·审计发现] 同 save_raw：原来丢掉返回值、恒回 True
        ok, why = _io.save_json(sessions_path(), d)
        if not ok:
            from ..quiet import note as _qnote
            _qnote(RuntimeError("会话存档写入失败：%s" % why),
                   "agents_lang/registry:save_sessions")
        return bool(ok)
    except Exception:                                            # noqa: BLE001
        return False


def list_sessions() -> list:
    """看云上有哪些设备的会话、各多少条。"""
    d = _io.load_json(sessions_path(), {}) or {}
    out = []
    for k, v in (d.items() if isinstance(d, dict) else []):
        if isinstance(v, dict):
            out.append({"peer": k, "messages": len(v.get("messages") or []),
                        "updated": v.get("updated", "")})
    return sorted(out, key=lambda x: x["peer"])


# ── 会话接力包（v2 M5，设计稿 §5.5.1）────────────────────────
# 口径：接力**不是覆盖** —— 收到就是一条独立分支，存在 per-peer 的 `handoffs`
# 子表里（原 messages 一动不动）；要接进当前会话必须人工确认（CLI 显式给 id）。

def save_handoff(peer: str, pkg: dict, keep: int = 5) -> int:
    """存一个接力包；每对端只留最近 `keep` 份。返回存完后的份数（失败返回 0）。"""
    n = clean_name(peer)
    if not n or not isinstance(pkg, dict):
        return 0
    try:
        keep = max(1, int(keep or 5))
    except (TypeError, ValueError):
        keep = 5
    d = _io.load_json(sessions_path(), {}) or {}
    if not isinstance(d, dict):
        d = {}
    ent = d.get(n)
    ent = dict(ent) if isinstance(ent, dict) else {}
    rows = [x for x in (ent.get("handoffs") or []) if isinstance(x, dict)]
    rec = dict(pkg)
    rec["accepted_ts"] = _now_str()
    rows.append(rec)
    ent["handoffs"] = rows[-keep:]
    ent["updated"] = _now_str()
    d[n] = ent
    try:
        # 与 save_session 同一口径：写盘失败如实留痕、不谎报成功
        ok, why = _io.save_json(sessions_path(), d)
        if not ok:
            from ..quiet import note as _qnote
            _qnote(RuntimeError("接力包写入失败：%s" % why),
                   "agents_lang/registry:save_handoff")
            return 0
        return len(ent["handoffs"])
    except Exception:                                            # noqa: BLE001
        return 0


def list_handoffs(peer: str) -> list:
    """列出某对端存过的接力包（新的在前；只给落盘元信息，正文由 get 取）。"""
    n = clean_name(peer)
    d = _io.load_json(sessions_path(), {}) or {}
    ent = d.get(n) if isinstance(d, dict) else None
    rows = (ent or {}).get("handoffs") if isinstance(ent, dict) else None
    out = []
    for x in (rows or []):
        if isinstance(x, dict):
            out.append({"id": str(x.get("id") or ""), "created": x.get("created"),
                        "accepted_ts": str(x.get("accepted_ts") or ""),
                        "origin": str(x.get("origin") or ""),
                        "note": str(x.get("note") or ""),
                        "summary": str(x.get("summary") or "")[:200],
                        "messages": len(x.get("messages") or []),
                        "open_tasks": len(x.get("open_tasks") or [])})
    return list(reversed(out))


def get_handoff(peer: str, hid: str) -> dict:
    """取一个接力包的全文（找不到返回空 dict）。"""
    n = clean_name(peer)
    hid = str(hid or "").strip()
    d = _io.load_json(sessions_path(), {}) or {}
    ent = d.get(n) if isinstance(d, dict) else None
    for x in ((ent or {}).get("handoffs") or [] if isinstance(ent, dict) else []):
        if isinstance(x, dict) and str(x.get("id") or "") == hid:
            return dict(x)
    return {}



# ── 收件箱（notify/task 的落盘记录，供 /agents 查看）──────────

def inbox_path() -> str:
    return store_path().replace("agents_lang.json", "agents_lang_inbox.jsonl")


def push_inbox(rec: dict) -> bool:
    try:
        import json
        os.makedirs(os.path.dirname(inbox_path()) or ".", exist_ok=True)
        with open(inbox_path(), "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            # [2026-10-14 修·审计发现] append 无 flush/fsync：掉电丢记录。
            f.flush()
            try:
                os.fsync(f.fileno())
            except Exception:                                # noqa: BLE001
                pass
        return True
    except Exception:                                            # noqa: BLE001
        return False


def read_inbox(limit: int = 20) -> list:
    p = inbox_path()
    if not os.path.isfile(p):
        return []
    try:
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()[-max(1, int(limit)):]
        import json
        out = []
        for ln in lines:
            ln = ln.strip()
            if ln:
                try:
                    out.append(json.loads(ln))
                except ValueError:
                    continue
        return out
    except Exception:                                            # noqa: BLE001
        return []
