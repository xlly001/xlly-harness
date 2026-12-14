import json
import errno as _errno
import re
import socket
import urllib.request
import ssl
import http.client
import urllib.error
import time
import threading
from collections import deque
from .. import config
from ..state import current_model, current_vision_model, track_usage
from ..ui import C
import sys
from ..quiet import note as _qnote

# [2026-09-28 fix] 删除 smart_effort：4 处逐字重复且全项目零调用的死代码。


# ── [2026-11-03 可靠性可观测] 调用/重试/故障转移统计（进程级）──────────
# 三处重试路径（_post_json / _post_once / stream_completion）共用一份计数；
# 状态路由/TUI/WebUI 读它，卡住时能看出「是在退避重试」还是「真挂了」。
_LLM_STATS = {"calls": 0, "retries": 0, "failovers": 0, "errors": 0,
              "last_error": "", "last_error_ts": 0.0, "last_ok_ts": 0.0}

#: 最近事件环形缓冲（ok / retry / failover / error），给「刚才发生了什么」用。
#: 上限固定，锁保护（回合跑在后台线程，状态路由在请求线程读）。
_LLM_EVENT_MAX = 20
_LLM_EVENTS = deque(maxlen=_LLM_EVENT_MAX)
_LLM_LOCK = threading.Lock()
_EVENT_LABEL = {"ok": "成功", "retry": "重试",
                "failover": "切换", "error": "失败"}


def _llm_event(kind, detail=""):
    """记一条可靠性事件（时间 + 类型 + 摘要），供状态页显示时间线。"""
    try:
        with _LLM_LOCK:
            _LLM_EVENTS.append({
                "ts": time.strftime("%H:%M:%S"),
                "kind": str(kind),
                "label": _EVENT_LABEL.get(str(kind), str(kind)),
                "detail": str(detail or "")[:120],
            })
    except Exception:                                        # noqa: BLE001
        pass


def llm_events(limit=None):
    """最近可靠性事件（按时间正序；limit=None 返回全部，最多 20 条）。"""
    with _LLM_LOCK:
        ev = list(_LLM_EVENTS)
    if limit is None:
        return ev
    try:
        n = max(0, int(limit))
    except (TypeError, ValueError):
        n = 0
    return ev[-n:] if n else []


def cache_tokens(usage):
    """从 provider usage 提取缓存命中/未命中 tokens（多口径兼容，坏值当 0）。

    支持：
      · DeepSeek：prompt_cache_hit_tokens / prompt_cache_miss_tokens
      · OpenAI：prompt_tokens_details.cached_tokens（命中；未命中 = prompt - hit）
      · Anthropic 风格：cache_read_input_tokens
    两个都缺时，全部 prompt_tokens 记为 miss（按全价算，不虚构命中）。
    """
    if not isinstance(usage, dict):
        return 0, 0

    def _i(v):
        try:
            return max(0, int(v))
        except (TypeError, ValueError):
            return 0

    hit = _i(usage.get("prompt_cache_hit_tokens"))
    miss = _i(usage.get("prompt_cache_miss_tokens"))
    det = usage.get("prompt_tokens_details")
    if not hit and isinstance(det, dict):
        hit = _i(det.get("cached_tokens"))
    if not hit:
        hit = _i(usage.get("cache_read_input_tokens"))
    prompt = _i(usage.get("prompt_tokens")) or _i(usage.get("input_tokens"))
    if not miss and prompt:
        miss = max(0, prompt - hit)
    return hit, miss


def llm_stats():
    """调用成功数 / 重试数 / 故障转移数 / 最终失败数 / 最近错误 + 缓存命中。"""
    out = dict(_LLM_STATS)
    out["degraded"] = bool(out["last_error"]
                           and float(out["last_error_ts"] or 0)
                           > float(out["last_ok_ts"] or 0))
    # [2026-11-03 成本可观测] 缓存命中/未命中 tokens 与命中率（来自 token_stats）
    try:
        from ..storage import token_stats as _ts
        tot = (_ts.get() or {}).get("total") or {}
        hit = int(tot.get("cache_hit") or 0)
        miss = int(tot.get("cache_miss") or 0)
        out["cache_hit"] = hit
        out["cache_miss"] = miss
        out["cache_rate_pct"] = (round(hit / (hit + miss) * 100.0, 1)
                                 if (hit + miss) else 0.0)
        rate, _reread, _n = _ts.recent_cache_rate(20)
        out["cache_recent_pct"] = (round(rate, 1)
                                   if rate is not None else None)
    except Exception:                                        # noqa: BLE001
        out.setdefault("cache_hit", 0)
        out.setdefault("cache_miss", 0)
        out.setdefault("cache_rate_pct", 0.0)
        out.setdefault("cache_recent_pct", None)
    # 时间线：最近 5 条（正序），状态页/健康卡直接展示
    out["recent"] = llm_events(limit=5)
    out["events_total"] = len(llm_events())
    return out


def reset_llm_stats():
    """测试/换会话用：清空统计与事件（不影响配置与链缓存）。"""
    for k in ("calls", "retries", "failovers", "errors"):
        _LLM_STATS[k] = 0
    _LLM_STATS["last_error"] = ""
    _LLM_STATS["last_error_ts"] = 0.0
    _LLM_STATS["last_ok_ts"] = 0.0
    with _LLM_LOCK:
        _LLM_EVENTS.clear()


def _llm_ok():
    _LLM_STATS["calls"] = int(_LLM_STATS["calls"]) + 1
    _LLM_STATS["last_ok_ts"] = time.time()
    _llm_event("ok", "调用成功")


def _llm_retry():
    _LLM_STATS["retries"] = int(_LLM_STATS["retries"]) + 1
    _llm_event("retry", "将退避后重试")


def _llm_failover(provider=""):
    _LLM_STATS["failovers"] = int(_LLM_STATS["failovers"]) + 1
    _llm_event("failover", "切到 %s" % provider if provider else "切换 provider")


def _llm_error(exc):
    _LLM_STATS["errors"] = int(_LLM_STATS["errors"]) + 1
    _LLM_STATS["last_error"] = ("%s: %s" % (type(exc).__name__, exc))[:240]
    _LLM_STATS["last_error_ts"] = time.time()
    _llm_event("error", _LLM_STATS["last_error"])


