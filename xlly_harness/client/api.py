"""XLLY 客户端 SDK。TUI/App 用这个调后端。"""

# [2026-10-11 修] 这个作用域里用了 _qnote(_e, ...) 但没绑定它 ——
# except 真触发时就是 NameError（静态扫描抓到 29 处，全在这一类）。
try:
    from ..quiet import note as _qnote
except Exception:                                    # pragma: no cover
    def _qnote(*_a, **_k):
        return None

import json
import os
import time

# [2026-10-25 · P2 去自研轮子] HTTP/SSE 传输收口到 client/transport.py：
# httpx 可选优先、缺库回退标准库 urllib，重试/超时/代理/错误翻译都在那里。
# 对外契约（`_req` 返回 dict、HTTP 错误不抛而是 `{"error": ...}`）保持不变。
# 注意：回环地址仍**强制直连**，不走系统/环境代理 —— 见 transport.proxy_for()
# 里的注释（2026-10-02 TUI「发消息后无响应」事故根因）。
from . import transport as _transport

# 兼容旧调用方/测试：这两个函数原来的家在本模块，现由 transport 统一实现。
_is_transient = _transport.is_transient
_friendly_net_error = _transport.friendly_net_error


def _restart_pending():
    """后端是否正在重启：restart_safely 留下的标记文件还在就算在重启。

    [2026-10-16 修·路径唯一事实源] 原来写死主目录下的路径 —— 而标记文件是
    `tools/resume_tools.py:150` 写在 **config.ROOT_DIR** 下的
    （`boot/daemon.py:91`、`server/app.py:1298` 也都按数据根读写）。
    便携布局下客户端于是**永远看不到标记**：计划重启期间会把"正在重启"当成
    "后端死了"，重连窗口与提示全错。同一个文件第 178 行早就写过这条教训。
    """
    try:
        from .. import config as _cfg
        root = _cfg.ROOT_DIR
    except Exception:                                            # noqa: BLE001
        root = os.path.expanduser("~/.xlly_harness")
    return os.path.exists(os.path.join(root, "restart.pending"))


# 重连退避序列：0.5/1/2/4/8/16/30，封顶 30，累计约 61.5 秒。
# [2026-10-25 · P2] 唯一事实源搬到 transport.BACKOFF_SEQ，这里只做旧名兼容。
_BACKOFF = _transport.BACKOFF_SEQ


def _client_token() -> str:
    """本机 CLI 调后端时要不要带令牌。

    [2026-10-11 修·真事故] 起因：为了让云主机的 443 服务绑公网，我在**共享的**
    config.toml 里写了 `[server] token` —— 结果同一数据根下、CLI 临时拉起的
    8765 后端也要求令牌，而 CLI 客户端**从来没发过**这个头，于是 SSH 进去敲任何
    指令都回「未授权：缺少或错误的访问令牌」。修法两条：
      · 这里：配置/环境里有令牌就带上（回环也一样，无害）；
      · 服务端 `_server_token()`：优先读环境变量，公网服务用 Environment 注入，
        不必再污染共享配置。
    """
    v = (os.environ.get("XLLY_TOKEN") or os.environ.get("XLLY_SERVER_TOKEN") or "").strip()
    if v:
        return v
    try:
        from .. import config_loader
        cfg = config_loader.load() or {}
        return str(((cfg.get("server") or {}).get("token") or "")).strip()
    except Exception:                                            # noqa: BLE001
        return ""


