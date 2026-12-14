#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""可选 ASGI 传输层（server/asgi.py + run_server.py --asgi）回归测试。

为什么要有这个测试
------------------
「去自研轮子」的 P3 是给服务端加**可选** ASGI 传输层，硬约束是「默认行为零变化」：
* 有 starlette/uvicorn 时：`--asgi` 起 ASGI，**复用** server/app.py 的 161 条路由；
* 无库或 `XLLY_NO_OPTIONAL=1` 时：`--asgi` 只能给一句人能看懂的原因 + 回退提示，
  绝不能 traceback，也绝不能把默认的标准库路径带坏。

本测试覆盖：
A. 开关与 SSE 端点识别（无库也能跑，纯结构契约）；
B. 缺库分支：`python run_server.py --asgi` 退出码 2、输出含缺失库名与回退提示、
   不含 Traceback；`build_app()` 抛 `OptionalDepMissing` 而不是 NameError/AttributeError；
B2. `missing_deps()` 名单精度（R13）：注入假依赖表，覆盖「清单为空 / 缺 httpx /
   缺 anyio / 缺多个 / httpx2 兜底」等组合，断言**名单内容**而不只是长度，
   并核对缺库提示逐个点名、pip 行不含合称 token；
C. 有库分支：starlette TestClient 跑 /health、/v1/status、404、POST、一个可终止的
   SSE 端点（/v1/chat/stream/<不存在>）、一个长连 SSE（/v1/events/stream 读首帧后关闭），
   并核对帧格式与标准库路径一致。

用法：
    python tests/server_asgi_test.py
    XLLY_NO_OPTIONAL=1 python tests/server_asgi_test.py    # 走缺库分支，同样应通过
