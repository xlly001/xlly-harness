"""唯一派发接口：LocalWorker / PeerWorker，P=1 与 P=N 走同一条路。

对应 `docs/handoff/next_arch_handoff.md` T3：

  · `dispatch(step, workers, ctx)` 只认一个签名；本地和跨设备实现同一个 `Worker` 形状；
  · `LocalWorker` 把 `ctx` 里的 loop_runner 原样传给 `call_loop`，保持 P=1 的工具序列；
  · `PeerWorker` 包 `agents_lang.transport.delegate`；结果优先按 `protocol.contract`
    验签解析，解析不到才退回纯文本（旧端兼容，但 evidence 为空）；
  · 远端不可用/失败/排队 -> 不重复执行：排队直接如实返回 `queued=True`，
    真正掉线才走 LocalWorker 兜底。

T3d（2026-10-24）：补并行派发。

  · `parallelism(workers)` 给出这一批的上限 P = 可用对端数 + 1（本地）；
  · `dispatch_many(steps, ...)` 把前 P 个独立步骤同时派出去，其余按顺序补跑；
    本地永远在主线程执行（`run_agent` 的 STATE 是进程级，不能多线程并发）；
  · 租约（lease）+ 幂等键（idem_key）保证同一子任务只被认领一次；
    排队活保留租约到 TTL 过期，避免重复投递；
  · 对端失败一律按顺序本地兜底（P 可降级，不丢活）；排队活绝不兜底（会重复）。
"""
from __future__ import annotations

import inspect
import json
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed

from ..quiet import note as _qnote

#: 租约默认存活时间：对端排队/执行超过这个时间没回音，才允许重新认领。
LEASE_TTL = 900.0

_LOCK = threading.RLock()
_LEASES = {}


def _supports(fn, name: str) -> bool:
    try:
        sig = inspect.signature(fn)
        if name in sig.parameters:
            return True
        return any(p.kind == p.VAR_KEYWORD for p in sig.parameters.values())
    except Exception:                                            # noqa: BLE001
        return False


def call_loop(fn, prompt: str, ctx: dict) -> str:
    """执行器的统一 kwargs 注入：`LocalWorker` 与自编排的 off 分支共用。"""
    kw = {}
    if _supports(fn, "hook"):
        kw["hook"] = ctx.get("hook")
    if _supports(fn, "interactive"):
        kw["interactive"] = bool(ctx.get("interactive"))
    if ctx.get("model") and _supports(fn, "model"):
        kw["model"] = ctx.get("model")
    if ctx.get("max_steps") and _supports(fn, "max_steps"):
        kw["max_steps"] = int(ctx.get("max_steps"))
    if ctx.get("check_inbox") and _supports(fn, "check_inbox"):
        kw["check_inbox"] = ctx.get("check_inbox")
    return str(fn(prompt, list(ctx.get("history") or []), **kw) or "")


def _failed(text: str) -> bool:
    return str(text or "").lstrip().startswith((
        "[失败]", "[工具异常]", "[API 错误]", "[达到最大步数]",
        "[等待重连超时]"))


# ── 租约 + 幂等键 ──────────────────────────────────────────

def idem_key(step, ctx=None) -> str:
    """同一子任务的幂等键：优先显式 task_id，其次 trace+idx。"""
    c = ctx if isinstance(ctx, dict) else {}
    s = step if isinstance(step, dict) else {}
    key = str(c.get("task_id") or s.get("task_id") or "").strip()
    if key:
        return key[:160]
    tid = str(c.get("trace_id") or "").strip()
    idx = s.get("idx")
    if tid or idx is not None:
        return ("%s:%s" % (tid, idx if idx is not None else "x"))[:160]
    return "step-" + uuid.uuid4().hex[:12]


def _purge(now: float) -> None:
    for k, v in list(_LEASES.items()):
        if float(v.get("expires") or 0) <= now:
            _LEASES.pop(k, None)