class XllyClient:
    def __init__(self, base_url="http://127.0.0.1:8765", insecure_tls=False):
        self.base = base_url.rstrip("/")
        # [2026-10-18 新增·云端自续] 服务端启用 TLS（XLLY_TLS_CERT/KEY）时，自续的
        # "自调自己"也必须是 https；而云端用的是**自签证书**，urllib 默认校验会失败。
        # 这个开关只给**同机回环自调**用：证实对端就是本进程，校验没有意义（也因为
        # 自签证书没有可信 CA）。外部客户端不要开它。
        self.insecure_tls = bool(insecure_tls)
        # [2026-10-25 · P2] 兼容旧属性：旧版把 urllib opener 缓存在实例上，
        # 现在 transport 按请求现建（代理/TLS 参数随 URL 变），所以这里只是
        # 占位。`goal_selfcall_base_test.py` 仍会探测它「存在」。
        self._opener = None
        # [P2-15] 本客户端自己认定的当前会话。服务端的 "current" 是全局单值，
        # 多终端/多个客户端共用同一个后端时它不一定是「本界面正在看的会话」；
        # history() 必须先认这里，再退回 status。
        self.session = ""

    def _req(self, method, path, payload=None, timeout=30,
             retries=None, retry_delay=None, wait_seconds=None,
             quiet=False):
        # [2026-10-22 · 全屏 TUI 重连刷屏] quiet=True 时退避期间不再 print
        # 「[..] 等待后端重启中…」—— 全屏界面里这行会直接踩坏渲染，且
        # TUI/REPL 自己会用状态栏提示。只静默退避；重试预算与退避序列不变。
        # 默认 False 保持所有既有调用方行为不变。
        #
        # [2026-10-25 · P2] 真正的发请求/重试/错误翻译已收口到 transport.py：
        # httpx 在走 httpx，不在走 urllib，本方法只负责拼 URL/头/令牌。
        # 返回结构（dict、`{"error": ...}` 不抛）与旧实现逐字段一致。
        headers = {"Accept": "application/json"}
        _tok = _client_token()
        if _tok:
            headers["X-XLLY-Token"] = _tok
        if payload is not None:
            headers["Content-Type"] = "application/json"
        return _transport.request_json(
            method, self.base + path, payload, headers=headers,
            timeout=timeout, retries=retries, retry_delay=retry_delay,
            wait_seconds=wait_seconds, quiet=quiet,
            insecure_tls=self.insecure_tls)

    def _req_quiet(self, *args, quiet=False, **kwargs):
        """带 quiet 的重试请求（静默退避），并兼容窄签名假客户端。

        [2026-10-22 · TUI 集成反馈] quiet=False 时**完全不传**该关键字，
        既有假客户端/测试替换的 `_req(method, path, payload, timeout)` 不会
        被新参数破坏；只有显式 quiet=True 才传。若对端 `_req` 重写后不接受
        quiet（旧测试夹具），回退一次不带的调用——第二次若仍 TypeError 会
        照常抛出，不会吞掉真实错误（被回退的只是传输层提示开关）。
        """
        if not quiet:
            return self._req(*args, **kwargs)
        try:
            return self._req(*args, quiet=True, **kwargs)
        except TypeError:
            return self._req(*args, **kwargs)

    def wait_ready(self, timeout=60, interval=2.0):
        """轮询 /health，200 就返回 True；超时返回 False。"""
        t0 = time.time()
        while time.time() - t0 < timeout:
            try:
                # [2026-10-25 · P2] 探活也走 transport（单次、3 秒超时、不重试）；
                # 区别只在「要状态码」，所以用 probe 而不是 get_json。
                r = _transport.probe(self.base + "/health", timeout=3.0,
                                     insecure_tls=self.insecure_tls)
                if r.status == 200:
                    return True
            except Exception as _e:
                _qnote(_e, "client/api.py:133")
            time.sleep(interval)
        return False

    def pending_turn(self, quiet=False):
        """有没有待续接的回合。先问后端，拿不到再读本地文件兜底。"""
        r = self._req_quiet("GET", "/v1/turns/pending", wait_seconds=5,
                            quiet=quiet)
        if isinstance(r, dict) and r.get("pending"):
            return r
        try:
            # [2026-10-09 修] 不能写死 ~/.xlly_harness：便携版的数据目录由
            # config.ROOT_DIR 决定（跟着盘走）。写死会读错地方，后端不可达时
            # 明明有残留 journal 也判成「无 pending」，续接静默失效。
            from .. import config as _cfg
            _root = getattr(_cfg, "ROOT_DIR", "") or os.path.expanduser(
                "~/.xlly_harness")
            p = os.path.join(_root, "running_turn.json")
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
            if (isinstance(d, dict) and d.get("turn_id")
                    and d.get("status") == "running"):
                return {"pending": True, "turn": d}
        except Exception as _e:
            _qnote(_e, "client/api.py:156")
        return {"pending": False}

    def resume_turn(self, turn_id=""):
        """请后端把 pending 回合续上。"""
        return self._req("POST", "/v1/turns/resume",
                         {"turn_id": turn_id})

    # ── 基础 ──
    def health(self, retries=None):
        # [2026-10-02 fix] retries=0：只探一次、不做退避重试。
        # 用于"服务到底在不在"的快速探测；否则探测本身会触发 _req 的
        # 长重试（打印"等待后端重启中…"），把 _ensure_server 卡死。
        return self._req("GET", "/health", retries=retries)

    def status(self, retries=None, quiet=False):
        """后端状态。

        [2026-10-05] 加 retries 透传：**后台轮询**必须传 `retries=0`
        （只探一次、不退避）。否则状态轮询器每 5 秒调一次，每次都会在
        _req 里跑满 10 秒退避并打印
            [..] 等待后端重启中… (0 秒) (1 秒) (3 秒) (7 秒) (10 秒)
        屏幕上就成了无限刷屏（fcli 实测就是这样），而且每次都白等 10 秒。

        [2026-10-22] 再加 quiet 透传：全屏 TUI 的后台刷新一律传
        `quiet=True`，断线时只静默退避，不往备用屏 print。
        """
        return self._req_quiet("GET", "/v1/status", retries=retries,
                               quiet=quiet)

    # ── 后端看门狗归属（重启后的后端接管）──
    def adopt_parent(self, pid):
        """把自己（pid）登记为后端父进程看门狗目标。

        [2026-10-22 · 自重启链路] 后端被 launcher 重启后已经与旧客户端脱钩；
        重连成功的客户端必须接管看门狗，否则关掉客户端会留下孤儿后端。
        后端侧契约（POST /v1/server/parent）：{"ok":true,"watching":<pid>}。
        retries=0：接管是 best-effort，失败不该拖住重连。
        """
        try:
            pid = int(pid)
        except Exception:
            return {"ok": False, "error": "invalid pid"}
        return self._req("POST", "/v1/server/parent", {"pid": pid},
                         retries=0)

    def parent_watch(self):
        """当前后端看门狗盯着的父进程 pid（0/缺省 = 不 watching）。"""
        return self._req("GET", "/v1/server/parent", retries=0)

    def set_readonly(self, on):
        """切换服务端的「计划（只读）」状态。

        [2026-10-22] 收进 client 是为了守住架构约束：
        tui_client_contract_test 明确禁止活跃 UI/CLI 文件里出现 /v1 路由
        字符串（界面层不许直连 HTTP）。之前我在 tui_settings 里直接写了
        路径，测试当场就红了，这里按规矩补封装。
        """
        return self._req("POST", "/v1/mode/readonly", {"on": bool(on)})

    def tools(self):
        return self._req("GET", "/v1/tools")

    def call_tool(self, name, args=None):
        return self._req("POST", "/v1/tools/call",
                         {"name": name, "args": args or {}})

    def tools_active(self):
        return self._req("GET", "/v1/tools/active")

    def unlock_all(self):
        return self._req("POST", "/v1/tools/unlock_all", {})

    def lock_all(self):
        return self._req("POST", "/v1/tools/lock_all", {})

    # ── 会话 ──
    def sessions(self):
        return self._req("GET", "/v1/sessions")

    def session_search(self, query="", limit=5, days=0):
        """跨会话正文检索（GET /v1/sessions/search）。"""
        from urllib.parse import urlencode
        qs = urlencode({"q": str(query or ""),
                        "limit": int(limit or 5),
                        "days": int(days or 0)})
        return self._req("GET", "/v1/sessions/search?" + qs)

    def memory_graph(self, query="", limit=20):
        """只读记忆关系图：给 query 查 1-hop，留空返回快照。"""
        from urllib.parse import urlencode
        qs = urlencode({"q": str(query or ""), "limit": int(limit or 20)})
        return self._req("GET", "/v1/memory/graph?" + qs)

    def history(self, name=None):
        # [P2-15] 先用调用方显式给的会话名，其次用本客户端切换过的会话，
        # 最后才问服务端 current —— 服务端 current 是全局的，多客户端共用一个
        # 后端时会取到别人正在看的会话，TUI /history 就会串会话。
        if not name:
            name = str(getattr(self, "session", "") or "")
        if not name:
            # 服务端没有 "/_current/history" 的解析；不带名字时先问 status 拿
            # 当前会话名，否则会请求这个字面量会话名并拿到 0 条（TUI /history 空）。
            try:
                name = str(self.status().get("session") or "")
            except Exception:                                # noqa: BLE001
                name = ""
        path = "/v1/sessions"
        if name:
            path += "/%s/history" % name
        else:
            path += "/_current/history"
        return self._req("GET", path)

    def new_session(self, name):
        r = self._req("POST", "/v1/sessions/create", {"name": name})
        if not (isinstance(r, dict) and r.get("error")):
            self.session = str(name or "")
        return r

    def switch_session(self, name, workspace=None):
        payload = {"name": name}
        if workspace:
            payload["workspace"] = workspace
        r = self._req("POST", "/v1/sessions/switch", payload)
        if not (isinstance(r, dict) and r.get("error")):
            self.session = str(name or "")
        return r

    def sessions_of(self, workspace=""):
        """某个工作区下的会话清单（POST /v1/sessions/list）。"""
        return self._req("POST", "/v1/sessions/list",
                         {"workspace": workspace or ""})

    def delete_session(self, name):
        r = self._req("POST", "/v1/sessions/delete", {"name": name})
        if (not (isinstance(r, dict) and r.get("error"))
                and str(getattr(self, "session", "") or "") == str(name or "")):
            self.session = ""
        return r

    def rename_session(self, old, new):
        r = self._req("POST", "/v1/sessions/rename",
                      {"old": old, "new": new})
        if (not (isinstance(r, dict) and r.get("error"))
                and str(getattr(self, "session", "") or "") == str(old or "")):
            self.session = str(new or "")
        return r

    def compact_session(self, session=None):
        payload = {}
        if session:
            payload["session"] = session
        return self._req("POST", "/v1/sessions/compact", payload)

    def fork_session(self, src, dst, switch=False, at_index=None):
        payload = {"from": src, "to": dst}
        if switch:
            payload["switch"] = True
        if at_index is not None and str(at_index) != "":
            payload["at"] = int(at_index)
        r = self._req("POST", "/v1/sessions/fork", payload)
        if switch and not (isinstance(r, dict) and r.get("error")):
            self.session = str(dst or "")
        return r

    def session_lineage(self, name):
        return self._req("GET", "/v1/sessions/%s/lineage" % name)

    def session_lineage_tree(self):
        return self._req("GET", "/v1/sessions/lineage/tree")

    def undo_session(self, session=None):
        payload = {}
        if session:
            payload["session"] = session
        return self._req("POST", "/v1/sessions/undo", payload)

    def redo_session(self, session=None):
        payload = {}
        if session:
            payload["session"] = session
        return self._req("POST", "/v1/sessions/redo", payload)

    def rewind_session(self, before_user, session=None):
        payload = {"before_user": int(before_user)}
        if session:
            payload["session"] = session
        return self._req("POST", "/v1/sessions/rewind", payload)

    def clear_session(self):
        return self._req("POST", "/v1/sessions/clear")

    # ── 对话 ──
    def chat(self, text, session=None, images=None, goal_auto=False):
        payload = {"text": text}
        if session:
            payload["session"] = session
        if images:
            payload["images"] = list(images)
        # [2026-11-08 产品策略] goal 回合标记：服务端据此启用
        # "非人工判据自动继续、判据命中就暂停"；普通对话不传。
        if goal_auto:
            payload["goal_auto"] = True
        return self._req("POST", "/v1/chat", payload)

    def steer(self, turn_id, text):
        """插入一条用户消息到正在跑的 turn。"""
        return self._req("POST", "/v1/chat/steer",
                         {"turn_id": turn_id, "text": text})

    def answer(self, turn_id, text, ask_id=None, idem=None):
        """回答 ask_user 的提问（选项或自由输入）。

        [P2-10] `ask_id` 精确投递；`idem` 是幂等键（同一逻辑提交重试时复用）。
        响应丢失后的重试靠它拿回 ok，而不是「提问已经结束了」永久悬挂。
        """
        body = {"turn_id": turn_id, "text": text}
        if ask_id:
            body["ask_id"] = str(ask_id)
        if idem:
            body["idem"] = str(idem)
        return self._req("POST", "/v1/chat/answer", body)

    def interrupt(self, turn_id):
        return self._req("POST", "/v1/chat/interrupt", {"turn_id": turn_id})

    def active_turns(self, wait_seconds=None, quiet=False):
        if wait_seconds is None:
            return self._req_quiet("GET", "/v1/turns/active", quiet=quiet)
        return self._req_quiet("GET", "/v1/turns/active",
                               wait_seconds=int(wait_seconds), quiet=quiet)

    def stream(self, turn_id, timeout=600, poll_interval=0.2,
               on_idle=None):
        """轮询 /v1/chat/poll。on_idle 在每次 sleep 前被调用，
        用来刷新 spinner。"""
        import time
        since = 0
        t0 = time.time()
        while time.time() - t0 < timeout:
            r = self._req_quiet("GET",
                                f"/v1/chat/poll/{turn_id}?since={since}",
                                timeout=30, quiet=True)
            if not isinstance(r, dict):
                yield "error", {"error": f"后端返回异常内容：{str(r)[:120]}"}
                return
            if "error" in r and not r.get("events"):
                yield "error", {"error": r["error"]}
                return
            # [2026-10-05 修「插话有延迟/按了没反应」]
            # 原来 on_idle 只在**本轮事件全部 yield 完**之后的 sleep 分片里调。
            # 而一次 poll 可能带回成百上千个 delta（长 thinking 就是这样），
            # 渲染它们要好几秒 —— 这段时间 on_idle 一次都不跑，用户回车后的
            # 插话就一直躺在队列里没人取，表现为「按了发送没反应，过一会儿
            # 才冒出来」。
            # 现在：每渲染 8 个事件就抽空调一次 on_idle，让它有机会读输入、
            # 刷状态行。开销可忽略（on_idle 内部只在有整行时才干活）。
            _n_ev = 0
            for ev in (r.get("events") or []):
                if not isinstance(ev, dict):
                    continue
                yield ev.get("event") or "unknown", ev.get("data")
                _n_ev += 1
                if on_idle and _n_ev % 8 == 0:
                    try:
                        on_idle()
                    except Exception as _e:
                        from ..quiet import note as _qnote
                        _qnote(_e, "client/api:on_idle_midstream")
            since = r.get("seq", since)
            if r.get("done"):
                return
            # 空闲时：分片 sleep，每片让主线程打印一次 spinner
            slices = max(1, int(poll_interval / 0.1))
            for _ in range(slices):
                if on_idle:
                    try:
                        on_idle()
                    except Exception as _e:
                        from ..quiet import note as _qnote
                        _qnote(_e, "client/api:180")
                time.sleep(0.1)

    # ── 流式（SSE 传输层）──
    def stream_events(self, turn_id, since=0, timeout=600):
        """消费服务端 SSE（`GET /v1/chat/stream/<turn_id>`），产出 `(event, data)`。

        [2026-10-25 · P2] 服务端 2026-10-01 就加了回合 SSE 端点
        （`server/app.py:_sse_turn` → `routes_chat.stream_sse`），但客户端一直
        只走轮询。这里补一条与 transport 对接的读法，**产出结构与 `stream()`
        完全一致**（`(event, data)` 二元组、失败产出 `("error", {...})`），
        所以调用方可以按需切换，不必改渲染层。

        与 `stream()` 的分工：
          * `stream()` 仍是默认路径（TUI 依赖 `on_idle` 分片刷 spinner，且
            `/v1/chat/poll` 的 `seq`/`done` 语义是回合生命周期的旧契约，不动）；
          * `stream_events()` 是服务端主动推送，省掉 0.2 秒级轮询与空转。
        断线不自动重连：SSE 的断点续传靠 `since`，由调用方按业务决定。
        """
        path = "/v1/chat/stream/%s" % turn_id
        if since:
            path += "?since=%d" % int(since)
        headers = {"Accept": "text/event-stream"}
        _tok = _client_token()
        if _tok:
            headers["X-XLLY-Token"] = _tok
        try:
            for event, data in _transport.stream_sse(
                    self.base + path, headers=headers, timeout=timeout,
                    insecure_tls=self.insecure_tls):
                yield event or "message", data
        except _transport.TransportError as e:
            yield "error", {"error": _transport.friendly_net_error(e)}

    # ── 逐帧流式（SSE 优先，轮询兜底）──
    def stream_live(self, turn_id, timeout=600, poll_interval=0.2, on_idle=None,
                    prefer_sse=None):
        """边生成边上屏的流式入口：**SSE 逐帧优先，失败自动退回轮询**。

        为什么需要它
        ------------
        轮询（`stream()`）每 `poll_interval` 秒拉一次，一次可能带回成百上千个
        delta —— 用户看到的是「先憋住，然后一大块唰地砸出来」，长回复尤其明显。
        服务端 `GET /v1/chat/stream/<turn_id>` 是 **0.1s 粒度**逐帧推的，所以
        走 SSE 才能做到逐 token 上屏。

        为什么不直接把 `stream()` 改成 SSE
        ----------------------------------
        `on_idle` 的语义是「趁等待时空转一下让主线程刷 spinner / 读插话」。
        SSE 读是阻塞的，直接换过去会让 spinner 停摆、插话失灵。这里用
        **后台线程 + 队列**：主循环每 0.1s 醒一次调 `on_idle`，与轮询版行为一致。

        回退规则（关键是**不重复**）
        -------------------------
        * 一条事件都没收到就失败（老服务端不认这个端点 / 代理拦了流）→ 退回
          `stream()` 轮询，用户无感；
        * 已经上过屏再断 → 直接报错返回，**不重放**（重放会让同一段文本出现两遍）。

        开关：`XLLY_STREAM_SSE=0` 强制走轮询（跨版本对比 / 排障用）。
        """
        import os
        import queue
        import threading
        import time

        if prefer_sse is None:
            prefer_sse = os.environ.get("XLLY_STREAM_SSE", "1").strip() not in (
                "", "0", "false", "False", "no", "off")
        if not prefer_sse:
            yield from self.stream(turn_id, timeout=timeout,
                                   poll_interval=poll_interval, on_idle=on_idle)
            return

        q: "queue.Queue" = queue.Queue()
        t0 = time.time()

        def _pump():
            try:
                for ev, data in self.stream_events(turn_id, timeout=timeout):
                    q.put((ev or "message", data))
            except Exception as e:                      # noqa: BLE001
                q.put(("__xlly_sse_error__", e))
            finally:
                q.put(("__xlly_sse_end__", None))

        th = threading.Thread(target=_pump, name="xlly-sse", daemon=True)
        th.start()

        got_any = False
        fallback = False
        try:
            while time.time() - t0 < timeout:
                try:
                    item = q.get(timeout=0.1)
                except queue.Empty:
                    if on_idle:
                        try:
                            on_idle()
                        except Exception as _e:      # noqa: BLE001
                            from ..quiet import note as _qnote
                            _qnote(_e, "client/api:stream_live:idle")
                    continue
                ev, data = item
                if ev == "__xlly_sse_end__":
                    break
                if ev == "__xlly_sse_error__":
                    if not got_any:
                        fallback = True          # 一条都没出 → 退回轮询
                        break
                    yield "error", {"error": str(data)}
                    return
                # 一条数据都还没出就报错（404 / 代理拦流 / 服务端不认该回合）
                # → 交给轮询去判断真假错误，避免这里把可用的老服务端判死。
                if not got_any and ev == "error":
                    fallback = True
                    break
                got_any = True
                yield ev, data
                if on_idle:
                    try:
                        on_idle()
                    except Exception as _e:      # noqa: BLE001
                        from ..quiet import note as _qnote
                        _qnote(_e, "client/api:stream_live:event")
        finally:
            # 不 join：SSE 线程是 daemon，服务端回合结束后自然退出；
            # 阻塞 join 会把「用户已看到最后一段，但连接还没断」拖成卡顿。
            pass

        if fallback and not got_any:
            left = max(1.0, timeout - (time.time() - t0))
            yield from self.stream(turn_id, timeout=left,
                                   poll_interval=poll_interval, on_idle=on_idle)


    # ── Web ──
    def web_system(self):
        return self._req("GET", "/v1/web/system")

    def web_config(self):
        return self._req("GET", "/v1/web/config")

    def web_config_set(self, updates):
        return self._req("POST", "/v1/web/config/set", {"updates": updates})

    def web_presets(self):
        return self._req("GET", "/v1/web/presets")

    def web_presets_apply(self, name):
        return self._req("POST", "/v1/web/presets/apply", {"name": name})

    def web_tools_status(self):
        return self._req("GET", "/v1/web/tools/status")

    def web_tools_unlock_all(self):
        return self._req("POST", "/v1/web/tools/unlock_all", {})

    def web_tools_lock_all(self):
        return self._req("POST", "/v1/web/tools/lock_all", {})

    def web_upload_image(self, b64data, name="image.jpg"):
        return self._req("POST", "/v1/web/upload",
                         {"data": b64data, "name": name})

    def web_uploads(self):
        return self._req("GET", "/v1/web/uploads")

    # ── 队列 ──
    def queue(self, status=None, quiet=False):
        path = "/v1/queue"
        if status:
            path += f"?status={status}"
        return self._req_quiet("GET", path, quiet=quiet)

    def queue_add(self, task, priority=0):
        return self._req("POST", "/v1/queue/add",
                         {"task": task, "priority": priority})

    def tasks(self, quiet=False):
        """会话待办清单（GET /v1/tasks -> {tasks, summary, session}）。

        [2026-10-20] 之前只有 wui 自己拼 `_req`，行式 CLI 的 `/tasks` 在 HELP 里躺了
        很久但没有任何实现（敲下去只会得到「未知命令」）。

        [2026-10-22] quiet 透传：全屏 TUI 定时刷新用 quiet=True。
        """
        return self._req_quiet("GET", "/v1/tasks", quiet=quiet)

    # ── 后台任务（storage/jobs，区别于 agent 队列）──
    def jobs(self):
        """运行中的后台进程（GET /v1/jobs -> {jobs, count}）。"""
        return self._req("GET", "/v1/jobs")

    def job_tail(self, job_id, lines=40):
        """某个后台任务的输出尾部（GET /v1/jobs/<id>/tail）。"""
        from urllib.parse import quote
        jid = quote(str(job_id or ""), safe="")
        return self._req("GET", "/v1/jobs/%s/tail?lines=%d"
                         % (jid, max(1, int(lines or 40))))

    def job_kill(self, job_id):
        """终止后台任务（POST /v1/jobs/kill）；按服务端真实结果返回。"""
        return self._req("POST", "/v1/jobs/kill", {"job_id": str(job_id or "")})

    # ── 改动审查（只读 git diff）──
    def git_diff(self, file=None):
        """改动文件清单 / 单文件 unified diff（GET /v1/git/diff[?file=]）。

        [2026-10-27 G1] 服务端是**只读**路由：只跑 git status/diff。
        `file` 是仓库内相对路径；拒绝恢复由 TUI 走每轮快照，不经过这里。
        """
        from urllib.parse import quote
        path = "/v1/git/diff"
        if file:
            path += "?file=" + quote(str(file).replace("\\", "/"), safe="")
        return self._req("GET", path)

    # ── 记忆 / RAG ──
    def lessons(self):
        return self._req("GET", "/v1/memory/lessons")

    def workspace_preview(self, path):
        """只读预览工作区文件（DSH 右侧预览面板用）。"""
        from urllib.parse import quote as _q
        return self._req("GET", "/v1/workspaces/preview?path=%s" % _q(path))

    def skills(self):
        return self._req("GET", "/v1/memory/skills")

    def skills_stats(self):
        return self._req("GET", "/v1/skills/stats")

    def episodes(self):
        return self._req("GET", "/v1/memory/episodes")

    def rag_docs(self):
        return self._req("GET", "/v1/rag/docs")

    def rag_search(self, query, top_k=5):
        return self._req("POST", "/v1/rag/search",
                         {"query": query, "top_k": top_k})

    def self_panel(self):
        return self._req("GET", "/v1/self")

    # ── 事件 ──
    def events_recent(self):
        return self._req("GET", "/v1/events/recent")

    def publish_event(self, kind, data=None):
        return self._req("POST", "/v1/events/publish",
                         {"kind": kind, "data": data or {}})

    # ── 主动提醒出件箱（2026-11-03 主动闸门接渠道）──
    def proactive_outbox(self, limit=20):
        """最近 N 条主动提醒（过闸门后落盘的 outbox，跨界面可查）。"""
        from urllib.parse import urlencode
        qs = urlencode({"limit": max(1, min(200, int(limit or 20)))})
        return self._req("GET", "/v1/proactive/outbox?" + qs)

    def proactive_clear(self):
        """清空主动提醒出件箱（用户显式操作）。"""
        return self._req("POST", "/v1/proactive/clear", {})

    def proactive_stats(self):
        """主动链路统计：近 7 天投递量 / 闸门配额 / webhook 是否配置。"""
        return self._req("GET", "/v1/proactive/stats")

    # ── 评测（2026-11-03 评测驱动）──
    def eval_last(self):
        """最近一次 `xlly eval all` 报告 + 两份基线（没跑过 ok=False）。"""
        return self._req("GET", "/v1/eval/last")

    def eval_run(self, update_baseline=False):
        """从界面触发一次离线评测（服务端单飞；忙时 ok=False,busy=True）。"""
        return self._req("POST", "/v1/eval/run",
                         {"update_baseline": bool(update_baseline)})

    # ── 记忆卫生（2026-11-03）──
    def memory_audit(self, limit=10):
        """记忆库只读审计：重复 key / 层级可疑 / 长期未更新。"""
        from urllib.parse import urlencode
        qs = urlencode({"limit": max(1, min(50, int(limit or 10)))})
        return self._req("GET", "/v1/memory/audit?" + qs)

    # ── 模型目录（TUI F2 / 模型菜单）──
    def models(self):
        """模型目录（内置 + 联网快照 + 自定义）。"""
        return self._req("GET", "/v1/models")

    # ── 模式引擎（goal / team / plan）──
    def mode_start(self, kind, text="", timeout=20):
        return self._req("POST", "/v1/mode/" + str(kind),
                         {"text": str(text or "")}, timeout=timeout)

    def mode_stop(self, jid="", timeout=15):
        return self._req("POST", "/v1/mode/stop", {"jid": str(jid or "")},
                         timeout=timeout)

    def mode_resume(self, timeout=20):
        return self._req("POST", "/v1/mode/resume", {}, timeout=timeout)

    def mode_status(self, timeout=8):
        return self._req("GET", "/v1/mode/status", timeout=timeout)

    def mode_job(self, jid, offset=0, timeout=8):
        return self._req("GET", "/v1/mode/job?jid=%s&offset=%d"
                         % (jid, int(offset or 0)), timeout=timeout)

    def plan_pending(self, timeout=6, quiet=False):
        return self._req_quiet("GET", "/v1/plan/pending", timeout=timeout,
                               quiet=quiet)

    # ── 工作区 ──
    def workspaces(self, timeout=8):
        return self._req("GET", "/v1/workspaces", timeout=timeout)

    def workspace_switch(self, name, timeout=10):
        return self._req("POST", "/v1/workspaces/switch",
                         {"name": name}, timeout=timeout)

    def workspace_browse(self, path, timeout=8):
        return self._req("POST", "/v1/workspaces/browse",
                         {"path": path}, timeout=timeout)

    def workspace_create(self, payload, timeout=10):
        return self._req("POST", "/v1/workspaces/create",
                         payload, timeout=timeout)

    def workspace_set_cwd(self, cwd, timeout=10):
        return self._req("POST", "/v1/workspaces/set_cwd",
                         {"cwd": cwd}, timeout=timeout)

    def workspace_delete(self, name, timeout=10):
        return self._req("POST", "/v1/workspaces/delete",
                         {"name": name}, timeout=timeout)

    def workspace_purge_empty(self, dry_run=False, timeout=30):
        """删掉所有空工作区（无会话无记忆）。dry_run=True 只预览。"""
        return self._req("POST", "/v1/workspaces/purge_empty",
                         {"dry_run": bool(dry_run)}, timeout=timeout)

    def workspace_memory(self, workspace, timeout=10):
        return self._req("POST", "/v1/workspaces/memory",
                         {"workspace": workspace}, timeout=timeout)

    # ── 设备互联 ──
    def agents_roster(self, timeout=6, quiet=False):
        return self._req_quiet("GET", "/v1/agents/lang/roster",
                               timeout=timeout, quiet=quiet)

    # ── 活动流 / 提问 ──
    def activity(self, since=0, timeout=6, quiet=False):
        return self._req_quiet("GET",
                               "/v1/activity?since=%d" % int(since or 0),
                               timeout=timeout, quiet=quiet)

    def chat_ask_pending(self):
        """重连后恢复「服务端还在等回答」的提问（路由是 POST /v1/chat/ask）。"""
        return self._req("POST", "/v1/chat/ask", {})

    def config_reload(self):
        """让服务端重新读盘上的 config.toml。"""
        return self._req("POST", "/v1/web/config/reload")

    # ── 日志 / 体检 / 保险库（CLI 斜杠命令用）──
    def logs(self, level=None):
        path = "/v1/logs"
        if level:
            path += "?level=" + str(level).upper()
        return self._req("GET", path)

    def logs_stats(self):
        return self._req("GET", "/v1/logs/stats")

    def logs_set_level(self, level):
        return self._req("POST", "/v1/logs/level",
                         {"level": str(level).upper()})

    def logs_clear(self):
        return self._req("POST", "/v1/logs/clear", {})

    def health_report(self):
        """环境体检（GET /v1/health；注意与 `health()` 的 /health 探活不同）。"""
        return self._req("GET", "/v1/health")

    def health_fix(self):
        return self._req("POST", "/v1/health/fix", {})

    def vault_status(self):
        return self._req("GET", "/v1/vault/status")

    def vault_unlock(self, password):
        return self._req("POST", "/v1/vault/unlock", {"password": password})

    def vault_save(self, password):
        return self._req("POST", "/v1/vault/save", {"password": password})


def is_server_running(base_url="http://127.0.0.1:8765"):
    c = XllyClient(base_url)
    try:
        r = c.health(retries=0)      # 快速探测：不通立即返回，不做退避重试
        return r.get("ok") is True
    except Exception:
        return False

def stream_of(client):
    """取「逐帧流式」入口：新版有 `stream_live`，老实现/测试替身只有 `stream`。

    为什么要有这个函数：`stream_live` 是 2026-10-25 新加的（SSE 逐帧），但
    测试里的 FakeClient、以及任何外部注入的客户端只实现了 `stream`。直接调
    `stream_live` 会 AttributeError，表现为「事件流中断、这一轮没有正文」。
    统一在这里降级，别让每个调用点各自写 getattr。
    """
    fn = getattr(client, "stream_live", None)
    return fn if callable(fn) else client.stream