# ── 瞬态错误判定（重试与故障转移共用的唯一事实源）──────────────────────
#
# 值得重试/换 provider 的 errno（POSIX 值）
_TRANSIENT_ERRNOS = {
    _errno.ECONNREFUSED, _errno.ECONNRESET, _errno.ETIMEDOUT,
    _errno.EHOSTUNREACH, _errno.ENETUNREACH, _errno.EPIPE,
    _errno.ECONNABORTED,
    getattr(_errno, "EHOSTDOWN", -1), getattr(_errno, "ENETDOWN", -1),
}
# Windows 上 socket 错误用的是 WSA* 码，与 POSIX 值不同（例如连接被拒是
# 10061 而不是 61），所以必须单独列一份，否则在 Windows 上永远匹配不上。
_WSA_TRANSIENT = {10050, 10051, 10053, 10054, 10060, 10061, 10064, 10065}
_TRANSIENT_TYPES = (ssl.SSLError, TimeoutError, ConnectionError,
                    http.client.RemoteDisconnected)
_TRANSIENT_HTTP = ("408", "425", "429", "500", "502", "503", "504")
# 与系统语言相关的兜底关键字（英文），只在类型/errno 都判不出来时用
_TRANSIENT_KEYWORDS = ("timeout", "timed out", "connection", "network",
                       "unreachable", "refused", "reset", "remote", "eof",
                       "ssl", "abort", "temporary failure")


def _exc_chain(exc, limit=4):
    """展开异常链：自身 -> .reason -> __cause__（urllib 会把 socket 错误包在 reason 里）。"""
    out, cur, n = [], exc, 0
    while cur is not None and n < limit:
        out.append(cur)
        cur = getattr(cur, "reason", None) or getattr(cur, "__cause__", None)
        n += 1
    return out


def is_transient_error(exc) -> bool:
    """是否属于「值得重试 / 该换 provider」的瞬态错误。

    [2026-10-04 修] 原实现（本文件 _post_json 与 stream_completion 各写了一份）
    按**英文关键字**匹配异常文本。而中文 Windows 的 socket 错误是中文：

        网络错误：[WinError 10061] 由于目标计算机积极拒绝，无法连接。

    一个关键字都不命中 —— 于是「连接被拒 / 超时」这类最典型的瞬态故障
    **既不重试、也不触发 provider 故障转移**，直接抛给用户。
    实测：配好 providers.chain 也不会切换（本函数就是为此加的）。

    现在以「异常类型 + errno（含 WSA 码）+ HTTP 状态码」为准，与系统语言无关；
    英文关键字只作最后兜底。
    """
    if getattr(exc, "transient", False):
        return True
    for e in _exc_chain(exc):
        if isinstance(e, _TRANSIENT_TYPES):
            return True
        v = getattr(e, "errno", None)
        if isinstance(v, int) and (v in _TRANSIENT_ERRNOS or v in _WSA_TRANSIENT):
            return True
    m = re.search(r"\bHTTP\s+(\d{3})\b", str(exc))
    if m and m.group(1) in _TRANSIENT_HTTP:
        return True
    blob = (str(exc) + " " + type(exc).__name__).lower()
    return any(k in blob for k in _TRANSIENT_KEYWORDS)


class ApiError(Exception):
    """模型调用错误。

    [2026-10-04] 增加 transient 标记：_post_json 会把底层 socket 异常**包装**成
    ApiError，包装时若不把「这是瞬态错误」这个信息带出来，上层 stream_completion
    就只能看到一个中文消息，既认不出 errno、也认不出类型 —— 于是连接被拒这类
    最典型的瞬态故障在上层**既不重试也不做 provider 故障转移**（实测踩到）。

    [2026-10-16] 增加 retry_after：HTTP 错误里 `Retry-After` 头（429/503 常见）
    原来被**整条丢掉**，上层只能用自己那套 1/2/4 秒退避 —— 服务端说"等 30 秒"，
    我们 1 秒就再来，等于把它锤得更狠（可能延长封禁）。现在把这个数字带出来，
    由 `_wait_plan()` 统一决定是等、还是直接换 provider。
    """

    def __init__(self, message, transient=False, retry_after=None):
        super().__init__(message)
        self.transient = bool(transient)
        self.retry_after = retry_after


def _parse_retry_after(v):
    """把 `Retry-After` 头解析成秒数（float）；解析不出来返回 None。

    标准允许两种写法：delta-seconds（`30`）与 HTTP-date（`Wed, 21 Oct 2026 07:28:00 GMT`）。
    CDN/网关多用后者，所以两种都要认（只用标准库，符合本项目零依赖原则）。
    """
    if v is None:
        return None
    s = str(v).strip()
    if not s:
        return None
    try:
        return max(0.0, float(s))
    except (TypeError, ValueError):
        pass
    try:
        from email.utils import parsedate_to_datetime
        from datetime import datetime, timezone
        dt = parsedate_to_datetime(s)
        if dt is None:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return max(0.0, (dt - datetime.now(timezone.utc)).total_seconds())
    except Exception:                                           # noqa: BLE001
        return None


def _wait_plan(attempt, exc, has_alt=False):
    """决定这次失败后**等多久**再重试，返回 `(秒数, 给人看的一句话)`。

    [2026-10-16 新增·实测] 规则（按优先级）：
      1. 服务端给了 `Retry-After` 且**超过上限** `RETRY_AFTER_CAP`：
         · 还有别的 provider → **不等**（0 秒），立刻换过去 —— 干等 5 分钟不如换一家；
         · 没有别的 provider → 等上限那么多（我们不愿意等到它要的时间，如实说明）。
      2. 否则取 `max(2**attempt, Retry-After)`，再夹到上限。
    `2**attempt` 原来**没有上限**：`RETRY_TIMES` 调大后（档位里最大 8）会退避到
    128 秒以上，用户只看到终端卡住。
    """
    cap = float(getattr(config, "RETRY_AFTER_CAP", 30) or 30)
    base = float(2 ** attempt)
    ra = getattr(exc, "retry_after", None)
    if ra is not None and ra > cap and has_alt:
        return 0.0, ("服务端要求等 %gs（超过上限 %gs），有备用 provider —— 直接换过去"
                     % (ra, cap))
    wait = min(max(base, float(ra or 0.0)), cap)
    if ra is not None and ra > 0:
        return wait, ("服务端要求等 %gs；本次退避 %gs（上限 %gs）" % (ra, wait, cap))
    return wait, ""