def claim(key: str, worker: str = "", ttl=None) -> dict:
    """认领一个子任务；已被认领返回 `{}`（绝不覆盖别人）。"""
    k = str(key or "").strip()
    if not k:
        return {}
    now = time.time()
    with _LOCK:
        _purge(now)
        if k in _LEASES:
            return {}
        lease = {
            "lease_id": "ls-" + uuid.uuid4().hex[:12],
            "key": k,
            "worker": str(worker or ""),
            "ts": round(now, 3),
            "expires": round(now + float(ttl or LEASE_TTL), 3),
        }
        _LEASES[k] = lease
        return dict(lease)


def release(key: str, lease_id: str = "") -> bool:
    """释放租约；带 lease_id 时只有持有者能释放。"""
    k = str(key or "").strip()
    with _LOCK:
        cur = _LEASES.get(k)
        if not cur:
            return False
        if lease_id and str(cur.get("lease_id")) != str(lease_id):
            return False
        _LEASES.pop(k, None)
        return True


def lease_of(key: str) -> dict:
    with _LOCK:
        _purge(time.time())
        return dict(_LEASES.get(str(key or "").strip()) or {})


class LocalWorker:
    """本机执行者；默认就是把 prompt 交给 ctx["loop_runner"]。"""

    is_local = True

    def __init__(self, run_fn=None, name: str = "local"):
        self.name = str(name or "local")
        self._run = run_fn

    def available(self) -> bool:
        return True

    def run(self, step: dict, ctx: dict) -> dict:
        prompt = str(step.get("prompt") or step.get("task") or "")
        try:
            if self._run:
                out = str(self._run(prompt, ctx) or "")
            else:
                out = call_loop(ctx.get("loop_runner"), prompt, ctx)
        except KeyboardInterrupt:
            raise
        except Exception as e:                                   # noqa: BLE001
            return {"ok": False, "result": "", "worker": self.name,
                    "error": "%s: %s" % (type(e).__name__, e),
                    "trace_id": str(ctx.get("trace_id") or ""),
                    "evidence": []}
        ok = not _failed(out)
        return {"ok": ok, "result": out, "worker": self.name,
                "error": "" if ok else out[:200],
                "trace_id": str(ctx.get("trace_id") or ""),
                "evidence": []}


