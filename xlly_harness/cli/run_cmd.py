# -*- coding: utf-8 -*-
"""`xlly run` / `xlly sessions`：把 agent 从「只能人用」变成「能被调用」。

[2026-10-20 新增 · 命令面第一批] 为什么是这两个命令
-----------------------------------------------------
`repl` 的交互面已经很厚（60+ 斜杠命令），但命令面几乎是空的：

* 主入口 `cli/repl.py:main()` 明写「不接受命令行选项」，只能进界面；
* `xlly-send`（`daemon.py:cli_send`）是唯一能脚本化的入口，但只等于
  「发一条消息 + 打印正文」：挑不了会话、给不了结构化输出、也不管回合
  结束状态（脚本无法按退出码判断成败）；
* 会话切换：交互层有 /resume、/switch；命令行有 `xlly switch <名字>`。

本模块补的是一条**可被脚本依赖的契约**，而不是多一个斜杠命令：

  xlly run -p "…"                 非交互跑一轮，正文流式到 stdout
  xlly run --json  -p "…"         结束时输出一个 JSON（ok/status/text/usage…）
  xlly run --jsonl -p "…"         一行一个事件（turn/step/thinking/tool/content/end）
  xlly run --resume last -p "…"   续接最近会话（--resume NAME 指定已有会话）
  xlly run --session NAME -p "…"  指定会话；不存在则新建
  git diff | xlly run --json "review"   提示词缺省时从标准输入读

退出码契约（脚本可依赖、文档写死）：
  0    成功：回合以 ok 结束，且没有 error 事件
  2    用法错误：参数互斥 / 提示词为空 / 指定的会话不存在
  3    后端不可用：没跑、拉不起来、连不上
  4    任务失败：error 事件、end 状态非 ok（max_steps/error/…）、超时没等到 end
  130  用户中断：Ctrl+C（先请后端中断该回合，再退出）

为什么不直接改 `xlly-send`：它是**投递**语义（发完就走、可 --no-wait），
已有脚本按它的行为在用；新命令是**执行**语义（等回合结束、带退出码）。
两者并存，互不改变默认行为。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time

# ── 退出码：对外契约，改这里等于改接口 ──────────────────────────
EXIT_OK = 0
EXIT_USAGE = 2
EXIT_BACKEND = 3
EXIT_TASK = 4
EXIT_INTERRUPTED = 130

#: 测试/嵌入式调用可替换：`factory(spawn=bool, log=callable) -> (client, alive)`。
#: 生产路径为 None，走 `cli/session.connect`（地址派生/自动拉起/重连都在那）。
CLIENT_FACTORY = None


# ══════════════════════════════════════════════════════
# 连接与会话
# ══════════════════════════════════════════════════════
def _connect(spawn=True, log=None):
    """返回 (client, alive)。生产走 cli/session，测试走 CLIENT_FACTORY。"""
    if CLIENT_FACTORY is not None:
        return CLIENT_FACTORY(spawn=spawn, log=log)
    from .session import connect
    return connect(spawn=spawn, log=log)


def _sessions_snapshot(client):
    """读会话清单，返回 (snapshot, 错误说明)。

    snapshot = {"workspace","current","names":[...],"items":[{"name","msgs"}]}
    形状来自服务端 `routes_workspaces.list_sessions_api()`（HTTP GET /v1/sessions）。
    """
    try:
        r = client.sessions()
    except Exception as e:                                       # noqa: BLE001
        return None, "读取会话失败：%s" % e
    if not isinstance(r, dict):
        return None, "会话接口返回异常（%s），后端版本可能不匹配" % type(r).__name__
    if r.get("error"):
        return None, "读取会话失败：%s" % r.get("error")
    items = []
    for it in (r.get("sessions") or []):
        if isinstance(it, dict) and it.get("name"):
            try:
                msgs = int(it.get("msgs") or 0)
            except (TypeError, ValueError):
                msgs = 0
            try:
                updated = float(it.get("updated") or 0)
            except (TypeError, ValueError):
                updated = 0.0
            items.append({"name": str(it["name"]), "msgs": msgs,
                          "updated": updated,
                          "title": str(it.get("title") or it["name"]),
                          # [2026-11-03 会话搜索] 最近一句用户话，列表可按内容筛
                          "preview": str(it.get("preview") or "")})
        elif isinstance(it, str):
            items.append({"name": it, "msgs": 0, "updated": 0.0,
                          "title": it, "preview": ""})
    return {"workspace": str(r.get("workspace") or ""),
            "current": str(r.get("current") or ""),
            "names": [it["name"] for it in items],
            "items": items}, ""


def _resolve_session(client, ns, say, snap=None):
    """把 `--session` / `--resume` 解析成一个真实会话名。

    返回 (session, exit_code, message)：
      · session=None 且 code=None —— 不指定，交给后端当前会话；
      · code 非 None —— 失败，调用方按该退出码结束。

    `--session` 不存在时**新建**（用户刚起的名字，建它是预期）；
    `--resume` 不存在时**报错**（"续接"只能是已有会话，不能悄悄起新的）。
    """
    if ns.session and ns.resume is not None:
        return None, EXIT_USAGE, "--session 与 --resume 只能二选一"
    if not ns.session and ns.resume is None:
        return None, None, ""
    if snap is None:
        snap, why = _sessions_snapshot(client)
        if snap is None:
            return None, EXIT_BACKEND, why
    if ns.session:
        if ns.session in snap["names"]:
            return ns.session, None, ""
        try:
            r = client.new_session(ns.session)
        except Exception as e:                                   # noqa: BLE001
            return None, EXIT_TASK, "新建会话失败：%s" % e
        if not isinstance(r, dict) or r.get("error"):
            detail = r.get("error") if isinstance(r, dict) else r
            return None, EXIT_TASK, "新建会话失败：%s" % detail
        actual = str(r.get("session") or ns.session)
        say("[..] 新建会话 %s" % actual)
        return actual, None, ""
    want = ns.resume
    if want == "last":
        cur = snap["current"] or (snap["names"][0] if snap["names"] else "")
        if not cur:
            return None, EXIT_USAGE, "无法确定最近会话（后端没有当前会话）"
        say("[..] 续接最近会话 %s" % cur)
        return cur, None, ""
    if want in snap["names"]:
        say("[..] 续接会话 %s" % want)
        return want, None, ""
    return None, EXIT_USAGE, "会话 %s 不存在；先用 xlly sessions 看现有会话" % want


# ══════════════════════════════════════════════════════
# 小工具
# ══════════════════════════════════════════════════════
def _brief(obj, limit=120):
    """事件字段压成一行短文本（verbose/错误提示用），不改变内容语义。"""
    if isinstance(obj, str):
        s = obj
    else:
        try:
            s = json.dumps(obj, ensure_ascii=False, default=str)
        except Exception:                                        # noqa: BLE001
            s = str(obj)
    s = s.replace("\r", " ").replace("\n", " ").strip()
    return s if len(s) <= limit else s[:limit] + "…"


def _read_stdin():
    """非 TTY 时读标准输入；TTY（人在终端）返回空 —— 不阻塞等输入。"""
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return ""
    except Exception:                                            # noqa: BLE001
        return ""
    try:
        return sys.stdin.read()
    except Exception:                                            # noqa: BLE001
        return ""


def _read_prompt(ns):
    """提示词来源优先级：-p > 位置参数 > 标准输入（管道）。"""
    parts = []
    if ns.prompt:
        parts.append(str(ns.prompt))
    for p in (ns.text or []):
        parts.append(str(p))
    text = " ".join(p.strip() for p in parts if p and p.strip())
    if text:
        return text
    return _read_stdin().strip()


def _verbose_line(err, ev, data):
    """-v：把过程事件以纯文本打到 stderr，stdout 只留正文/JSON。"""
    if ev in ("thinking", "reasoning"):
        t = _brief(data.get("text"), 160)
        if t:
            err.write("[thinking] %s\n" % t)
    elif ev == "tool_call":
        err.write("[tool] %s %s\n" % (data.get("name", "?"),
                                      _brief(data.get("args"))))
    elif ev == "tool_result":
        err.write("[tool_result] %s %s\n"
                  % (data.get("name", "?"), "ok" if data.get("ok") else "fail"))
    elif ev in ("note", "warning", "compact", "budget", "step",
                "tools_planned", "usage", "hotload"):
        err.write("[%s] %s\n" % (ev, _brief(data)))
    err.flush()


_STATUS_RE = re.compile(r"^(\s*)(\[!!\]|\[\.\.\]|\[ok\])")


class _ColorStream:
    """stderr 是终端时，把行首 [!!]/[..]/[ok] 状态前缀按角色上色。

    只在最外层包一次，所有 err.write 的提示都自动统一；管道/文件保持零 ANSI。
    其余属性透传给底层流（测试的 StringIO/自定义 TTY 还能 getvalue）。
    """

    def __init__(self, stream):
        self.stream = stream

    def write(self, s):
        try:
            def _paint(m):
                from . import ui_spec as U
                role = {"[!!]": "error", "[..]": "text.dim",
                        "[ok]": "ok"}.get(m.group(2), "text")
                return m.group(1) + U.paint(m.group(2), role)
            s = _STATUS_RE.sub(_paint, str(s))
        except Exception:
            pass
        return self.stream.write(s)

    def flush(self):
        return self.stream.flush()

    def isatty(self):
        try:
            return bool(self.stream.isatty())
        except Exception:
            return True

    def __getattr__(self, name):
        return getattr(self.stream, name)


def _maybe_color_stream(stream):
    try:
        if not bool(getattr(stream, "isatty", lambda: False)()):
            return stream
    except Exception:
        return stream
    return _ColorStream(stream)


def _c(text, role, stream):
    """按输出流能力上色：非 TTY / 无色档原样返回，不给脚本塞 ANSI。"""
    try:
        if not bool(getattr(stream, "isatty", lambda: False)()):
            return text
        from . import ui_spec as U
        return U.paint(text, role)
    except Exception:
        return text


def _fmt_tokens(usage):
    if not isinstance(usage, dict):
        return ""
    total = usage.get("total_tokens", usage.get("total"))
    try:
        total = int(total)
    except (TypeError, ValueError):
        return ""
    if total >= 1000:
        return "%.1fk tok" % (total / 1000.0)
    return "%d tok" % total


def _write_summary(err, rc, status, elapsed_ms, n_events, usage, session,
                   errors, model=""):
    """回合摘要：一行灰调，只在 TTY 下打；不污染 stdout。"""
    try:
        if not bool(getattr(err, "isatty", lambda: False)()):
            return
        from . import ui_spec as U
        ok = rc == 0
        bits = [U.paint("回合完成" if ok else "回合失败",
                        "ok" if ok else "error")]
        bits.append(U.paint("%.1fs" % (max(0, elapsed_ms) / 1000.0),
                            "text.strong"))
        tok = _fmt_tokens(usage)
        if tok:
            bits.append(U.paint(tok, "text.dim"))
        if n_events:
            bits.append(U.paint("%d 事件" % n_events, "text.dim"))
        if model:
            bits.append(U.paint(model, "text.dim"))
        if session:
            bits.append(U.paint("会话 %s" % session, "info"))
        if errors:
            bits.append(U.paint("错误 %d" % len(errors), "warn"))
        line = U.paint(U.glyph("kv"), "text.faint") + " " + U.paint(" · ", "hud.line").join(bits)
        err.write("\n" + line + "\n")
        err.flush()
    except Exception:
        pass


def _exit_code(status, errors, ended, interrupted):
    """把回合结束状态翻译成对外退出码（契约见模块 docstring）。"""
    if interrupted or status == "interrupted":
        return EXIT_INTERRUPTED
    if not ended:
        return EXIT_TASK
    if status == "ok" and not errors:
        return EXIT_OK
    return EXIT_TASK


# ══════════════════════════════════════════════════════
# xlly run
# ══════════════════════════════════════════════════════
def _missing_credentials_reason():
    """没有任何可用模型凭据时返回可执行提示；有凭据/本地模型返回空串。

    [2026-11-10 修·会骗人] 空数据根未配 key 时，`xlly run` 原来直接发请求，
    用户看到的是「网络错误：WinError 10060」——被引向排查网络，而真正原因是
    「还没配 API Key」。这里在前置检查里直接说清楚。

    口径与 `model_keys` 一致（含按模型、按厂商、环境变量三种来源），
    判定本身出错时一律放行：宁可让后端如实报错，也不凭猜测拦人。
    """
    try:
        from ..i18n import t as _t
        from .. import config_loader as _cl, model_keys as _mk
        if os.environ.get("OPENAI_API_KEY"):
            return ""
        cfg = _cl.load() or {}
        pk = str((cfg or {}).get("provider") or "openai")
        if pk == "ollama":
            return ""
        if _mk.configured_ids(cfg) or _mk.provider_has_key(cfg, pk):
            return ""
        provs = cfg.get("providers") or {}
        if isinstance(provs, dict) and any(
                isinstance(d, dict) and d.get("api_key") for d in provs.values()):
            return ""
        return _t("run.no_api_key")
    except Exception:                                        # noqa: BLE001
        return ""


def _no_content_reason(status, errors):
    """收尾「没有正文」的原因：有 error 事件时优先展示它。

    [2026-11-10 修] 原来固定显示 status，后端 end=ok 但事件流里有 error 时
    会出现「本轮没有正文输出（ok）」的自相矛盾文案。
    """
    if errors:
        from ..i18n import t as _t
        return _t("run.no_content_failed",
                  error=str(errors[0]).replace("\n", " ")[:200])
    return status or "没有 end 事件"


def _preflight_block(err):
    """生产路径没有可用凭据时输出提示并返回退出码；否则返回 0。

    注入 CLIENT_FACTORY 的测试/嵌入模式直接放行：假客户端不需要真实凭据。
    """
    if CLIENT_FACTORY is not None:
        return 0
    why = _missing_credentials_reason()
    if not why:
        return 0
    err.write("[!!] %s\n" % why)
    return EXIT_USAGE


def _build_run_parser():
    p = argparse.ArgumentParser(
        prog="xlly run",
        description="非交互执行一轮任务：发起回合、等它跑完、用退出码汇报结果。",
        epilog=("退出码：0 成功 / 2 用法 / 3 后端不可用 / 4 任务失败 / 130 中断。"
                "示例：xlly run -p \"总结今天的改动\"；"
                "git diff | xlly run --json \"review 这个改动\""))
    p.add_argument("text", nargs="*", help="任务内容（省略时从标准输入读）")
    p.add_argument("-p", "--prompt", default="", metavar="TEXT", help="任务内容")
    p.add_argument("--session", default="", metavar="NAME",
                   help="指定会话；不存在则新建")
    p.add_argument("--resume", nargs="?", const="last", default=None, metavar="NAME",
                   help="续接已有会话：不带值=最近会话；带值=指定会话（必须已存在）")
    p.add_argument("--output-format", choices=("text", "json", "jsonl"),
                   default="text",
                   help="输出形态：text=流式正文（默认）/ json=结束时一个 JSON / "
                        "jsonl=一行一个事件")
    p.add_argument("--json", action="store_const", const="json",
                   dest="output_format", help="等价于 --output-format json")
    p.add_argument("--jsonl", action="store_const", const="jsonl",
                   dest="output_format", help="等价于 --output-format jsonl")
    p.add_argument("--timeout", type=float, default=600.0, metavar="SECONDS",
                   help="等待回合结束的最长秒数（默认 600）")
    p.add_argument("-v", "--verbose", action="store_true",
                   help="把思考/工具/提示事件以纯文本打到 stderr")
    p.add_argument("--quiet", action="store_true",
                   help="只输出正文：不打印过程事件与回合摘要")
    p.add_argument("--no-start", action="store_true",
                   help="后端没跑时不自动拉起，直接以退出码 3 结束")
    return p


def cmd_run(argv, out=None, err=None):
    """`xlly run` 入口。返回退出码（不调用 sys.exit，方便测试/嵌入）。"""
    out = out if out is not None else sys.stdout
    err = _maybe_color_stream(err if err is not None else sys.stderr)
    parser = _build_run_parser()
    try:
        ns = parser.parse_args(list(argv or []))
    except SystemExit as e:                                      # --help/参数错
        return int(e.code) if isinstance(e.code, int) else EXIT_USAGE

    prompt = _read_prompt(ns)
    if not prompt:
        err.write('用法：xlly run -p "任务内容"（也可从标准输入传入）\n')
        return EXIT_USAGE

    # [2026-11-10 修] 没有可用凭据时先停下来，别把「没配 key」伪装成网络故障。
    _blocked = _preflight_block(err)
    if _blocked:
        return _blocked

    # [2026-10-20] text 模式在终端里走 CLI v1.1 正文排版（轨道/标题/代码行号）；
    # stdout 是管道时保持逐字节原样，脚本/编辑器拿到的仍是纯正文。
    text_mode, _pretty, _live = _run_modes(ns, out, err)

    def say(msg):
        if text_mode:
            err.write(msg + "\n")
            err.flush()

    client, alive = _connect(spawn=not ns.no_start, log=say)
    if client is None or not alive:
        err.write("[!!] 后端不可用：先运行 xlly-server；"
                  "或去掉 --no-start，让本命令自动拉起\n")
        return EXIT_BACKEND

    # 会话信息：指定了会话/续接 或 要输出 JSON 时才查（省一次 HTTP）
    snap = None
    workspace = ""
    if ns.session or ns.resume is not None or ns.output_format == "json":
        snap, why = _sessions_snapshot(client)
        if snap is None and (ns.session or ns.resume is not None):
            err.write("[!!] %s\n" % why)
            return EXIT_BACKEND
        if snap is not None:
            workspace = snap["workspace"]

    session, code, msg = _resolve_session(client, ns, say, snap=snap)
    if code is not None:
        err.write("[!!] %s\n" % msg)
        return code

    try:
        r = client.chat(prompt, session=session)
    except KeyboardInterrupt:
        err.write("\n[..] 已取消（还没拿到回合）\n")
        return EXIT_INTERRUPTED
    except Exception as e:                                       # noqa: BLE001
        err.write("[!!] 发送失败：%s\n" % e)
        return EXIT_BACKEND
    if not isinstance(r, dict) or r.get("error"):
        detail = r.get("error") if isinstance(r, dict) else r
        err.write("[!!] 发送失败：%s\n" % detail)
        return EXIT_TASK
    turn_id = str(r.get("turn_id") or "")
    session_eff = str(r.get("session") or session or "")
    if not turn_id:
        err.write("[!!] 后端没有返回 turn_id，无法接收事件流\n")
        return EXIT_TASK

    # ── 消费事件流 ──
    _stream = _consume_run_stream(client, turn_id, ns, out, err,
                                  text_mode, _pretty, _live)
    chunks, errors, usage = _stream["chunks"], _stream["errors"], _stream["usage"]
    status, ended, n_events = _stream["status"], _stream["ended"], _stream["n_events"]
    interrupted, model_name = _stream["interrupted"], _stream["model_name"]
    _pretty, started = _stream["pretty"], _stream["started"]

    full = "".join(chunks)
    elapsed_ms = int((time.time() - started) * 1000)
    if not ended and not interrupted:
        status = "timeout"
    rc = _exit_code(status, errors, ended, interrupted)

    # ── 收尾输出 ──
    if text_mode:
        if _pretty is not None:
            try:
                for _line in _pretty.flush():
                    out.write(_line + "\n")
            except Exception:
                pass
        elif full and not full.endswith("\n"):
            out.write("\n")
        if status == "timeout" and not interrupted:
            err.write("[!!] 超时：%.0f 秒内回合没有结束"
                      "（可用 --timeout 调大，或 Ctrl+C 中断）\n"
                      % float(getattr(ns, "timeout", 0) or 0))
        if not full and rc != EXIT_OK:
            err.write("[..] 本轮没有正文输出（%s）\n"
                      % _no_content_reason(status, errors))
        if _pretty is not None and not ns.quiet:
            _write_summary(err, rc, status, elapsed_ms, n_events, usage,
                           session_eff, errors, model_name)
        out.flush()
    elif ns.output_format == "json":
        result = _json_result(rc, status, ended, errors, session_eff, workspace,
                              turn_id, full, elapsed_ms, n_events, usage)
        out.write(json.dumps(result, ensure_ascii=False, default=str) + "\n")
        out.flush()
    else:  # jsonl：正常时后端自己的 end 事件已经是一行；超时/中断补一行合成 end
        if not ended:
            out.write(json.dumps(
                {"event": "end",
                 "data": {"status": status, "synthetic": True,
                          "exit_code": rc}},
                ensure_ascii=False) + "\n")
            out.flush()
    return rc


def _run_modes(ns, out, err) -> tuple:
    """输出模式整形：text 走 CLI v1.1 排版；stderr 是终端时过程事件走 LivePrinter。"""
    text_mode = ns.output_format == "text"
    # [2026-10-20] stdout 是管道时保持逐字节原样，脚本/编辑器拿到的仍是纯正文。
    _pretty = None
    if text_mode:
        try:
            _isatty = bool(getattr(out, "isatty", lambda: False)())
        except Exception:
            _isatty = False
        if _isatty:
            try:
                from .body_render import BodyStream
                from .widths import term_width
                _pretty = BodyStream(cols=max(40, int(term_width()) - 1))
            except Exception:
                _pretty = None
    # [2026-10-20] 管道/重定向时保持安静（-v 仍输出旧的纯文本契约）。
    _live = None
    if text_mode and not ns.quiet:
        try:
            _err_tty = bool(getattr(err, "isatty", lambda: False)())
        except Exception:
            _err_tty = False
        if _err_tty:
            try:
                from .live_render import LivePrinter
                from .widths import term_width
                _live = LivePrinter(err, cols=max(40, int(term_width()) - 1))
            except Exception:
                _live = None
    return text_mode, _pretty, _live


def _consume_run_stream(client, turn_id, ns, out, err, text_mode, pretty, live) -> dict:
    """消费回合事件流：content/usage/error/end 落账；过程事件走 live/verbose。"""
    started = time.time()
    chunks, errors = [], []
    usage = None
    status = ""
    ended = False
    n_events = 0
    interrupted = False
    model_name = ""
    try:
        from ..client.api import stream_of as _stream_of
        for ev, data in _stream_of(client)(turn_id, timeout=ns.timeout):
            n_events += 1
            if not isinstance(data, dict):
                data = {"raw": data}
            ev = ev or "unknown"
            if ns.output_format == "jsonl":
                out.write(json.dumps({"seq": n_events, "event": ev, "data": data},
                                     ensure_ascii=False, default=str) + "\n")
                out.flush()
            if ev == "content":
                chunk = data.get("text")
                if isinstance(chunk, str) and chunk:
                    chunks.append(chunk)
                    if text_mode:
                        if pretty is not None:
                            try:
                                for _line in pretty.feed(chunk):
                                    out.write(_line + "\n")
                            except Exception:
                                pretty = None
                                out.write(chunk)
                        else:
                            out.write(chunk)
                        out.flush()
            elif ev == "usage":
                usage = data
            elif ev == "error":
                m = data.get("error") or data.get("message") or _brief(data, 400)
                errors.append(str(m))
                if text_mode:
                    err.write("[!!] %s\n" % m)
                    err.flush()
            elif ev == "end":
                ended = True
                status = str(data.get("status") or "")
                model_name = str(data.get("model") or model_name)
            elif ev in ("start", "turn_start"):
                model_name = str(data.get("model") or model_name)
            elif live is not None:
                if ev in ("thinking", "reasoning"):
                    live.thinking(data.get("text"))
                elif ev == "tool_call":
                    live.tool_call(data)
                elif ev == "tool_result":
                    live.tool_result(data)
                elif ev in ("tools_planned", "planned"):
                    live.planned(data)
                elif ev == "step":
                    live.step(data)
                elif ev in ("note", "warning", "error", "compact", "budget"):
                    live.note(ev, data)
            elif ns.verbose:
                _verbose_line(err, ev, data)
    except KeyboardInterrupt:
        interrupted = True
        status = "interrupted"
        try:
            client.interrupt(turn_id)
        except Exception:                                        # noqa: BLE001
            pass
        err.write("\n[..] 已中断该回合（Ctrl+C）\n")
    except Exception as e:                                       # noqa: BLE001
        errors.append("事件流中断：%s" % e)
        if text_mode:
            err.write("[!!] 事件流中断：%s\n" % e)
    return {"chunks": chunks, "errors": errors, "usage": usage, "status": status,
            "ended": ended, "n_events": n_events, "interrupted": interrupted,
            "model_name": model_name, "pretty": pretty, "started": started}


def _json_result(rc, status, ended, errors, session_eff, workspace, turn_id,
                 full, elapsed_ms, n_events, usage) -> dict:
    """`--output json` 的结果对象（字段与旧版逐字一致）。"""
    return {
        "ok": rc == EXIT_OK,
        "status": status or ("ok" if ended and not errors else "unknown"),
        "session": session_eff,
        "workspace": workspace,
        "turn_id": turn_id,
        "text": full,
        "elapsed_ms": elapsed_ms,
        "events": n_events,
        "usage": usage,
        "errors": errors,
    }


# ══════════════════════════════════════════════════════
# xlly switch
# ══════════════════════════════════════════════════════
def _build_switch_parser():
    p = argparse.ArgumentParser(
        prog="xlly switch",
        description="切换后端当前会话（只切已有会话；新建请用 "
                    "`xlly run --session 名字`）。")
    p.add_argument("name", nargs="?", default="", help="会话名（省略则列出会话）")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    p.add_argument("--no-start", action="store_true",
                   help="后端没跑时不自动拉起")
    return p


def cmd_switch(argv, out=None, err=None):
    """`xlly switch <名字>`：切换后端当前会话。返回退出码。"""
    out = out if out is not None else sys.stdout
    err = _maybe_color_stream(err if err is not None else sys.stderr)
    parser = _build_switch_parser()
    try:
        ns = parser.parse_args(list(argv or []))
    except SystemExit as e:
        return int(e.code) if isinstance(e.code, int) else EXIT_USAGE

    client, alive = _connect(spawn=not ns.no_start, log=None)
    if client is None or not alive:
        err.write("[!!] 后端不可用：先运行 xlly-server；"
                  "或去掉 --no-start，让本命令自动拉起\n")
        return EXIT_BACKEND
    snap, why = _sessions_snapshot(client)
    if snap is None:
        err.write("[!!] %s\n" % why)
        return EXIT_BACKEND

    ordered = _order_sessions(snap["items"], snap["current"] or "")
    if not ns.name:
        if ns.json:
            out.write(json.dumps({"ok": False, "current": snap["current"],
                                  "sessions": ordered,
                                  "error": "缺少会话名"}, ensure_ascii=False) + "\n")
        else:
            out.write("%s%s\n"
                      % (_c("当前会话：", "text.dim", out),
                         _c(snap["current"] or "?", "ok", out)))
            for it in ordered:
                mark = "*" if it["name"] == snap["current"] else " "
                when = _ago(it.get("updated")) if it.get("updated") else ""
                detail = "%d 条" % it["msgs"] + ((" · " + when) if when else "")
                out.write("  %s %-24s %s\n"
                          % (_c(mark, "ok", out), _c(it["name"], "text", out),
                             _c(detail, "text.dim", out)))
            err.write("用法：xlly switch <会话名>（先用 xlly sessions 看名字）\n")
        return EXIT_USAGE

    name = str(ns.name)
    known = [it["name"] for it in snap["items"]]
    if name not in known:
        shown = "、".join(it["name"] for it in ordered[:8]) or "无"
        more = ""
        if len(ordered) > 8:
            more = "…（共 %d 个，完整列表用 xlly sessions）" % len(ordered)
        msg = "没有这个会话：%s（现有，最近优先：%s%s）" % (name, shown, more)
        if ns.json:
            out.write(json.dumps({"ok": False, "error": msg,
                                  "current": snap["current"],
                                  "sessions": ordered},
                                 ensure_ascii=False) + "\n")
        else:
            err.write("[!!] %s\n" % msg)
            err.write("提示：要新建会话用 `xlly run --session %s`\n" % name)
        return EXIT_USAGE
    try:
        r = client.switch_session(name)
    except Exception as e:                                        # noqa: BLE001
        err.write("[!!] 切换失败：%s\n" % e)
        return EXIT_TASK
    if not isinstance(r, dict) or r.get("error") or not r.get("ok", True):
        detail = (r.get("error") if isinstance(r, dict) else r) or "后端拒绝切换"
        if ns.json:
            out.write(json.dumps({"ok": False, "error": str(detail)},
                                 ensure_ascii=False) + "\n")
        else:
            err.write("[!!] 切换失败：%s\n" % detail)
        return EXIT_TASK
    cur = str(r.get("session") or name)
    msgs = next((it["msgs"] for it in snap["items"] if it["name"] == cur), 0)
    if ns.json:
        out.write(json.dumps({"ok": True, "current": cur, "session": cur,
                              "msgs": msgs}, ensure_ascii=False) + "\n")
    else:
        out.write("%s 已切换到会话 %s（%s）\n"
                  % (_c("[ok]", "ok", out), _c(cur, "text.strong", out),
                     _c("%d 条消息" % msgs, "text.dim", out)))
    return EXIT_OK


# ══════════════════════════════════════════════════════
# xlly sessions
# ══════════════════════════════════════════════════════
def _build_sessions_parser():
    p = argparse.ArgumentParser(
        prog="xlly sessions",
        description="列出工作区里的会话（当前会话带 *）。")
    p.add_argument("--json", action="store_true", help="输出 JSON（供脚本/编辑器用）")
    p.add_argument("--search", default="", metavar="关键词",
                   help="跨会话检索正文（只读；返回会话/角色/时间/片段）")
    p.add_argument("--limit", type=int, default=5, help="--search 返回条数（默认 5）")
    p.add_argument("--days", type=int, default=0,
                   help="--search 只搜最近 N 天（默认不限）")
    p.add_argument("--fork", nargs=2, metavar=("源", "新"), default=None,
                   help="把源会话复制成新会话（保留历史与标题；可配合 --switch）")
    p.add_argument("--switch", action="store_true",
                   help="--fork 复制后切换过去")
    p.add_argument("--fork-at", type=int, default=None, metavar="N",
                   help="--fork 只保留前 N 条消息（从历史中间分叉）")
    p.add_argument("--no-start", action="store_true",
                   help="后端没跑时不自动拉起")
    return p


_SESSION_DATE_RE = __import__("re").compile(r"^chat-(\d{4})-?(\d{4})$")


def _order_sessions(items, current=""):
    """当前会话置顶；有 updated 时按最近活动倒序；否则退回名字日期启发式。"""
    if any(float(it.get("updated") or 0) > 0 for it in items):
        ordered = sorted(items, key=lambda it: -float(it.get("updated") or 0))
        if current:
            ordered.sort(key=lambda it: 0 if it["name"] == current else 1)
        return ordered
    dated, rest = [], []
    for it in items:
        name = str(it.get("name") or "")
        m = _SESSION_DATE_RE.match(name)
        if m:
            dated.append((m.group(1) + m.group(2), it))
        else:
            rest.append(it)
    dated.sort(key=lambda p: p[0], reverse=True)
    ordered = [it for _k, it in dated] + sorted(rest, key=lambda it: it["name"])
    if current:
        ordered.sort(key=lambda it: 0 if it["name"] == current else 1)
    return ordered


def _ago(ts):
    """mtime -> 相对时间（与 Web 侧栏口径一致）。"""
    try:
        d = max(0.0, time.time() - float(ts))
    except (TypeError, ValueError):
        return ""
    if d < 60:
        return "刚刚"
    if d < 3600:
        return "%d 分钟前" % int(d // 60)
    if d < 86400:
        return "%d 小时前" % int(d // 3600)
    return "%d 天前" % int(d // 86400)


def cmd_sessions(argv, out=None, err=None):
    """`xlly sessions` 入口。返回退出码。"""
    out = out if out is not None else sys.stdout
    err = _maybe_color_stream(err if err is not None else sys.stderr)
    parser = _build_sessions_parser()
    try:
        ns = parser.parse_args(list(argv or []))
    except SystemExit as e:
        return int(e.code) if isinstance(e.code, int) else EXIT_USAGE

    client, alive = _connect(spawn=not ns.no_start, log=None)
    if client is None or not alive:
        err.write("[!!] 后端不可用：先运行 xlly-server；"
                  "或去掉 --no-start，让本命令自动拉起\n")
        return EXIT_BACKEND
    if ns.fork:
        src, dst = ns.fork
        res = client.fork_session(src, dst, switch=ns.switch,
                                  at_index=ns.fork_at)
        if not isinstance(res, dict) or res.get("error"):
            err.write("[!!] %s\n"
                      % ((res or {}).get("error") or "分叉失败（响应无效）"))
            return EXIT_USAGE
        if ns.json:
            out.write(json.dumps(res, ensure_ascii=False) + "\n")
        else:
            out.write("[已分叉] %s -> %s%s\n"
                      % (src, dst, "（已切换）" if ns.switch else ""))
            cut = int((res.get("lineage") or {}).get("cut") or 0)
            if cut:
                out.write("（从第 %d 条处分叉，丢弃后 %d 条）\n"
                          % (res.get("at") or 0, cut))
        return 0
    if ns.search:
        res = client.session_search(ns.search, limit=ns.limit, days=ns.days)
        if not isinstance(res, dict) or res.get("error"):
            err.write("[!!] %s\n"
                      % ((res or {}).get("error") or "检索失败（响应无效）"))
            return EXIT_USAGE
        hits = res.get("hits") or []
        from ..storage import session_search as _ss
        if ns.json:
            out.write(json.dumps(res, ensure_ascii=False) + "\n")
        else:
            out.write("[会话检索] %r（扫描 %d 个会话 / %d 条消息）\n"
                      % (ns.search, int(res.get("scanned") or 0),
                         int(res.get("messages") or 0)))
            if not hits:
                out.write("没有匹配\n")
            for h in hits:
                import time as _t
                when = _t.strftime("%Y-%m-%d %H:%M",
                                   _t.localtime(float(h.get("mtime") or 0)))
                out.write("  %s/%s · %s · %s\n"
                          % (h.get("workspace"), h.get("session"),
                             h.get("role"), when))
                for _ln in _ss.hit_lines(h):
                    out.write(_ln + "\n")
        return 0
    snap, why = _sessions_snapshot(client)
    if snap is None:
        err.write("[!!] %s\n" % why)
        return EXIT_BACKEND

    items = _order_sessions(snap["items"], snap["current"] or "")
    if ns.json:
        out.write(json.dumps({"workspace": snap["workspace"],
                              "current": snap["current"],
                              "sessions": items},
                             ensure_ascii=False) + "\n")
    elif not snap["items"]:
        out.write(_c("（还没有会话）", "text.dim", out) + "\n")
    else:
        ws = snap["workspace"] or "default"
        cur = snap["current"] or "?"
        out.write("%s %s（%s %s，%s %d 个）\n"
                  % (_c("工作区", "text.dim", out), _c(ws, "text.strong", out),
                     _c("当前会话", "text.dim", out), _c(cur, "ok", out),
                     _c("共", "text.dim", out), len(items)))
        for it in items:
            mark = "*" if it["name"] == snap["current"] else " "
            when = _ago(it.get("updated")) if it.get("updated") else ""
            detail = "%d 条" % it["msgs"] + ((" · " + when) if when else "")
            out.write("  %s %-24s %s\n"
                      % (_c(mark, "ok", out),
                         _c(it.get("title") or it["name"], "text", out),
                         _c(detail, "text.dim", out)))
    out.flush()
    return EXIT_OK