#: 每个候选地址的连接上限（秒）。够本地/同城用；超时说明这个地址不可用。
_RACE_PER_ADDR = 3.0


class _RaceHTTPSConnection(http.client.HTTPSConnection):
    """DNS 解析出多个地址时**并发连接**，取最先连上的那个。

    [2026-10-16 新增·实测] 由来（用户报「输入后卡二十多秒」）：

        api.deepseek.com 解析出两个 IPv4 —— 116.196.150.245 与 119.188.175.46。
        实测：前者 TCP 443 **超时**（2 秒都连不上），后者 **0.01 秒**连上。
        而 urllib 是按 `getaddrinfo` 顺序**串行**试的：每次请求都先卡满超时
        （实测 15~22 秒）才轮到那个活地址 —— 于是"提问后二十多秒毫无反应"。

    这里给每个地址起一个线程去连，谁先成功用谁；随后仍以
    `server_hostname=<原主机名>` 包 TLS —— **SNI 与证书校验原样保留**，
    不是把域名换成 IP 去连（那会校验失败或降级安全）。

    单地址 / 全部失败时老老实实走父类实现，错误照原样抛出。
    """

    def connect(self):
        try:
            infos = socket.getaddrinfo(self.host, self.port,
                                       proto=socket.IPPROTO_TCP)
        except OSError:
            return super().connect()
        addrs = []
        for fam, _t, _p, _c, sa in infos:
            if (fam, sa) not in addrs:
                addrs.append((fam, sa))
        if len(addrs) <= 1:
            return super().connect()

        import queue as _queue
        import threading as _th
        per = min(_RACE_PER_ADDR, float(self.timeout or _RACE_PER_ADDR))
        q = _queue.Queue()

        def _try(fam, sa):
            sock = None
            try:
                sock = socket.socket(fam, socket.SOCK_STREAM)
                sock.settimeout(per)
                sock.connect(sa)
                sock.settimeout(self.timeout)
                q.put(sock)
            except Exception:                                   # noqa: BLE001
                if sock is not None:
                    try:
                        sock.close()
                    except Exception:                           # noqa: BLE001
                        pass

        for fam, sa in addrs:
            _th.Thread(target=_try, args=(fam, sa), daemon=True).start()
        winner = None
        for _ in range(len(addrs)):
            try:
                winner = q.get(timeout=per + 0.5)
                break
            except _queue.Empty:
                break
        if winner is None:
            return super().connect()
        self.sock = winner
        self.sock = self._context.wrap_socket(self.sock,
                                              server_hostname=self.host)


class _RaceHTTPSHandler(urllib.request.HTTPSHandler):
    """让 urllib 用上面那个"赛跑连接器"（`build_opener` 会自动跳过默认 HTTPS 处理器）。"""

    def https_open(self, req):
        return self.do_open(_RaceHTTPSConnection, req, context=self._context)


def _open_url(req, timeout, ctx):
    """统一出口：走赛跑连接器（HTTPS）；失败时由调用方按原逻辑处理。"""
    opener = urllib.request.build_opener(_RaceHTTPSHandler(context=ctx))
    return opener.open(req, timeout=timeout)


def _post_json(url, body, api_key, stream=False, timeout=120, retries=2):
    # [2026-09-30] 线上用紧凑分隔符。默认 json.dumps 会插 ", " 和 ": "，
    # 而那套工具 schema 实测 60,518 字符 / 每次请求都要发一遍，其中
    # 4,248 字符（7%）纯粹是分隔符空格。JSON 语义完全一样，服务端无所谓，
    # 但对 agent 这种"每轮发几十次相同前缀"的场景是白送的体积。
    data = json.dumps(body, ensure_ascii=False,
                      separators=(",", ":")).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
        "Accept": "text/event-stream" if stream else "application/json",
        "User-Agent": "xlly/16.0",
    }
    # [2026-09-28 fix] 网络抖动（连接被拒/超时/DNS 暂时失败）此前一抛了之，
    # 用户看到「网络错误」就以为挂了。现在对这类瞬态错误退避重试，
    # 只有重试仍失败才抛 ApiError；HTTP 错误（4xx/5xx）不重试。
    last_err = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=data, headers=headers,
                                     method="POST")
        try:
            ctx = ssl.create_default_context()
            try:
                ctx.maximum_version = ssl.TLSVersion.TLSv1_2
            except Exception:
                _qnote(sys.exc_info()[1], "llm/client:37")
                pass
            resp = _open_url(req, timeout, ctx)
            _llm_ok()
            return resp
        except urllib.error.HTTPError as e:
            try:
                err_body = e.read().decode("utf-8", errors="replace")
            except Exception:
                err_body = ""
            # [2026-10-16] 带上 Retry-After：429/503 的"请等 N 秒"原来是丢掉的
            _ra = _parse_retry_after(e.headers.get("Retry-After") if e.headers else None)
            _err = ApiError(f"HTTP {e.code}: {err_body[:400]}",
                            retry_after=_ra)
            _llm_error(_err)
            raise _err
        except (urllib.error.URLError, ssl.SSLError,
                ConnectionResetError, ConnectionAbortedError,
                http.client.RemoteDisconnected) as e:
            last_err = e
            # [2026-10-04 修] 判定统一走 is_transient_error（原来这里是英文
            # 关键字匹配，中文 Windows 上永不命中 -> 瞬态错误不重试）。
            if is_transient_error(e) and attempt < retries:
                _llm_retry()
                time.sleep(1.0 * (attempt + 1))
                continue
            # 用 from e 保留异常链，并把瞬态标记带出去 —— 否则上层拿到的只是
            # 一句中文消息，无法判断是否该重试/换 provider。
            _err = ApiError(f"网络错误：{getattr(e, 'reason', e)}",
                            transient=is_transient_error(e))
            _llm_error(_err)
            raise _err from e
    _err = ApiError(f"网络错误：{getattr(last_err, 'reason', last_err)}",
                    transient=is_transient_error(last_err))
    _llm_error(_err)
    raise _err from last_err


