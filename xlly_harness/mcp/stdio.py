
import json
import os
import subprocess
import threading
import queue
from .. import logger


class MCPStdioClient:
    def __init__(self, name, command, args=None, env=None):
        self.name = name
        self.command = command
        self.args = list(args or [])
        self.env = {**os.environ, **(env or {})}
        self.proc = None
        self._id = 0
        self._pending = {}
        self._lock = threading.Lock()
        self._reader_thread = None
        self._dead = False
        self._restart_lock = threading.Lock()
        self._write_lock = threading.Lock()
        self.server_requests = 0
        self.server_info = {}
        self.tools = []

    def start(self):
        try:
            self.proc = subprocess.Popen(
                [self.command] + self.args,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, env=self.env,
                text=True, bufsize=1, start_new_session=True,
                encoding="utf-8", errors="replace",
            )
        except Exception as e:
            raise RuntimeError(f"启动 MCP 服务器 [{self.name}] 失败：{e}")
        self._reader_thread = threading.Thread(
            target=self._reader, daemon=True, name=f"mcp-{self.name}")
        self._reader_thread.start()

        init = self.call("initialize", {
            "protocolVersion": "2024-11-05",
            # [2026-11-03] 声明 roots：外部 server 可以问"工作目录有哪些"；
            # sampling 暂不声明（不代跑宿主模型，见 _answer_server_request）
            "capabilities": {"roots": {"listChanged": False}},
            "clientInfo": {"name": "xlly", "version": "15.0.0"},
        }, timeout=15)
        self.server_info = (init or {}).get("serverInfo", {}) or {}
        # [2026-11-03] resources 能力：声明了才注册 mcp_*_resources 工具
        self.capabilities = (init or {}).get("capabilities", {}) or {}

        self.notify("notifications/initialized", {})

        try:
            r = self.call("tools/list", {}, timeout=10)
            self.tools = (r or {}).get("tools", []) or []
        except Exception as e:
            logger.log(f"MCP {self.name} tools/list 失败：{e}")
            self.tools = []

        return self

    def _reader(self):
        try:
            for line in self.proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                # [2026-11-03] server->client 请求（roots/list、ping、sampling…）：
                # 必须应答，否则 server 会一直等、表现为工具调用卡死。
                if isinstance(msg, dict) and msg.get("method") \
                        and msg.get("id") is not None:
                    self._answer_server_request(msg)
                    continue
                if isinstance(msg, dict) and msg.get("method"):
                    continue            # 通知：当前不需要消费
                mid = msg.get("id")
                with self._lock:
                    q = self._pending.get(mid)
                if q:
                    q.put(msg)
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "mcp/stdio:70")
        finally:
            # 连接结束（EOF / 进程死亡 / 读异常）：唤醒所有等待者，别让调用方干等超时。
            self._mark_dead()

    def _write_msg(self, payload):
        data = json.dumps(payload, ensure_ascii=False) + "\n"
        with self._write_lock:
            self.proc.stdin.write(data)
            self.proc.stdin.flush()

    def _reply(self, mid, result=None, error=None):
        payload = {"jsonrpc": "2.0", "id": mid}
        if error is not None:
            payload["error"] = error
        else:
            payload["result"] = {} if result is None else result
        try:
            self._write_msg(payload)
        except Exception as _e:                               # noqa: BLE001
            from ..quiet import note as _qnote
            _qnote(_e, "mcp/stdio:_reply")

    def _roots(self):
        """给外部 server 的工作目录列表（file:// URI；只报当前 cwd，不扫盘）。"""
        try:
            cwd = os.path.abspath(os.getcwd())
            uri = "file:///" + cwd.replace("\\", "/").lstrip("/")
            return [{"uri": uri, "name": os.path.basename(cwd) or "cwd"}]
        except Exception:                                    # noqa: BLE001
            return []

    def _answer_server_request(self, msg):
        """回答 server->client 请求；不支持的明确回 JSON-RPC error（不静默挂起）。"""
        self.server_requests += 1
        mid = msg.get("id")
        method = str(msg.get("method") or "")
        try:
            if method == "ping":
                self._reply(mid, {})
            elif method == "roots/list":
                self._reply(mid, {"roots": self._roots()})
            elif method == "sampling/createMessage":
                self._reply(mid, error={
                    "code": -32601,
                    "message": "xlly 客户端未启用 sampling（不代跑宿主模型）",
                })
            else:
                self._reply(mid, error={
                    "code": -32601,
                    "message": "客户端不支持该方法：%s" % method,
                })
        except Exception as e:                               # noqa: BLE001
            self._reply(mid, error={"code": -32603, "message": str(e)[:200]})

    def _mark_dead(self):
        with self._lock:
            if self._dead:
                return
            self._dead = True
            pend = list(self._pending.values())
            self._pending.clear()
        for q in pend:
            try:
                q.put({"__dead__": True})
            except Exception:
                pass

    def _next_id(self):
        with self._lock:
            self._id += 1
            return self._id

    def call(self, method, params, timeout=30):
        if self._dead:
            raise RuntimeError(f"MCP 连接已断开（server={self.name}）")
        mid = self._next_id()
        q = queue.Queue()
        with self._lock:
            self._pending[mid] = q
        payload = {"jsonrpc": "2.0", "id": mid, "method": method, "params": params}
        try:
            self._write_msg(payload)
        except Exception as e:
            with self._lock:
                self._pending.pop(mid, None)
            raise RuntimeError(f"发送失败：{e}")
        try:
            msg = q.get(timeout=timeout)
        except queue.Empty:
            with self._lock:
                self._pending.pop(mid, None)
            raise TimeoutError(f"{method} 超时（{timeout}s）")
        if msg.get("__dead__"):
            raise RuntimeError(f"MCP 连接已断开（server={self.name}）")
        if "error" in msg:
            raise RuntimeError(f"MCP 错误：{msg['error']}")
        return msg.get("result")

    def notify(self, method, params):
        payload = {"jsonrpc": "2.0", "method": method, "params": params}
        try:
            self._write_msg(payload)
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "mcp/stdio:106")

    def call_tool(self, name, args, timeout=60):
        return self.call("tools/call", {"name": name, "arguments": args},
                         timeout=timeout)

    def list_resources(self, timeout=10):
        r = self.call("resources/list", {}, timeout=timeout)
        return (r or {}).get("resources") or []

    def read_resource(self, uri, timeout=30):
        return self.call("resources/read", {"uri": uri}, timeout=timeout)

    def list_prompts(self, timeout=10):
        r = self.call("prompts/list", {}, timeout=timeout)
        return (r or {}).get("prompts") or []

    def get_prompt(self, name, arguments=None, timeout=30):
        return self.call("prompts/get",
                         {"name": name, "arguments": arguments or {}},
                         timeout=timeout)

    def stop(self):
        if not self.proc:
            return
        self._mark_dead()
        try:
            self.proc.terminate()
            self.proc.wait(timeout=3)
        except Exception:
            try:
                self.proc.kill()
            except Exception as _e:
                from ..quiet import note as _qnote
                _qnote(_e, "mcp/stdio:122")

    def restart(self):
        """断连后原地重启：清旧进程/等待队列，重新握手 + tools/list。

        边界（务必知道）：stdio 模式下 server 内部状态会丢失（它自己的会话/
        缓存），重连只能恢复"工具可用"，不能恢复状态。只由调用方显式触发，
        本方法不做自动循环重试。
        """
        with self._restart_lock:
            self.stop()
            self._dead = False
            self._pending = {}
            self._id = 0
            self.tools = []
            self.server_info = {}
            return self.start()