class PeerWorker:
    """对端执行者；必须经过 agents_lang.transport.delegate。"""

    is_local = False

    def __init__(self, peer: dict, delegate=None, fetch=None, timeout=None,
                 name: str = ""):
        self.peer = peer if isinstance(peer, dict) else {}
        self.name = str(name or self.peer.get("name") or "peer")
        self._delegate = delegate
        self._fetch = fetch
        self.timeout = timeout

    def available(self) -> bool:
        if not self.peer:
            return False
        if "available" in self.peer:
            return bool(self.peer.get("available"))
        # name-only 条目只能等它来取，不能当 dispatch 的可用 worker。
        return bool(self.peer.get("host") or self.peer.get("hosts"))

    def run(self, step: dict, ctx: dict) -> dict:
        prompt = str(step.get("prompt") or step.get("task") or "")
        try:
            if self._delegate:
                fn = self._delegate
            else:
                from ..agents_lang import transport as _T
                fn = _T.delegate
            kw = {"timeout": self.timeout,
                  "task_id": str(ctx.get("task_id") or "")}
            if _supports(fn, "want_task_result"):
                kw["want_task_result"] = True
            if _supports(fn, "trace_id"):
                kw["trace_id"] = str(ctx.get("trace_id") or "")
            rep = fn(self.peer, prompt, **kw)
        except KeyboardInterrupt:
            raise
        except Exception as e:                                   # noqa: BLE001
            return {"ok": False, "result": "", "worker": self.name,
                    "error": "%s: %s" % (type(e).__name__, e),
                    "trace_id": str(ctx.get("trace_id") or ""),
                    "evidence": []}
        if not isinstance(rep, dict):
            return {"ok": False, "result": "", "worker": self.name,
                    "error": "对端返回不是对象",
                    "trace_id": str(ctx.get("trace_id") or ""),
                    "evidence": []}
        if rep.get("queued"):
            return {"ok": False, "result": "", "worker": self.name,
                    "error": str(rep.get("note") or "已排队，等对端来取"),
                    "queued": True,
                    "trace_id": str(ctx.get("trace_id") or ""),
                    "evidence": []}
        if not rep.get("ok"):
            return {"ok": False, "result": "", "worker": self.name,
                    "error": str(rep.get("error") or "对端失败"),
                    "trace_id": str(ctx.get("trace_id") or ""),
                    "evidence": []}
        reply = rep.get("reply") if isinstance(rep.get("reply"), dict) else {}
        text = str(reply.get("text") or "")
        rex = reply.get("extra") if isinstance(reply.get("extra"), dict) else {}
        _st = str(rex.get("task_status") or "")
        if _st in ("accepted", "running", "queued", "pending"):
            return {"ok": False, "result": "", "worker": self.name,
                    "error": "对端已接受，结果稍后回传（%s）" % _st,
                    "queued": True,
                    "trace_id": str(ctx.get("trace_id") or ""),
                    "evidence": []}
        if _st in ("error", "cancelled", "refused"):
            return {"ok": False, "result": text, "worker": self.name,
                    "error": text[:200] or _st,
                    "trace_id": str(ctx.get("trace_id") or ""),
                    "evidence": []}
        # 优先按 TaskResult 契约解析；旧端纯文本仍兼容，但 evidence 为空。
        parsed = _parse_task_result(
            text, self.name, str(ctx.get("trace_id") or ""),
            str(ctx.get("task_id") or ""))
        if parsed is not None:
            return parsed
        ok = not _failed(text)
        return {"ok": ok, "result": text, "worker": self.name,
                "error": "" if ok else text[:200],
                "trace_id": str(ctx.get("trace_id") or ""),
                "evidence": []}

    def poll(self, step: dict, ctx: dict = None) -> dict:
        """回捞一个排队项：查对端 done 存档，完成就返回 TaskResult。

        查不到/对端仍在跑 -> `queued=True`；拿到完成记录 -> `queued=False`。
        网络错误也按“还在排队”处理，绝不把查不到当成失败。
        """
        s = step if isinstance(step, dict) else {}
        task_id = str(s.get("task_id") or s.get("idem_key") or "")
        trace_id = str((ctx or {}).get("trace_id") or s.get("trace_id") or "")
        base = {"worker": self.name, "trace_id": trace_id, "evidence": [],
                "task_id": task_id}
        if not task_id:
            return dict(base, ok=False, queued=True, result="",
                        error="排队项缺少 task_id，无法回捞")
        try:
            if self._fetch:
                rep = self._fetch(self.peer, task_id, timeout=self.timeout)
            else:
                from ..agents_lang import transport as _T
                rep = _T.fetch_status(self.peer, task_id, timeout=self.timeout)
        except KeyboardInterrupt:
            raise
        except Exception as e:                                   # noqa: BLE001
            return dict(base, ok=False, queued=True, result="",
                        error="%s: %s" % (type(e).__name__, e))
        if not isinstance(rep, dict) or not rep.get("ok"):
            err = rep.get("error") if isinstance(rep, dict) else ""
            return dict(base, ok=False, queued=True, result="",
                        error=str(err or "对端暂时查不到结果"))
        st = str(rep.get("status") or "")
        text = str(rep.get("text") or "")
        if st in ("accepted", "running", "queued", "pending"):
            return dict(base, ok=False, queued=True, result="",
                        error="对端仍在执行（%s）" % st)
        if st in ("error", "cancelled", "refused"):
            return dict(base, ok=False, queued=False, result=text,
                        error=text[:200] or st)
        if not text.strip():
            return dict(base, ok=False, queued=False, result="",
                        error="对端已完成但结果为空")
        parsed = _parse_task_result(text, self.name, trace_id, task_id)
        if parsed is not None:
            parsed["queued"] = False
            return parsed
        ok = not _failed(text)
        return dict(base, ok=ok, queued=False, result=text,
                    error="" if ok else text[:200])


