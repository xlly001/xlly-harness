# -*- coding: utf-8 -*-
r"""agent's lang · F 发现与延迟（v2 M6，设计稿 `docs/agents_lang_v2_design.md` §5.6）。

UDP 广播信标（默认关，`[agents] discovery = "off"|"broadcast"`）：

    {"proto":"xlly.agents.lang/beacon/1","name":"usb","port":8765,"role":"master","v":2}

口径（钉死的）：
  · 信标是**明文、无秘密**的：它只回答"同网段有谁"，不参与任何认证；
    真正通信仍要过签名（fail-closed 不变）——伪造信标的上限只是往显示层灌噪音，
    TTL（默认 60s）自动清掉 discovered 条目。
  · 入册**绝不覆盖**已有条目（手填/config/自动登记都算已有，设计稿 §5.6.1）；
    本机自己的信标不入册（防回环把自己列进自己的名册）。
  · 局限如实写：跨网段/防火墙/云主机（公网）不可用——云放在名册手填，
    换 IP 靠 §5.6.2 的来源 IP 自动更新。
  · Windows 首次监听 UDP 会弹防火墙授权（手册已写）。

本模块零副作用导入：不起线程、不开 socket；`Listener().start()` 才开工。
"""
from __future__ import annotations

import json
import socket
import threading
import time

BEACON_PROTO = "xlly.agents.lang/beacon/1"


def _cfg(name, default=None):
    try:
        from .. import config as _c
        return getattr(_c, name, default)
    except Exception:                                            # noqa: BLE001
        return default


def mode() -> str:
    """发现模式：off | broadcast（认不出的值一律按 off，fail-safe）。"""
    v = str(_cfg("AGENTS_LANG_DISCOVERY", "off") or "off").strip().lower()
    return v if v in ("off", "broadcast") else "off"


def cfg_port() -> int:
    try:
        return int(_cfg("AGENTS_LANG_DISCOVERY_PORT", 8766) or 8766)
    except (TypeError, ValueError):
        return 8766


def cfg_interval() -> int:
    try:
        return max(1, int(_cfg("AGENTS_LANG_DISCOVERY_INTERVAL", 15) or 15))
    except (TypeError, ValueError):
        return 15


def cfg_ttl() -> float:
    try:
        return float(_cfg("AGENTS_LANG_DISCOVERY_TTL", 60) or 60)
    except (TypeError, ValueError):
        return 60.0


def beacon(name: str = None, port: int = None, role: str = None) -> dict:
    """造一个信标本体（默认用本机名字/端口/角色）。"""
    from . import registry as R
    return {"proto": BEACON_PROTO,
            "name": R.clean_name(name or R.self_name()),
            "port": int(port or _cfg("AGENTS_LANG_PORT", 8765) or 8765),
            "role": str(role or _cfg("AGENTS_LANG_ROLE", "master") or "master"),
            "v": 2}


def parse(raw, src_ip: str = "") -> dict:
    """解析一个信标（纯函数）。是信标 -> 归一化 dict；不是/坏数据 -> None（不抛）。

    严格判据（坏信标宁可拒，不当噪音入册）：必须是 JSON 对象、proto 完全一致、
    name 非空、port 必须是 1..65535 的整数。
    """
    from . import registry as R
    try:
        if isinstance(raw, (bytes, bytearray)):
            d = json.loads(bytes(raw).decode("utf-8", "replace"))
        else:
            d = json.loads(str(raw))
    except Exception:                                            # noqa: BLE001
        return None
    if not isinstance(d, dict):
        return None
    if str(d.get("proto") or "") != BEACON_PROTO:
        return None
    raw_name = str(d.get("name") or "").strip()
    if not raw_name:
        return None
    name = R.clean_name(raw_name)
    try:
        port = int(d.get("port") or 0)
    except (TypeError, ValueError):
        return None
    if not (0 < port < 65536):
        return None
    try:
        ver = int(d.get("v") or 0)
    except (TypeError, ValueError):
        ver = 0
    return {"name": name, "port": port,
            "role": str(d.get("role") or "").strip().lower(),
            "v": ver, "ip": str(src_ip or "")}