def _post_once(body, model_key="model", timeout=120, retries=None):
    """非流式调用，跟着 provider 故障转移链走（未配链时行为完全不变）。

    [2026-10-04 新增] 原先三个非流式调用点（simple_chat / optimize_prompt /
    vision_chat）一律直接打 config.BASE_URL + config.API_KEY，**配了
    providers.chain 也不生效** —— 故障转移只覆盖了主对话流。而这三个恰恰
    最不该整条挂掉：提示词优化、看图、以及安全哨兵那类「只等一行 JSON」的
    复核，都是被别处依赖的前置步骤。

    失败前进的策略与 stream_completion 保持一致（每次 attempt 取
    chain.current_spec()，瞬态错误就 advance()），不另立一套。

    retries 传给 _post_json；默认 0 = 它自己不重试，由本函数的外层循环
    统一决定重试与换 provider，避免「内层重试 3 次 x 外层 3 次」放大成 9 次。
    """
    if retries is None:
        retries = 0
    chain = _chain()
    attempts = max(1, getattr(config, "RETRY_TIMES", 3))
    last_err = None
    for attempt in range(attempts):
        spec = chain.current_spec() if chain else None
        b = dict(body)
        if spec:
            # 换 provider 必须同时换模型名：拿 A 家的模型名去发 B 家必然 400
            b["model"] = spec.get(model_key) or spec.get("model") or b.get("model")
        try:
            resp = _post_json(
                _endpoint(base=spec.get("base_url") if spec else None),
                b,
                (spec.get("api_key") if spec else None) or config.API_KEY,
                stream=False, timeout=timeout, retries=retries)
            if chain and spec:
                chain.mark_success(spec["name"])
            return resp
        except Exception as e:
            last_err = e
            if is_transient_error(e) and attempt < attempts - 1:
                # [2026-10-16] 与非流式同一套退避口径（认 Retry-After、夹上限）
                _has_alt = bool(chain and len(chain.specs) > 1)
                wait, _note = _wait_plan(attempt, e, has_alt=_has_alt)
                _ws = "%.6g" % wait
                if _note:
                    print(f"{C.YELLOW}  [!!] {_note}{C.RESET}")
                _llm_retry()
                if _has_alt:
                    nxt = chain.advance()
                    _llm_failover(nxt)
                    print(f"{C.YELLOW}  [!!] provider "
                          f"{spec.get('name') if spec else '?'} 不可用，"
                          f"切到 {nxt}（{_ws}s 后重试）{C.RESET}")
                else:
                    print(f"{C.YELLOW}  [!!] {e}，{_ws}s 后重试…{C.RESET}")
                if wait > 0:
                    time.sleep(wait)
                continue
            raise
    raise last_err


def _endpoint(path="chat/completions", base=None):
    b = (base or config.BASE_URL).rstrip("/")
    return f"{b}/{path}"


# ── provider 故障转移链 ────────────────────────────────────────────────
#
# [2026-10-04 修] providers/chain.py 与 providers/failover.py 此前**从未被导入**
# （全仓 grep 只有它们自己的引用），llm/client.py 一律直接用 config.BASE_URL /
# config.API_KEY。也就是说：在配置里写 providers.chain 完全没有效果 ——
# 一个「多 provider 自动切换」的能力，代码在、文档在、就是没接线。
#
# 现在把它接进唯一的主调用路径 stream_completion：
#   - 配置了 ≥2 个 provider 才启用；只配一个时保持原来的直连路径不变
#     （零行为变化，避免给绝大多数单 provider 用户引入风险）
#   - 每次尝试都从链的当前位取 spec（base_url / api_key / model）
#   - 遇到可重试错误就**前进一位**，下一次 attempt 立刻换 provider
#   - 成功则 mark_success，把该 provider 钉为当前位（下次优先用它）
_CHAIN_CACHE = {"built": False, "chain": None}


def _chain():
    """惰性构造故障转移链。未配置多 provider 时返回 None（走原路径）。"""
    if _CHAIN_CACHE["built"]:
        return _CHAIN_CACHE["chain"]
    _CHAIN_CACHE["built"] = True
    try:
        from .. import config_loader
        from ..providers.chain import build_chain, FailoverChain
        # [2026-10-04 修] 优先用**已生效**的 config.CFG，而不是重新从磁盘读。
        # 本模块其余地方一律走 config.* 全局量（BASE_URL / API_KEY / MODEL），
        # 只有这里从盘上重读，于是出现两种不一致：
        #   · 运行时用 config.apply({...}) 覆盖过配置（热加载、测试、
        #     上层注入）时，链看到的还是盘上的旧值 —— 链与 BASE_URL 说的
        #     不是同一件事；
        #   · 链是否启用取决于盘上有没有 chain，而调用方以为改了 CFG 就生效。
        # 盘上读取保留为兜底（CFG 为空时仍是原行为）。
        cfg = getattr(config, "CFG", None) or config_loader.load() or {}
        specs = [s for s in build_chain(cfg) if s.get("base_url")]
        if len(specs) > 1:
            _CHAIN_CACHE["chain"] = FailoverChain(specs)
    except Exception:
        _qnote(sys.exc_info()[1], "llm/client:_chain")
        _CHAIN_CACHE["chain"] = None
    return _CHAIN_CACHE["chain"]


def reload_chain():
    """配置热加载后调用：下次请求重建链。"""
    _CHAIN_CACHE["built"] = False
    _CHAIN_CACHE["chain"] = None
    return True