def _parse_task_result(text: str, worker: str, trace_id: str,
                       task_id: str = ""):
    """按 TaskResult 契约解析；不是契约返回 None，契约不合法返回错误 dict。"""
    try:
        from ..protocol import contract as _C
        r = json.loads(str(text or ""))
    except Exception:                                            # noqa: BLE001
        return None
    if not isinstance(r, dict) or str(r.get("schema") or "") != _C.SCHEMA:
        return None
    probs = _C.validate_result(r)
    if probs:
        return {"ok": False, "result": "", "worker": worker,
                "error": "契约不合法：%s" % "；".join(probs),
                "trace_id": trace_id, "evidence": [], "task_id": task_id}
    return {"ok": bool(r.get("ok")),
            "result": str(r.get("result") or ""),
            "worker": worker,
            "error": str(r.get("error") or ""),
            "trace_id": str(r.get("trace_id") or trace_id),
            "evidence": list(r.get("evidence") or []),
            "caveats": list(r.get("caveats") or []),
            "task_id": task_id}


def _available(worker) -> bool:
    try:
        return bool(worker is not None and worker.available())
    except Exception as e:                                       # noqa: BLE001
        _qnote(e, "core/dispatch:available")
        return False


def _execute_on(worker, step: dict, ctx: dict):
    """在一个 worker 上执行；异常/不可用一律返回 None，由调用方决定下一步。"""
    if not _available(worker):
        return None
    try:
        res = worker.run(step, ctx)
    except KeyboardInterrupt:
        raise
    except Exception as e:                                       # noqa: BLE001
        _qnote(e, "core/dispatch:%s" % getattr(worker, "name", "worker"))
        return None
    if not isinstance(res, dict):
        return None
    res.setdefault("worker", str(getattr(worker, "name", "") or ""))
    res.setdefault("trace_id", str((ctx or {}).get("trace_id") or ""))
    res.setdefault("evidence", [])
    return res


def _run_with_lease(worker, step: dict, ctx: dict):
    """带租约执行一次。排队活保留租约到 TTL，防止同一子任务被重复投递。"""
    key = idem_key(step, ctx)
    lease = claim(key, str(getattr(worker, "name", "") or ""))
    if not lease:
        holder = str((lease_of(key) or {}).get("worker") or "")
        return {
            "ok": False, "queued": True, "result": "",
            "worker": holder or str(getattr(worker, "name", "") or ""),
            "error": "同一子任务已被认领（%s 持有，租约未释放）"
                     % (holder or "其他执行者"),
            "idem_key": key,
            "trace_id": str((ctx or {}).get("trace_id") or ""),
            "evidence": [],
        }
    # 每个 step 的 task_id 必须传给执行者：对端 done 存档按它落盘，
    # 否则排队项回捞会拿主端的幂等键去查一个对端不认识的 id。
    c2 = dict(ctx or {})
    tid = str((step or {}).get("task_id") or "")
    if tid:
        c2["task_id"] = tid
    res = _execute_on(worker, step, c2)
    if res is None:
        release(key, str(lease.get("lease_id") or ""))
        return None
    res["idem_key"] = key
    res["lease_id"] = str(lease.get("lease_id") or "")
    if not res.get("queued"):
        release(key, str(lease.get("lease_id") or ""))
    return res


def _step_ctx(base: dict, step: dict) -> dict:
    c = dict(base or {})
    tid = str((step or {}).get("task_id") or "").strip()
    if tid:
        c["task_id"] = tid
    elif (step or {}).get("idx") is not None:
        c["task_id"] = "%s:%s" % (c.get("trace_id") or "",
                                  (step or {}).get("idx"))
    return c


def available_workers(workers) -> list:
    out = []
    for w in workers or []:
        if w is not None and not getattr(w, "is_local", False) and _available(w):
            out.append(w)
    return out


def parallelism(workers) -> int:
    """这一批的并行度上限：可用对端数 + 本地 1 个。"""
    return max(1, len(available_workers(workers)) + 1)