"""
from __future__ import annotations

import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import types
from contextlib import redirect_stderr

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from _testpath import ROOT  # noqa: E402

sys.path.insert(0, str(ROOT))

# 隔离数据根：绝不碰真实配置/会话/任务
_X = tempfile.mkdtemp(prefix="xlly_asgi_test_")
os.environ["XLLY_DATA"] = _X
for _k in ("XLLY_TOKEN", "XLLY_SERVER_TOKEN", "XLLY_SERVER_ASGI",
           "XLLY_REMOTE_API", "XLLY_PORT", "XLLY_HOST"):
    os.environ.pop(_k, None)
_NO_OPTIONAL = (os.environ.get("XLLY_NO_OPTIONAL") or "").strip() not in (
    "", "0", "false", "False")

FAILS = []


def check(name, ok, detail=""):
    print(("  [ok] " if ok else "  [!!] ") + name
          + ("" if ok else "  %s" % (detail,)))
    if not ok:
        FAILS.append(name)


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def _with_disabled(fn):
    """在 XLLY_NO_OPTIONAL=1 环境下执行 fn（结束后恢复原环境）。"""
    old = os.environ.get("XLLY_NO_OPTIONAL")
    os.environ["XLLY_NO_OPTIONAL"] = "1"
    try:
        return fn()
    finally:
        if old is None:
            os.environ.pop("XLLY_NO_OPTIONAL", None)
        else:
            os.environ["XLLY_NO_OPTIONAL"] = old


from xlly_harness import optional_deps as od  # noqa: E402
from xlly_harness.server import asgi  # noqa: E402


# ══════════════════════════════════════════════════════════════════════
print("=== A) 开关与 SSE 端点识别（无库也跑） ===")
check("默认不开 ASGI", asgi.requested(["--port", "8765"]) is False)
check("--asgi 打开", asgi.requested(["--asgi"]) is True)
check("环境变量名拼写为 XLLY_SERVER_ASGI", asgi.ENV_SWITCH == "XLLY_SERVER_ASGI")
os.environ[asgi.ENV_SWITCH] = "1"
check("XLLY_SERVER_ASGI=1 打开", asgi.requested([]) is True)
os.environ[asgi.ENV_SWITCH] = "0"
check("XLLY_SERVER_ASGI=0 不打开", asgi.requested([]) is False)
os.environ.pop(asgi.ENV_SWITCH, None)

check("GET /v1/events/stream 是 SSE", asgi._is_sse("GET", "/v1/events/stream"))
check("GET /api/events 是 SSE（旧别名）", asgi._is_sse("GET", "/api/events"))
check("GET /v1/chat/stream/<id> 是 SSE",
      asgi._is_sse("GET", "/v1/chat/stream/turn-1"))
check("POST /v1/chat/stream 是 SSE", asgi._is_sse("POST", "/v1/chat/stream"))
check("GET /v1/chat/poll/<id> 不是 SSE（普通 JSON）",
      not asgi._is_sse("GET", "/v1/chat/poll/turn-1"))
check("GET /health 不是 SSE", not asgi._is_sse("GET", "/health"))

_caps = asgi.capabilities()
check("能力声明：复用现有路由表", "Handler" in _caps["routes"]
      or "路由表" in _caps["routes"], _caps["routes"])
check("能力声明：SSE 清单非空", bool(_caps["sse"]["GET"] and _caps["sse"]["POST"]))
check("能力声明：诚实标注 HEAD/websocket 不支持",
      "HEAD" in _caps["not_supported"] and "websocket" in _caps["not_supported"])


# ══════════════════════════════════════════════════════════════════════
print("\n=== B) 缺库：--asgi 明确报错 + 回退提示，无 traceback ===")
_env = dict(os.environ, XLLY_NO_OPTIONAL="1", XLLY_DATA=_X,
            XLLY_PORT=str(_free_port()),
            # 子进程输出统一 UTF-8：本机默认可能是 GBK，跨机器不能靠猜
            PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
try:
    _proc = subprocess.run(
        [sys.executable, "run_server.py", "--asgi"],
        cwd=str(ROOT), env=_env, capture_output=True,
        encoding="utf-8", errors="replace", timeout=180)
    _out = (_proc.stdout or "") + (_proc.stderr or "")
    check("退出码 2（不是 1 / 不是崩溃）", _proc.returncode == 2,
          "returncode=%r" % (_proc.returncode,))
    check("指出缺哪些库", ("starlette" in _out) and ("uvicorn" in _out), _out[:400])
    check("给回退提示", ("回退" in _out) and ("http.server" in _out), _out[:400])
    check("没有 Traceback", "Traceback" not in _out, _out[:400])
except subprocess.TimeoutExpired:
    check("缺库分支 180s 内退出", False, "timeout")


def _main_in_disabled():
    return asgi.main(["--asgi", "--port", str(_free_port())])


try:
    _rc = _with_disabled(_main_in_disabled)
    check("进程内 asgi.main 返回 2 且不抛异常", _rc == 2, "rc=%r" % (_rc,))
except BaseException as e:  # noqa: BLE001
    check("进程内 asgi.main 返回 2 且不抛异常", False, repr(e))


def _build_in_disabled():
    try:
        asgi.build_app()
        return None
    except od.OptionalDepMissing as e:
        return str(e)


_detail = _with_disabled(_build_in_disabled)
check("build_app() 缺库抛 OptionalDepMissing（不是崩）", _detail is not None,
      "实际未抛")
if _detail:
    check("异常信息含库名与用途", ("starlette" in _detail), _detail)


# ══════════════════════════════════════════════════════════════════════
print("\n=== B2) missing_deps() 名单精度（假依赖表注入，不改真实环境） ===")


class _FakeOD:
    """`optional_deps` 替身：只实现 asgi.py 实际用到的三个入口。"""

    ENV_DISABLE = "XLLY_NO_OPTIONAL"

    def __init__(self, present):
        self.present = set(present)

    def available(self, name):
        return name in self.present

    def disabled(self):
        return False

    def explain(self, name):
        return "%s 不可用（测试替身）" % name


def _probe_missing(present):
    """B2 段专用：只验「按名探测表 -> 名单」，把实测交叉校验固定为「不可测」。

    [2026-11-09 修·交叉校验] `missing_deps()` 的后端判定已改为「实测优先」。
    本段用假依赖表验名单，若让真实实测参与，真机结果会反向覆盖假表
    （本机真实装了 httpx，会让「缺 httpx」的假表被判成不缺），断言就失去意义。
    交叉校验本身由 B3 段用受控实测值单独验证。
    """
    old_od = asgi.optional_deps
    old_actual = asgi._actual_testclient_backend
    asgi.optional_deps = _FakeOD(present)
    asgi._actual_testclient_backend = lambda: (None, "B2 假表：不实测")
    try:
        return asgi.missing_deps()
    finally:
        asgi.optional_deps = old_od
        asgi._actual_testclient_backend = old_actual


_OK_HTTPX2 = ("starlette", "uvicorn", "anyio", "httpx2", "httpx")
_OK_HTTPX1 = ("starlette", "uvicorn", "anyio", "httpx")

_m = _probe_missing(_OK_HTTPX2)
check("全齐（httpx2 版）-> 清单为空", _m == [], _m)
_m = _probe_missing(_OK_HTTPX1)
check("全齐（仅 httpx 兜底）-> 清单为空", _m == [], _m)
_m = _probe_missing(("starlette", "uvicorn", "anyio", "httpx2"))
check("有 httpx2 无 httpx -> 不算缺（不许假 ENV-MISSING）", _m == [], _m)
_m = _probe_missing(("starlette", "uvicorn", "anyio"))
check("缺 httpx 且无 httpx2 -> 名单点名后端 token",
      _m == [asgi.BACKEND_TOKEN], _m)
_m = _probe_missing(("starlette", "uvicorn", "httpx2"))
check("缺 anyio -> 名单点名 anyio（隐式硬依赖不许漏）", _m == ["anyio"], _m)
_m = _probe_missing(("uvicorn",))
check("缺多个 -> 名单逐项列出（顺序与内容都要对）",
      _m == ["starlette", "anyio", asgi.BACKEND_TOKEN], _m)
_m = _probe_missing(())
check("全缺 -> 四项一个不少", _m == ["starlette", "uvicorn", "anyio",
                                    asgi.BACKEND_TOKEN], _m)

# 缺库提示必须逐个点名，且合称 token 不能直接当 pip 包名
_buf = io.StringIO()
_old = asgi.optional_deps
asgi.optional_deps = _FakeOD(("uvicorn",))
try:
    with redirect_stderr(_buf):
        asgi._print_missing_deps(["starlette", "anyio", asgi.BACKEND_TOKEN])
finally:
    asgi.optional_deps = _old
_msg = _buf.getvalue()
check("缺库提示逐个点名（starlette / anyio / 后端 token）",
      all(n in _msg for n in ("starlette", "anyio", asgi.BACKEND_TOKEN)), _msg)
_install = [ln for ln in _msg.splitlines() if "pip install" in ln]
check("pip 安装行把 token 展开成真实包名",
      bool(_install) and ("|" not in _install[0])
      and (asgi.TESTCLIENT_BACKENDS[0] in _install[0]), _install)
check("pip 行同时列出运行时与隐式依赖",
      bool(_install) and all(n in _install[0] for n in ("starlette", "anyio")),
      _install)

# 探测面本身：名单内容与顺序（不只比长度），以及「明确不探」的表
check("DEP_MODULES 恰为五名且顺序固定",
      list(asgi.DEP_MODULES) == ["starlette", "uvicorn", "anyio", "httpx2", "httpx"],
      list(asgi.DEP_MODULES))
for _nm in ("python_multipart", "multipart"):
    check("DEP_MODULES 不含 %s（formparsers.py:27 自带 ModuleNotFoundError 兜底，"
          "明确不探）" % _nm, _nm not in asgi.DEP_MODULES)


# ══════════════════════════════════════════════════════════════════════
print("\n=== B3) 探测 vs 实测交叉校验（按名探测只是推测，实测优先） ===")


def _probe_backend(present, actual):
    """受控跑 `testclient_backend()`：假按名探测表 + 假实测值。

    `actual` 语义与 `asgi._actual_testclient_backend()` 一致：
    `None`=本次不可实测、`""`=实测导入失败、具体名=实测可用后端。
    返回 `(backend, diags, stderr_text)`。
    """
    old_od = asgi.optional_deps
    old_actual = asgi._actual_testclient_backend
    saved = list(asgi._DIAGS)
    asgi._DIAGS.clear()
    asgi.optional_deps = _FakeOD(present)
    asgi._actual_testclient_backend = lambda: actual
    buf = io.StringIO()
    try:
        with redirect_stderr(buf):
            got = asgi.testclient_backend()
        return got, asgi.diagnostics(), buf.getvalue()
    finally:
        asgi.optional_deps = old_od
        asgi._actual_testclient_backend = old_actual
        asgi._DIAGS[:] = saved


# 环境：装了 httpx2 的正常机器 —— 推测与实测一致，不该冒诊断
_b, _d, _s = _probe_backend(_OK_HTTPX2, ("httpx2", "stub"))
check("探测=实测=httpx2 -> 返回 httpx2 且无诊断",
      _b == "httpx2" and _d == [] and "交叉校验" not in _s, (_b, _d, _s))

# 环境：只有 httpx 的机器（本机当前即此类）—— 兜底路径一致，也不该有诊断
_b, _d, _s = _probe_backend(_OK_HTTPX1, ("httpx", "stub"))
check("探测=实测=httpx -> 返回 httpx 且无诊断",
      _b == "httpx" and _d == [] and "交叉校验" not in _s, (_b, _d, _s))

# 环境：httpx2 包名在但装坏（导入抛非 ModuleNotFoundError，starlette 退回 httpx）
_b, _d, _s = _probe_backend(_OK_HTTPX2, ("httpx", "导入 httpx2 抛 ImportError: broken"))
check("探测=httpx2 / 实测=httpx -> 以实测为准返回 httpx", _b == "httpx", _b)
check("不一致时恰好一条诊断，点名两个结论与「以实测为准」",
      len(_d) == 1 and "httpx2" in _d[0] and "httpx" in _d[0]
      and "以实测为准" in _d[0], _d)
check("诊断确实打到 stderr（单独一条 [i] 行）",
      _s.count("交叉校验") == 1 and "[i]" in _s, _s)

# 环境：后端模块可导入但 `starlette.testclient` 导入失败（缺 anyio / 版本不匹配）
_b, _d, _s = _probe_backend(
    _OK_HTTPX1, ("", "导入 starlette.testclient 抛 RuntimeError: requires httpx2"))
check("探测=httpx / 实测失败 -> 以实测为准返回空（判无后端）", _b == "", _b)
check("实测失败也留一条诊断（说明为何翻案）",
      len(_d) == 1 and "以实测为准" in _d[0], _d)

# 环境：XLLY_NO_OPTIONAL=1 强制关库，或 starlette 缺失 —— 不可实测，沿用推测
_b, _d, _s = _probe_backend((), (None, "XLLY_NO_OPTIONAL=1 强制模拟缺库"))
check("不可实测 -> 沿用按名探测（空），且不产生诊断",
      _b == "" and _d == [] and "交叉校验" not in _s, (_b, _d, _s))

# 环境：按名探测表误报缺失，但实测导入成功 —— 不许把可用环境判成缺库
_b, _d, _s = _probe_backend((), ("httpx", "stub"))
check("探测=空 / 实测=httpx -> 以实测为准返回 httpx（防假 ENV-MISSING）",
      _b == "httpx", _b)
check("该翻案同样只留一条诊断", len(_d) == 1 and "以实测为准" in _d[0], _d)


def _missing_with_actual(present, actual):
    """按名表 + 受控实测一起喂给 `missing_deps()`（验名单末位）。"""
    old_od = asgi.optional_deps
    old_actual = asgi._actual_testclient_backend
    asgi.optional_deps = _FakeOD(present)
    asgi._actual_testclient_backend = lambda: actual
    try:
        return asgi.missing_deps()
    finally:
        asgi.optional_deps = old_od
        asgi._actual_testclient_backend = old_actual


# 环境：按名表全齐、清单看似为空，但实测后端导入失败（R13 缺陷类现场）
_m = _missing_with_actual(_OK_HTTPX1, ("", "boom"))
check("按名全齐但实测失败 -> 名单末位为后端 token（不再是空清单）",
      _m == [asgi.BACKEND_TOKEN], _m)

# 诊断去重：同一条不一致被重复探测，只输出一次（否则每次 missing_deps 都刷屏）
_old_od = asgi.optional_deps
_old_actual = asgi._actual_testclient_backend
_saved = list(asgi._DIAGS)
asgi._DIAGS.clear()
asgi.optional_deps = _FakeOD(_OK_HTTPX2)
asgi._actual_testclient_backend = lambda: ("httpx", "stub")
_dup = io.StringIO()
try:
    with redirect_stderr(_dup):
        asgi.testclient_backend()
        asgi.testclient_backend()
        asgi.testclient_backend()
    check("同一不一致重复探测只留 1 条诊断（去重）",
          len(asgi.diagnostics()) == 1 and _dup.getvalue().count("交叉校验") == 1,
          (asgi.diagnostics(), _dup.getvalue()))
finally:
    asgi.optional_deps = _old_od
    asgi._actual_testclient_backend = _old_actual
    asgi._DIAGS[:] = _saved


print("\n=== B3b) 自洽断言：清单为空 ⇒ TestClient 必须可导入（不许 skip） ===")
_applicable, _problems = asgi.self_check()
if _applicable:
    # 环境：依赖齐全（本机 winpython：starlette/uvicorn/anyio/httpx 都在）
    check("[环境=依赖齐全] self_check 适用且零问题", _problems == [], _problems)
    _direct_ok, _direct_err = True, ""
    try:
        from starlette.testclient import TestClient  # noqa: F401
    except Exception as e:                                    # noqa: BLE001
        _direct_ok, _direct_err = False, repr(e)
    check("直接 import TestClient 与 self_check 结论一致", _direct_ok, _direct_err)
else:
    # 环境：缺库（缺哪个由下面点名）。这不是 skip：必须能指出缺什么。
    _real_missing = asgi.missing_deps()
    check("[环境=缺库] self_check 不适用，但缺库清单必须可点名",
          bool(_real_missing), _real_missing)
    print("  [branch] 走到「不适用」分支的环境：缺 %s；C 段按 ENV-MISSING 记账"
          % "、".join(_real_missing))

# 环境：`starlette.testclient` 存在但 `TestClient` 名字缺失（包损坏 / 版本不匹配）
# —— 用 sys.modules 里放 None 的方式让导入确定性失败（CPython 会直接抛 ImportError）
_old_missing = asgi.missing_deps
_old_od2 = asgi.optional_deps
_old_tc = sys.modules.get("starlette.testclient", ...)
asgi.missing_deps = lambda: []
asgi.optional_deps = _FakeOD(("starlette",))
sys.modules["starlette.testclient"] = None
try:
    _app2, _prob2 = asgi.self_check()
finally:
    asgi.missing_deps = _old_missing
    asgi.optional_deps = _old_od2
    if _old_tc is ...:
        sys.modules.pop("starlette.testclient", None)
    else:
        sys.modules["starlette.testclient"] = _old_tc
check("清单为空但 TestClient 导入失败 -> applicable=True 且 problems 点名导入异常",
      _app2 is True and len(_prob2) == 1
      and ("ModuleNotFoundError" in _prob2[0] or "ImportError" in _prob2[0]),
      (_app2, _prob2))

# 环境：自洽断言被触发（探测面漏网）—— `main()` 必须显式返回 2，不许静默起服务
_old_self = asgi.self_check
_old_missing2 = asgi.missing_deps
asgi.self_check = lambda: (True, ["stub: 清单为空但 TestClient 导入失败"])
asgi.missing_deps = lambda: []
_gate_buf = io.StringIO()
try:
    with redirect_stderr(_gate_buf):
        _gate_rc = asgi.main(["--port", str(_free_port())])
finally:
    asgi.self_check = _old_self
    asgi.missing_deps = _old_missing2
check("自洽断言失败 -> asgi.main 显式返回 2（不起服务）", _gate_rc == 2, _gate_rc)
check("失败信息点名「这不是环境问题」（不许退回环境问题）",
      "不是环境问题" in _gate_buf.getvalue(), _gate_buf.getvalue())

# R175：ASGI serve() 的 finally 必须复用完整关停，不能只停回合/worker 而漏掉
# sqlite_conn / events.db / history_db / user_model / superagent 的收尾。
_asgi_src = io.open(os.path.join(ROOT, "xlly_harness", "server", "asgi.py"),
                    encoding="utf-8").read()
check("ASGI finally 复用 app._serve_shutdown()",
      "_app._serve_shutdown()" in _asgi_src)


# ══════════════════════════════════════════════════════════════════════
def _run_live():
    print("\n=== C) 有库：starlette TestClient 实跑（路由复用 / JSON / SSE 帧） ===")
    from starlette.testclient import TestClient

    app = asgi.build_app()
    client = TestClient(app, base_url="http://127.0.0.1:8765",
                        client=("127.0.0.1", 45678),
                        raise_server_exceptions=False)

    r = client.get("/health")
    check("GET /health -> 200", r.status_code == 200, r.status_code)
    try:
        _j = r.json()
    except Exception:                                        # noqa: BLE001
        _j = {}
    check("/health 返回 JSON 且 ok=true", _j.get("ok") is True, r.text[:200])

    r = client.get("/v1/status")
    check("GET /v1/status -> 200（普通 JSON 路由复用）", r.status_code == 200,
          r.status_code)
    try:
        _j = r.json()
    except Exception:                                        # noqa: BLE001
        _j = {}
    check("/v1/status 带 version", bool(_j.get("version")), r.text[:200])

    r = client.get("/definitely-not-a-route")
    check("未知路径 -> 404", r.status_code == 404, r.status_code)

    r = client.head("/health")
    check("HEAD 明确 501（标准化限制，不假装支持）", r.status_code == 501,
          r.status_code)

    # POST：请求体/JSON 解析复用同一套 routes_*
    r = client.post("/v1/tasks/add", json={"title": "asgi-adapter-test"})
    check("POST /v1/tasks/add -> 200", r.status_code == 200, r.status_code)
    try:
        _j = r.json()
    except Exception:                                        # noqa: BLE001
        _j = {}
    check("POST 返回 ok=true（请求体确实读到了）", _j.get("ok") is True,
          r.text[:200])

    # SSE 1：可终止的回合流（不存在的 turn -> 一帧 error 后结束）
    r = client.get("/v1/chat/stream/no-such-turn")
    check("GET /v1/chat/stream/<bad> -> 200 SSE", r.status_code == 200,
          r.status_code)
    check("SSE Content-Type 是 text/event-stream",
          (r.headers.get("content-type") or "").startswith("text/event-stream"),
          r.headers.get("content-type"))
    _text = r.text
    _lines = _text.split("\n")
    check("SSE 帧首行是 event: error", _lines[0] == "event: error", _lines[:2])
    check("SSE 帧含 data: JSON", _lines[1].startswith("data: "), _lines[:2])
    check("SSE 帧以空行结束（\\n\\n）", _text.endswith("\n\n"), repr(_text[-8:]))
    try:
        _ev = json.loads(_lines[1][len("data: "):])
    except Exception:                                        # noqa: BLE001
        _ev = {}
    check("error 帧内容正确（turn not found）",
          "turn not found" in str(_ev.get("error", "")), _ev)

    # SSE 2：长连事件流，读首帧后主动关闭（验证边写边发，不是攒完再发）
    with client.stream("GET", "/v1/events/stream") as resp:
        check("GET /v1/events/stream -> 200 SSE", resp.status_code == 200,
              resp.status_code)
        check("事件流 Content-Type 正确",
              (resp.headers.get("content-type") or "").startswith(
                  "text/event-stream"),
              resp.headers.get("content-type"))
        _got = []
        for line in resp.iter_lines():
            _got.append(line)
            if len(_got) >= 3:
                break
        check("事件流首帧是 hello", _got[:1] == ["event: hello"], _got[:3])
        if len(_got) >= 2:
            check("hello 帧 data 是 JSON", _got[1].startswith("data: "), _got[:3])
            try:
                _hj = json.loads(_got[1][len("data: "):])
            except Exception:                                # noqa: BLE001
                _hj = {}
            check("hello 帧内容 {ok:true}", _hj.get("ok") is True, _hj)

    # 长连 SSE 关闭后，应用仍可正常响应（线程/连接没泄漏成死锁）
    r = client.get("/health")
    check("SSE 关闭后 /health 仍 200", r.status_code == 200, r.status_code)
    client.close()


try:
    _deps_list = asgi.missing_deps()
    _deps_missing = bool(_deps_list)
except Exception:                                            # noqa: BLE001
    _deps_list = ["<missing_deps() 探测异常>"]
    _deps_missing = True

_RAN_LIVE = False
if _NO_OPTIONAL or _deps_missing:
    # [2026-11-08 修·R13] 跳过热必须**点名**缺哪个包：原来写死
    # "starlette/uvicorn 不可用"，实测本机真正缺的是 httpx（starlette/uvicorn 都在），
    # 提示与实际相反，反而误导排查。
    # [2026-11-09 修·R13-2] 归类写明 ENV-MISSING：既不算通过也不算回归，
    # 避免把「环境缺包」读成「契约失败」。`[skip-env]` 前缀保持不变（run_quick 豁免口径）。
    _deps_note = "、".join(_deps_list)
    if _NO_OPTIONAL:
        _deps_note = "XLLY_NO_OPTIONAL=1 强制关库（%s）" % _deps_note
    print("\n=== C) 有库分支：跳过（缺：%s） ===" % _deps_note)
    # [2026-11-06 门禁口径] 可选依赖缺失属环境降级，按 run_quick.py 的约定
    # 标 [skip-env]（--strict 豁免）；缺库分支（B）已真跑覆盖。
    print("  [skip-env] ENV-MISSING：当前环境缺可选库（%s）；缺库分支（B）已充分验证"
          % _deps_note)
else:
    _RAN_LIVE = True
    try:
        _run_live()
    except Exception as e:                                   # noqa: BLE001
        check("有库分支整体跑通", False, repr(e))
        import traceback
        traceback.print_exc()


# ══════════════════════════════════════════════════════════════════════
shutil.rmtree(_X, ignore_errors=True)
print()
if FAILS:
    print("失败 %d 项：%s" % (len(FAILS), FAILS))
    sys.exit(1)
# 收尾必须与实际跑过的分支一致：C 被跳过时不许再自称「完整分支」（R13-2）
if _RAN_LIVE:
    _branch = "完整分支（A + B + B2 + B3 + B3b + C 实跑）"
elif _NO_OPTIONAL:
    _branch = "XLLY_NO_OPTIONAL=1 缺库分支（A + B + B2 + B3 + B3b；C=ENV-MISSING）"
else:
    _branch = ("缺库分支（A + B + B2 + B3 + B3b；C=ENV-MISSING：%s）"
               % "、".join(_deps_list))
print("server_asgi 契约通过（%s）" % _branch)