def _sanitize_messages(messages):
    """思考模式对 reasoning_content 的传回规则。

    [2026-09-30 修] 原实现「只保留最后一条 assistant 的 reasoning_content」，
    只要这一轮用过工具就必然 400：

        HTTP 400: The `reasoning_content` in the thinking mode must be
        passed back to the API.

    原因：DeepSeek 思考模式要求**带 tool_calls 的那条 assistant 消息**
    把 reasoning_content 原样传回，模型要靠它接着那段推理走。工具调用后
    最后一条 assistant 往往是最终回答，于是那条带 tool_calls 的成了"非最后
    一条"，reasoning_content 被剥掉 -> 下一轮 400。**不是偶发，是必现。**

    规则：
      * 带 tool_calls 的 assistant：保留（接口硬要求）
      * 最后一条 assistant：保留（续写上下文）
      * 其余普通 assistant：去掉（省 token，且接口不需要历史思考内容）
    """
    if not messages:
        return messages
    last_asst = -1
    for i in range(len(messages) - 1, -1, -1):
        m = messages[i]
        if isinstance(m, dict) and m.get("role") == "assistant":
            last_asst = i
            break
    out = []
    for i, m in enumerate(messages):
        if not isinstance(m, dict):
            out.append(m)
            continue
        m2 = dict(m)
        if "reasoning_content" in m2:
            keep = (i == last_asst) or bool(m2.get("tool_calls"))
            if not keep:
                m2.pop("reasoning_content", None)
        out.append(m2)
    return out


_LAST_USAGE = threading.local()


def _last_usage() -> dict:
    """最近一次 stream_completion 的真实用量（线程内旁路）。

    [2026-10-09 新增] 供模式引擎等上层把真实 token 流进熔断/预算，
    替代"按结果文本长度估算"的假计数。没有则返回 {}。

    [2026-10-25 收编后] 产品侧最后一个消费者（orchestrator 的用量回流）
    已改读 `state.usage_snapshot()` 的调用前后差值 —— 那个口径能覆盖
    多步调用，而这里只有"最后一次"。于是本函数只剩**测试**在读（用量
    通路的验收入口），按孤儿审计 D2 的口径（公开符号无人接线=待办）
    收回为私有旁路；功能一字未改。
    """
    try:
        return dict(getattr(_LAST_USAGE, "v", None) or {})
    except Exception:
        return {}


def _prefix_fingerprint(body) -> dict:
    """这次请求"前缀"的短指纹：system 文本 / 工具 schema / 工具名集合。

    [2026-10-18 §87 新增] 为什么要它：`health` 的「缓存复用」只知道命中率低，
    不知道**哪一块**在变 —— 提示词里的时间戳、工具集增删、schema 改写，
    看起来都一样。这里各算一个 10 位哈希随用量记账（只存哈希、不存正文），
    由 `scripts/xlly_prefix_diff.py` 比对相邻调用，把"谁在改前缀"指出来。
    纯读，不改请求体，也不多花一分钱。
    """
    def _h(x):
        try:
            import hashlib
            raw = x if isinstance(x, str) else json.dumps(
                x, ensure_ascii=False, sort_keys=True, default=str)
            return hashlib.sha1(raw.encode("utf-8", "replace")).hexdigest()[:10]
        except Exception:                                        # noqa: BLE001
            return "?"
    msgs = body.get("messages") or []
    sys_text = ""
    for m in msgs:
        if isinstance(m, dict) and m.get("role") == "system":
            sys_text = str(m.get("content") or "")
            break
    tools = body.get("tools") or []
    names = []
    for t in tools:
        try:
            names.append(str((t.get("function") or {}).get("name") or ""))
        except Exception:                                        # noqa: BLE001
            names.append("")
    return {"sfp": _h(sys_text), "tfp": _h(tools),
            "tnf": _h(",".join(sorted(names))), "n": len(tools),
            "model": str(body.get("model") or "")}


_CALL_MODEL = threading.local()      # 线程局部：按调用切模型


def _lean_task_text(messages) -> str:
    """取"当前任务文本"（最后一条 user 消息），供工具 schema 按需加载。

    [2026-10-11] 只在 TOOL_SCHEMA_LEAN 打开时才被用到；关着时 get_tools() 忽略它，
    调用形状与行为都与改动前一致。取不到就返回空串。
    """
    try:
        for m in reversed(list(messages or [])):
            if not isinstance(m, dict) or m.get("role") != "user":
                continue
            c = m.get("content")
            if isinstance(c, list):
                c = " ".join(str(x) for x in c)
            return str(c or "")[:2000]
    except Exception as _e:                                            # noqa: BLE001
        _qnote(_e, "llm/client.py:324")
    return ""


def resolve_model(model=None):
    """按调用解析模型名。优先级：**显式参数 > 线程局部覆盖 > 当前模型**。

    [2026-10-11 新增] 这是"按调用切模型"的唯一裁决点 —— 让便宜档/贵档能在同一次
    会话里共存。默认（都不给）**与改动前完全一致**。

    为什么要线程局部：主循环的 `_stream_with_hook` 被 `agent/kernel/planner.py`
    包成了 `wrapped(history, hook)`（**不吃额外关键字参数**），所以那条路径没法
    用参数传模型，只能靠 `set_call_model()` 在"调用那一刻"设一个覆盖。
    """
    want = str(model or "").strip()
    if want:
        return want
    try:
        local = str(getattr(_CALL_MODEL, "value", "") or "").strip()
    except Exception:                                            # noqa: BLE001
        local = ""
    return local or current_model()


def set_call_model(model=None):
    """设/清"本次调用用哪个模型"（线程局部，None = 清除）。"""
    try:
        _CALL_MODEL.value = str(model or "").strip()
    except Exception as _e:                                            # noqa: BLE001
        _qnote(_e, "llm/client.py:353")
    return get_call_model()


def get_call_model() -> str:
    try:
        return str(getattr(_CALL_MODEL, "value", "") or "")
    except Exception:                                            # noqa: BLE001
        return ""