def select_workers(workers, required_caps=None) -> list:
    """[R3.1] 按步骤的 required_caps 筛选对端。

    规则（内核不变量，与 agents_lang/caps 口径一致）：
      · `required_caps` 为空/None -> 原样返回（不做任何筛选）；
      · 否则按**缓存** caps（`agents_lang.caps.cached`）比对标签：
          - 对端缓存标签覆盖所有 required_caps -> 选中；
          - 缓存缺失（cached 回 {}）-> 降级为"可用"，纳入而不阻塞
            （宁可多派，不可误杀一个没探活过的对端）；
          - 缓存命中但标签不足 -> 排除；
      · 不触发 `tools.ensure_loaded()`，也不发网络探活（probe）——这是性能红线；
      · 返回的是 `workers` 里对象的子集（仍是同一组 Worker 形状），
        没有匹配时返回 `[]`，由调用方自动本地兜底。
    """
    ws = [w for w in (workers or []) if w is not None]
    need = [str(t).strip() for t in (required_caps or []) if str(t).strip()]
    if not need:
        return ws
    try:
        from ..agents_lang import caps as _CAPS
    except Exception:                                            # noqa: BLE001
        # caps 不可用时宁可全部纳入（降级可用），不阻塞派发。
        return ws
    out = []
    for w in ws:
        name = str(getattr(w, "name", "") or "")
        try:
            c = _CAPS.cached(name)
        except Exception:                                        # noqa: BLE001
            c = {}
        if not c:
            # 缓存缺失 -> 降级为可用，纳入。
            out.append(w)
            continue
        tags = (c.get("tools") or {}).get("tags") or []
        tags = [str(t).strip() for t in tags if str(t).strip()]
        if all(n in tags for n in need):
            out.append(w)
    return out


def _mark_degraded(res: dict, peers) -> dict:
    """给「远端失联 -> 本地兜底」的结果打上显式降级标记。

    为什么要标：本地兜底本身是正确行为，但如果结果里看不出「这次没协同
    成功」，上层就会把本机单跑当成分布式成功汇报给用户——这正是要禁止的
    「假装分布式」。``notice`` 是可直接展示给用户的 i18n 文案。
    """
    if not isinstance(res, dict):
        return res
    names = [str(p) for p in (peers or []) if str(p)]
    if not names:
        return res
    res["degraded"] = True
    res["degraded_from"] = names
    try:
        from ..i18n import t as _t
        res["notice"] = _t("dispatch.degraded_local", peers=", ".join(names))
    except Exception:                                        # noqa: BLE001
        res["notice"] = ("协同对端不可用（%s），本次已降级为本机单跑"
                         % ", ".join(names))
    return res


def dispatch(step: dict, workers: list = None, ctx: dict = None,
             local: "LocalWorker" = None, prefer_remote: bool = True) -> dict:
    """按顺序尝试 worker；远端排队不兜底（避免重复），掉线才本地兜底。

    若曾尝试远端但全部失败、最终由本地完成，结果会带 ``degraded=True``
    / ``degraded_from`` / ``notice``，明确表示「本次没协同成功」。
    """
    ctx = ctx if isinstance(ctx, dict) else {}
    ws = [w for w in (workers or []) if w is not None]
    if local is None:
        local = LocalWorker()
    if prefer_remote:
        order = [w for w in ws if w is not local] + [local]
    else:
        order = [local] + [w for w in ws if w is not local]
    last = None
    remote_failed = []
    for w in order:
        res = _run_with_lease(w, step, ctx)
        if res is None:
            if w is not local:
                remote_failed.append(str(getattr(w, "name", "") or "peer"))
            continue
        if res.get("ok") or res.get("queued"):
            res.setdefault("trace_id", str(ctx.get("trace_id") or ""))
            if w is local and remote_failed:
                _mark_degraded(res, remote_failed)
            return res
        if w is not local:
            remote_failed.append(str(getattr(w, "name", "") or "peer"))
        last = res
    if isinstance(last, dict):
        # 所有执行者都失败时返回最后一次的真实错误，不吞成“没有可用 worker”。
        last.setdefault("trace_id", str(ctx.get("trace_id") or ""))
        if remote_failed:
            last.setdefault("degraded_from", list(remote_failed))
        return last
    return {"ok": False, "result": "", "worker": "",
            "error": "没有可用 worker", "trace_id": str(ctx.get("trace_id") or ""),
            "evidence": []}