def learn_from_beacon(info: dict, ip: str = "") -> dict:
    """按入册规则收一个信标（纯逻辑，监听线程与测试共用）。返回名册条目或 {}。"""
    from . import registry as R
    if not isinstance(info, dict):
        return {}
    src = str(ip or info.get("ip") or "").strip()
    name = str(info.get("name") or "").strip()
    if not src or not name:
        return {}
    return R.learn_discovered(name, src, int(info.get("port") or 0))


def send_once(addr=None, sock: socket.socket = None, payload: dict = None) -> int:
    """发一枪信标。返回发出的份数（0=全失败；失败不抛）。

    addr 缺省 = 广播地址 + 回环各一份（同机测试/单机两实例也收得到）。
    """
    own = sock is None
    s = sock
    n = 0
    try:
        if own:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        except Exception:                                        # noqa: BLE001
            pass
        data = json.dumps(payload or beacon(), ensure_ascii=False).encode("utf-8")
        targets = [tuple(addr)] if addr else [
            ("255.255.255.255", cfg_port()), ("127.0.0.1", cfg_port())]
        for t in targets:
            try:
                s.sendto(data, t)
                n += 1
            except Exception:                                    # noqa: BLE001
                continue
    except Exception:                                            # noqa: BLE001
        return 0
    finally:
        if own and s is not None:
            try:
                s.close()
            except Exception:                                    # noqa: BLE001
                pass
    return n


class Listener:
    """一发一收的发现线程：周期发自己的信标 + 收别人的信标入册。

    `seen` 记录收到过的信标（显示/诊断用；测试也读它）。停止用 `stop()`。
    """

    def __init__(self, port: int = None, interval: int = None, ttl: float = None,
                 on_peer=None, name: str = None, bind: str = ""):
        self.port = int(port or cfg_port())
        self.interval = int(interval if interval is not None else cfg_interval())
        self.ttl = float(ttl if ttl is not None else cfg_ttl())
        self.on_peer = on_peer
        self.name = name
        self.bind = str(bind or "")
        self.seen = []
        self.learned = []
        self._stop = threading.Event()
        self._thread = None
        self._sock = None
        self._sock_error = ""
        self._last_send = 0.0
        self._last_prune = 0.0

    def start(self) -> "Listener":
        if self._thread is not None:
            return self
        self._thread = threading.Thread(target=self._run, name="agents-lang-discovery",
                                        daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        t = self._thread
        if t is not None:
            t.join(timeout=3)

    def alive(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def touch(self) -> None:
        """收一轮（发送到点就发 + 收一个包 + 到点修剪 TTL）。测试可直接循环调它。"""
        from . import registry as R
        if self._sock is None:
            return
        now = time.time()
        if self.interval > 0 and (now - self._last_send) >= self.interval:
            self._last_send = now
            send_once(sock=self._sock, payload=beacon(self.name))
        try:
            raw, addr = self._sock.recvfrom(4096)
        except socket.timeout:
            raw = None
        except OSError:
            raw = None
        if raw:
            info = parse(raw, addr[0] if addr else "")
            # 自己的信标不入册（防回环）；别人的按入册规则收（绝不覆盖已有条目）
            if info and info.get("name") != R.self_name():
                self.seen.append(dict(info, ts=time.time()))
                got = learn_from_beacon(info, info.get("ip"))
                if got:
                    self.learned.append(got)
                    if callable(self.on_peer):
                        try:
                            self.on_peer(got)
                        except Exception:                        # noqa: BLE001
                            pass
        if self.ttl > 0 and (now - self._last_prune) >= min(self.interval, 5):
            self._last_prune = now
            try:
                R.prune_discovered(self.ttl)
            except Exception:                                    # noqa: BLE001
                pass

    def _run(self) -> None:
        from . import registry as R
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            except Exception:                                    # noqa: BLE001
                pass
            if self.bind:
                s.bind((self.bind, self.port))
            else:
                s.bind(("", self.port))
            s.settimeout(0.5)
        except Exception as e:                                   # noqa: BLE001
            from ..quiet import note as _qnote
            _qnote(RuntimeError("发现监听绑定失败（%s:%s）：%s" % (self.bind or "*",
                                                                  self.port, e)),
                   "agents_lang/discovery:bind")
            try:
                s.close()
            except Exception:                                    # noqa: BLE001
                pass
            self._sock_error = "%s: %s" % (type(e).__name__, e)
            return
        self._sock = s
        try:
            while not self._stop.is_set():
                self.touch()
        finally:
            try:
                s.close()
            except Exception:                                    # noqa: BLE001
                pass