def stream_completion(messages, show=True, track=True, on_delta=None, model=None):
    """流式补全。on_delta(kind, text) 可选回调：kind 为 reasoning / content，
    供主循环等调用方逐 token 转发事件（UI 推流），不影响本函数的打印逻辑。

    [2026-09-28 fix] 成为**活的调用路径上唯一**的 SSE 实现：agent/loop.py 的副本已删除，
    统一重试、max_tokens 配置与 reasoning_content 清洗。
    [2026-10-16 更正措辞] 原来这里写"全项目唯一 SSE 实现"——**不准确**：
    `xlly_harness/web/server.py`（旧 stdlib Web 后端）里还留着一份 `_stream_to_web`，
    同样解析 SSE、同样硬编码 temperature=0.3、还会用 `_post_json` 的默认重试。
    那份**已经没人 import**（全仓只有 server/app.py 与 routes_webui.py 的注释提到
    "此前只在**旧的** web/server.py 里实现过"），属于历史遗留；本函数是活路径上的唯一实现。
    若哪天要复活那份，请先读 docs/PORTABLE.md 与 HANDOFF §20.3 里列的证据。
    """
    from ..tools.registry import get_tools

    # [2026-11-01] 本机端点没起服务时：先做内存体检，再按预算自动拉起
    # （防"没算内存就启动"把系统换页打死）。云端模型完全不走这里。
    try:
        from ..agent.local_launcher import ensure_local_server
        ensure_local_server()
    except Exception as _e:                                        # noqa: BLE001
        _qnote(_e, "llm/client:ensure_local_server")

    body = _build_stream_body(messages, model, get_tools)
    # [2026-10-18 §87] 前缀指纹（只在要记账时算，纯读）
    _prefix_meta = _prefix_fingerprint(body) if track else None

    last_err = None
    retries = max(1, getattr(config, "RETRY_TIMES", 3))
    llm_timeout = getattr(config, "LLM_TIMEOUT", 180)
    chain = _chain()
    for attempt in range(retries):
        # [2026-10-04] 有链就按链的当前位取端点/钥匙/模型；没有就沿用原全局配置。
        spec = chain.current_spec() if chain else None
        if spec:
            body["model"] = spec.get("model") or current_model()
        try:
            resp = _post_json(
                _endpoint(base=spec.get("base_url") if spec else None),
                body,
                (spec.get("api_key") if spec else None) or config.API_KEY,
                stream=True, timeout=llm_timeout,
                # [2026-10-16 修·实测] **内层不许再重试**（retries=0）。
                # 重试与 provider 故障转移由本函数外层统一负责（2**attempt 退避 + chain.advance）。
                # 原来不传 -> 用 _post_json 的默认 2（内层 3 次），与外层 RETRY_TIMES(默认 3)
                # 叠加最多 **9 次请求**：
                #   · 对 429/503 的端点等于"锤得更狠"，可能延长封禁；
                #   · 每次换 provider 之前白烧 3 次请求 + 约 3s 退避 → 故障转移被拖慢一倍以上。
                # 非流式那条（_post_once）早就显式传 0，并在 docstring 里写明
                # "避免内层重试 3 次 x 外层 3 次放大成 9 次" —— 流式这条一直没有，
                # 同一件事两套口径。用例：tests/llm_retry_test.py
                retries=0)
            _st = _read_sse(resp, show, on_delta)
            content = _st["content"]
            reasoning = _st["reasoning"]
            tool_calls = _st["tool_calls"]
            usage = _st["usage"]
            finish_reason = _st["finish_reason"]
            if _st["printed_content"] or _st["printed_reasoning"]:
                print()

            if usage:
                _stash_usage(usage)
            if track and usage:
                _track_usage_full(usage, _prefix_meta)

            msg = _build_stream_msg(content, reasoning, tool_calls, usage,
                                    finish_reason)
            if chain and spec:
                chain.mark_success(spec["name"])   # 钉住可用的那个，下次优先
            return msg

        except (ApiError, ssl.SSLError,
                ConnectionResetError, ConnectionAbortedError,
                http.client.RemoteDisconnected) as e:
            last_err = e
            # [2026-10-04 修] 同步改用 is_transient_error：原先是英文关键字匹配，
            # 中文 Windows 的连接被拒消息一个关键字都不命中，于是**既不重试、
            # 也不切换 provider**，故障转移等于没接。
            # [2026-10-16 修·写用例时发现] 补上 `attempt < retries - 1` 守卫：
            # 原来**最后一次尝试也会先睡一觉再抛**（1/2/4 秒照睡），纯白等；
            # 非流式那条（_post_once）一直有这个守卫，流式这条没有。
            if is_transient_error(e) and attempt < retries - 1:
                # [2026-10-16] 退避统一走 _wait_plan：认 Retry-After、并夹到上限
                # （原来 wait = 2**attempt，无上限、也不看服务端的"请等 N 秒"）。
                _has_alt = bool(chain and len(chain.specs) > 1)
                wait, _note = _wait_plan(attempt, e, has_alt=_has_alt)
                _ws = "%.6g" % wait
                if _note:
                    print(f"{C.YELLOW}  [!!] {_note}{C.RESET}")
                # [2026-10-14 修·审计发现] 重试原来只在控制台 `print`（TUI 里会被状态栏/
                # 重绘盖掉），结构化日志里一条都没有 —— 卡住时看不出它其实在退避重试。
                # 补一条审计，让 data/logs/xlly.log 能留下「第 n/N 次重试」的痕迹。
                _qnote(RuntimeError("LLM 调用失败，将重试（第 %d/%d 次，%ss 后）：%s"
                                    % (attempt + 1, retries, _ws, e)),
                       "llm/client:retry")
                # 故障转移真正生效的地方：本轮失败就前进一位，
                # 下一次 attempt 会换成链上的下一个 provider（端点/钥匙/模型）。
                _llm_retry()
                if _has_alt:
                    nxt = chain.advance()
                    _llm_failover(nxt)
                    print(f"{C.YELLOW}  [!!] provider "
                          f"{spec.get('name') if spec else '?'} 不可用，"
                          f"切到 {nxt}（{_ws}s 后重试）{C.RESET}")
                else:
                    print(f"{C.YELLOW}  [!!] {e}，{_ws}s 后重试…{C.RESET}")
                if wait > 0:
                    time.sleep(wait)
                continue
            raise
    raise last_err