def dispatch_many(steps: list, workers: list = None, ctx: dict = None,
                  local: "LocalWorker" = None, prefer_remote: bool = True,
                  max_parallel=None) -> list:
    """一批独立步骤的派发：前 P 个并行，其余顺序补齐。

    约束（内核不变量）：
      · P = min(本批步骤数, 可用对端数 + 1)；
      · 本地执行永远在主线程（run_agent 的 STATE 是进程级），对端才进线程；
      · 对端失败 -> 只对远端槽位按顺序本地兜底（本地槽位不重复跑）；
      · 排队活保留租约，绝不本地兜底；
      · 返回列表与输入顺序一一对应，绝不返回半截结果。
    """
    items = [s for s in (steps or []) if isinstance(s, dict)]
    if not items:
        return []
    ctx = ctx if isinstance(ctx, dict) else {}
    ws = [w for w in (workers or []) if w is not None]
    if local is None:
        local = LocalWorker()

    remote = available_workers(ws) if prefer_remote else []
    cap = len(remote)
    if max_parallel:
        try:
            cap = min(cap, max(0, int(max_parallel) - 1))
        except Exception:                                        # noqa: BLE001
            cap = len(remote)
    slots = remote[:cap] if cap > 0 else []

    results = [None] * len(items)
    remote_n = 0
    first = 0
    if slots:
        n = min(len(items), len(slots))
        remote_n = n

        def _one(i, w):
            return _run_with_lease(w, items[i], _step_ctx(ctx, items[i]))

        pool = ThreadPoolExecutor(max_workers=n)
        futs = {pool.submit(_one, i, slots[i]): i for i in range(n)}
        try:
            for fut in as_completed(futs):
                i = futs[fut]
                try:
                    results[i] = fut.result()
                except KeyboardInterrupt:
                    raise
                except Exception as e:                           # noqa: BLE001
                    _qnote(e, "core/dispatch_many:future")
                    results[i] = None
        except KeyboardInterrupt:
            # 取消不是硬约束：至少别让 Ctrl+C 卡在等待所有对端超时上。
            for fut in futs:
                fut.cancel()
            pool.shutdown(wait=False, cancel_futures=True)
            raise
        else:
            pool.shutdown(wait=True)
        first = n

    # 本批还剩一个名额 -> 本地在主线程跑；不会再开第二个本地线程。
    if first < len(items) and slots and first == len(slots):
        results[first] = _run_with_lease(
            local, items[first], _step_ctx(ctx, items[first]))
        first += 1

    # 对端失败 -> 本地顺序兜底（P 可降级，但不丢活）；排队活绝不兜底（会重复）。
    # 只兜底远端槽位，本地槽位已经在主线程执行过，不能重复跑。
    for i in range(remote_n):
        r = results[i]
        if r is None or (isinstance(r, dict)
                         and not r.get("ok") and not r.get("queued")):
            fallback = _run_with_lease(
                local, items[i], _step_ctx(ctx, items[i]))
            if isinstance(fallback, dict) and (fallback.get("ok")
                                               or fallback.get("queued")):
                _mark_degraded(
                    fallback, [str(getattr(slots[i], "name", "") or "peer")])
            results[i] = fallback

    # 超出一轮的步骤（调用方给多了）逐条按旧路径补齐，保证不丢活。
    for i in range(first, len(items)):
        results[i] = dispatch(items[i], workers=ws, ctx=_step_ctx(ctx, items[i]),
                              local=local, prefer_remote=prefer_remote)

    for i, r in enumerate(results):
        if r is None:
            results[i] = {
                "ok": False, "result": "", "worker": "",
                "error": "没有可用 worker",
                "idem_key": idem_key(items[i], _step_ctx(ctx, items[i])),
                "trace_id": str(ctx.get("trace_id") or ""),
                "evidence": [],
            }
    return results


def default_workers() -> list:
    """从 agents_lang 名册生成本机可用的 PeerWorker；失败返回 []。"""
    try:
        from ..agents_lang import registry as _R
        out = []
        for p in _R.list_peers(include_disabled=False):
            if not isinstance(p, dict) or _R.is_self(p):
                continue
            w = PeerWorker(p)
            if w.available():
                out.append(w)
        return out
    except Exception as e:                                       # noqa: BLE001
        _qnote(e, "core/dispatch:default-workers")
        return []