def _build_stream_body(messages, model, get_tools) -> dict:
    """流式请求体：模型/消息/工具/采样参数（配置缺省时不写键）。"""
    body = {
        "model": resolve_model(model),
        "messages": _sanitize_messages(messages),
        "tools": get_tools(_lean_task_text(messages)),   # [2026-10-11] 按需加载
        "tool_choice": "auto",
        "temperature": getattr(config, "MODEL_TEMPERATURE", 0.3),
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    mt = getattr(config, "MODEL_MAX_TOKENS", 0)
    if mt > 0:
        body["max_tokens"] = mt
    tp = getattr(config, "MODEL_TOP_P", 1.0)
    if tp < 1.0:
        body["top_p"] = tp
    fp = getattr(config, "MODEL_FREQ_PENALTY", 0.0)
    if fp != 0.0:
        body["frequency_penalty"] = fp
    pp = getattr(config, "MODEL_PRESENCE_PENALTY", 0.0)
    if pp != 0.0:
        body["presence_penalty"] = pp
    seed = getattr(config, "MODEL_SEED", -1)
    if seed >= 0:
        body["seed"] = seed

    effort = getattr(config, "MODEL_EFFORT", "")
    if effort:
        body["reasoning_effort"] = effort
    return body


def _read_sse(resp, show, on_delta) -> dict:
    """逐行解析 SSE：思考/正文/工具调用三路累积（顺带按 show 流式打印）。"""
    content = ""
    reasoning = ""
    tool_calls = {}
    printed_reasoning = False
    printed_content = False
    usage = None
    finish_reason = None

    for raw_line in resp:
        line = raw_line.decode("utf-8", errors="replace").strip()
        if not line:
            continue
        if line.startswith("data: "):
            payload = line[6:]
        elif line.startswith("data:"):
            payload = line[5:]
        else:
            continue
        if payload == "[DONE]":
            break
        try:
            chunk = json.loads(payload)
        except json.JSONDecodeError:
            continue

        if chunk.get("usage"):
            usage = chunk["usage"]

        choices = chunk.get("choices") or []
        if not choices:
            continue
        _fr = choices[0].get("finish_reason")
        if _fr:
            finish_reason = _fr
        delta = choices[0].get("delta") or {}

        # 思考过程（DeepSeek reasoner 等支持 reasoning_content 的模型）
        rc = delta.get("reasoning_content")
        if rc:
            if show and not printed_reasoning:
                print(f"\n{C.DIM}思考中… {C.RESET}", end="", flush=True)
                printed_reasoning = True
            if show:
                print(f"{C.DIM}{rc}{C.RESET}", end="", flush=True)
            reasoning += rc
            if on_delta:
                on_delta("reasoning", rc)

        if delta.get("content"):
            if show and printed_reasoning and not printed_content:
                print()
            if show and not printed_content:
                print(f"\n{C.GREEN}Agent > {C.RESET}", end="", flush=True)
                printed_content = True
            if show:
                print(delta["content"], end="", flush=True)
            content += delta["content"]
            if on_delta:
                on_delta("content", delta["content"])

        if delta.get("tool_calls"):
            for tc in delta["tool_calls"]:
                idx = tc.get("index", 0)
                if idx not in tool_calls:
                    tool_calls[idx] = {"id": "", "name": "", "arguments": ""}
                if tc.get("id"):
                    tool_calls[idx]["id"] = tc["id"]
                fn = tc.get("function") or {}
                if fn.get("name"):
                    tool_calls[idx]["name"] = fn["name"]
                if fn.get("arguments"):
                    tool_calls[idx]["arguments"] += fn["arguments"]
    return {"content": content, "reasoning": reasoning,
            "tool_calls": tool_calls, "usage": usage,
            "finish_reason": finish_reason,
            "printed_reasoning": printed_reasoning,
            "printed_content": printed_content}


def _stash_usage(usage) -> None:
    """把真实用量挂到线程本地，供上层读取（不进 msg，避免厂商接口拒收）。"""
    # 为什么不用返回值传：`msg` 会作为 assistant 消息回灌进下一轮请求，
    # 往里塞自定义键有被厂商接口拒绝的风险。所以走旁路，谁需要谁取。
    try:
        _p0 = usage.get("prompt_tokens", 0) or 0
        _c0 = usage.get("completion_tokens", 0) or 0
        _t0 = usage.get("total_tokens", _p0 + _c0) or (_p0 + _c0)
        _LAST_USAGE.v = {"prompt": _p0, "completion": _c0, "total": _t0}
    except Exception as _e:
        _qnote(_e, "llm/client.py:506")


def _track_usage_full(usage, prefix_meta) -> None:
    """记账：usage 计数 + cost.json 金额 + token_stats.cost_usd（两处同值）。"""
    p = usage.get("prompt_tokens", 0) or 0
    c = usage.get("completion_tokens", 0) or 0
    t = usage.get("total_tokens", p + c) or (p + c)
    track_usage(p, c, t)
    # [2026-09-28 fix] 成本记账：此前 cost.track 从未被调用，cost.json 恒空。
    # [2026-09-29 v2] 传入缓存命中/未命中，按官方口径计价（修正约 5 倍虚高）。
    # [2026-10-18 修·两套账口径不一致] 把 cost.track 的返回值同时写进
    # token_stats，保证 cost.json 与 token_stats.cost_usd 两个口径一致。
    _cost_val = 0.0
    # [2026-11-03] 缓存口径统一走 cache_tokens（DeepSeek/OpenAI/Anthropic 兼容）
    _hit, _miss = cache_tokens(usage)
    try:
        from .. import cost as _cost
        _cost_val = float(_cost.track(
            current_model(), p, c,
            cache_hit=_hit, cache_miss=_miss) or 0.0)
    except Exception as _e:
        _qnote(_e, "llm.cost_track")
    # [2026-09-29 fix] token 记账中央化：每次真实 LLM 调用统一入账，
    # 与上游界面无关；TUI 侧不再重复记账，避免双记。
    try:
        from ..storage import token_stats as _ts
        from ..state import STATE as _st
        _key = (f"{_st.get('workspace', 'default')}/"
                f"{_st.get('session', 'main')}")
        _ts.add(p, c, _hit, _miss,
                model=current_model(), session=_key,
                cost_usd=_cost_val, meta=prefix_meta)
    except Exception as _e:
        _qnote(_e, "llm.token_stats")


def _build_stream_msg(content, reasoning, tool_calls, usage, finish_reason) -> dict:
    """组装 assistant 消息：短键 + 接口原名两套 usage（消费方口径不统一）。"""
    msg = {"role": "assistant", "content": content}
    # [2026-10-10 fix] 主循环读接口原名，模式引擎读短键；短键是既有契约不能删。
    _p = (usage or {}).get("prompt_tokens", 0) or 0
    _c = (usage or {}).get("completion_tokens", 0) or 0
    _t = (usage or {}).get("total_tokens", 0) or 0
    msg["_usage"] = {
        "prompt": _p, "completion": _c, "total": _t,
        "cache_hit": (usage or {}).get("prompt_cache_hit_tokens", 0) or 0,
        "cache_miss": (usage or {}).get("prompt_cache_miss_tokens", 0) or 0,
        # 接口原名（agent/loop.py 的 _usage_tokens 认这三个）
        "prompt_tokens": _p,
        "completion_tokens": _c,
        "total_tokens": _t or (_p + _c),
    }
    if finish_reason:
        msg["_finish_reason"] = finish_reason
    if reasoning:
        msg["reasoning_content"] = reasoning
    if tool_calls:
        msg["tool_calls"] = [
            {"id": v["id"], "type": "function",
             "function": {"name": v["name"], "arguments": v["arguments"]}}
            for _, v in sorted(tool_calls.items())]
    return msg


def simple_chat(messages, model=None, max_tokens=None, tools=None):
    """一次性的简单问答调用（不进会话历史、不流式）。

    max_tokens：限制输出长度。**安全哨兵那类「只等一行 JSON」的场景必须传** ——
    不限制的话模型可能生成一大段解释，把单次调用拖到几十秒。实测就是这个原因
    让语义复核每次都卡在超时边缘（10 条测试全部 12.0s 超时）。

    tools：[2026-10-30 省 token] 压缩摘要要把会话自己的工具 schema 一起带上，
    否则请求的 token 序列从开头就与真实会话不同，提供方的上下文缓存一条都命中
    不了（见 agent/compact.py 的热前缀回放）。
    """
    body = {
        # [2026-09-29 fix] 入参若是正式名，统一转接口 id，避免调用方传错
        "model": config.to_api_model(model) if model else current_model(),
        "messages": messages,
        "temperature": getattr(config, "MODEL_TEMPERATURE", 0.2),
    }
    if tools:
        body["tools"] = tools
    if max_tokens:
        body["max_tokens"] = int(max_tokens)
    # [2026-10-04] 改走 _post_once：跟随 provider 故障转移链
    resp = _post_once(body, timeout=getattr(config, "LLM_TIMEOUT", 120))
    data = json.loads(resp.read().decode("utf-8", errors="replace"))
    return (data.get("choices") or [{}])[0].get("message", {}).get("content", "") or ""


# [2026-09-30] 提示词优化（输入末尾 ?? 标记触发，TUI _chat_loop 调用）
_OPTIMIZE_SYS = (
    "你是提示词优化器。把用户的输入改写成一条更清晰、具体、结构完整的提示词："
    "补全隐含意图、明确目标与约束、去除口语冗余；"
    "不要回答问题本身，只输出优化后的提示词原文，不要任何解释或前后缀；"
    "保持用户的原意与语言（中文输入就输出中文）。"
)


def optimize_prompt(user_text):
    """把一条用户输入改写成更好的提示词（独立小调用，不进会话历史）。

    用途：输入末尾 ?? / ？？ 标记触发。记账进 token_stats 的
    "prompt-optimize" 独立会话桶（TUI 进程直写账本，token_stats
    有跨进程 flock 保护，与 server 记账互不冲突）。
    失败时抛异常，由调用方决定回退行为（按原文发送）。
    """
    body = {
        "model": current_model(),
        "messages": [
            {"role": "system", "content": _OPTIMIZE_SYS},
            {"role": "user", "content": user_text},
        ],
        # 优化是确定性改写任务，固定低温，不走对话温度
        "temperature": 0.2,
    }
    # [2026-10-04] 改走 _post_once：跟随 provider 故障转移链
    resp = _post_once(body, timeout=getattr(config, "LLM_TIMEOUT", 120))
    data = json.loads(resp.read().decode("utf-8", errors="replace"))
    out = ((data.get("choices") or [{}])[0].get("message", {})
           .get("content", "") or "").strip()
    if not out:
        raise ValueError("优化结果为空")
    u = data.get("usage") or {}
    if u:
        try:
            from ..storage import token_stats
            token_stats.add(
                int(u.get("prompt_tokens") or 0),
                int(u.get("completion_tokens") or 0),
                int(u.get("prompt_cache_hit_tokens") or 0),
                int(u.get("prompt_cache_miss_tokens") or 0),
                model=body["model"], session="prompt-optimize")
        except Exception:
            _qnote(sys.exc_info()[1], "llm/client:optimize_book")
    return out


def vision_chat(b64, ext, question):
    body = {
        "model": current_vision_model(),
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": question},
                {"type": "image_url",
                 "image_url": {"url": f"data:image/{ext};base64,{b64}"}},
            ],
        }],
        "temperature": float(getattr(config, "VISION_TEMPERATURE",
                            getattr(config, "MODEL_TEMPERATURE", 0.3)) or 0.3),
    }
    # [2026-10-04] 改走 _post_once：跟随 provider 故障转移链。
    # model_key="vision_model"：链上的 spec 可以单独指定该家的视觉模型；
    # 没配就退回该家的默认模型（见 _post_once 的取值顺序）。
    resp = _post_once(body, model_key="vision_model",
                      timeout=getattr(config, "LLM_TIMEOUT", 300))
    data = json.loads(resp.read().decode("utf-8", errors="replace"))
    return (data.get("choices") or [{}])[0].get("message", {}).get("content", "") or "(无描述)"


def reset():
    pass
