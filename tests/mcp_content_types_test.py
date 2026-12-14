# -*- coding: utf-8 -*-
"""MCP 非文本工具结果回归（2026-11-03）。

口径
----
· `tools/call` 的 content[] 支持 text / image / audio / resource；
· **非文本一律给描述、不内联**：base64 不进上下文（防挤爆预算）；
· resource 带 text 时展开（截断 2000 字），二进制只报 uri/mime；
· 空 content -> "(空结果)"；isError 结果仍带 `[MCP 错误]` 前缀；
· 未知 type 明确写「未展开」，不静默丢。
"""
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-mcpct-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.mcp.stdio import MCPStdioClient  # noqa: E402
from xlly_harness.mcp.tools import _content_to_text, _make_caller  # noqa: E402
from xlly_harness.mcp.tools import register_mcp_tools  # noqa: E402
from xlly_harness.tools.registry import TOOL_MAP, execute, tool  # noqa: E402

FAILS = []

FAKE = r'''# -*- coding: utf-8 -*-
import json, sys
sys.stdin.reconfigure(encoding="utf-8")
sys.stdout.reconfigure(encoding="utf-8")
TOOLS = [{"name": n, "inputSchema": {"type": "object"}}
         for n in ("mix", "image_only", "res_text", "res_bin", "audio", "empty",
                   "err_image", "weird")]
def write(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n"); sys.stdout.flush()
def res(name):
    if name == "mix":
        return {"content": [{"type": "text", "text": "hello"},
                            {"type": "image", "mimeType": "image/png",
                             "data": "QUJD" * 2000}], "isError": False}
    if name == "image_only":
        return {"content": [{"type": "image", "mimeType": "image/jpeg",
                             "data": "ZGF0YQ=="}], "isError": False}
    if name == "res_text":
        return {"content": [{"type": "resource", "resource": {
            "uri": "file:///a.txt", "mimeType": "text/plain", "text": "文件内容"}}],
            "isError": False}
    if name == "res_bin":
        return {"content": [{"type": "resource", "resource": {
            "uri": "file:///b.bin", "mimeType": "application/octet-stream"}}],
            "isError": False}
    if name == "audio":
        return {"content": [{"type": "audio", "mimeType": "audio/mpeg",
                             "data": "YXVkaW8="}], "isError": False}
    if name == "empty":
        return {"content": [], "isError": False}
    if name == "err_image":
        return {"content": [{"type": "text", "text": "失败原因"},
                            {"type": "image", "mimeType": "image/png",
                             "data": "QUJD"}], "isError": True}
    return {"content": [{"type": "weird", "data": "x"}], "isError": False}

for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    m = json.loads(line)
    meth, mid = m.get("method"), m.get("id")
    if meth == "initialize":
        write({"jsonrpc": "2.0", "id": mid,
               "result": {"protocolVersion": "2024-11-05",
                          "capabilities": {"tools": {}},
                          "serverInfo": {"name": "fake", "version": "1"}}})
    elif meth == "notifications/initialized":
        pass
    elif meth == "tools/list":
        write({"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}})
    elif meth == "tools/call":
        nm = (m.get("params") or {}).get("name")
        write({"jsonrpc": "2.0", "id": mid,
               "result": res(nm if nm else "")})
'''


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _srv():
    d = tempfile.mkdtemp(prefix="mcpct-")
    p = os.path.join(d, "s.py")
    with open(p, "w", encoding="utf-8") as f:
        f.write(FAKE)
    return p


# ── 1. 纯函数：content -> 文本 ───────────────────────
def t1_pure():
    print("[1] _content_to_text：text/image/audio/resource/空/未知")
    out = _content_to_text([{"type": "text", "text": "a"},
                            {"type": "text", "text": "b"}])
    check("多段 text 换行拼接", out == "a\nb", out)
    img = _content_to_text([{"type": "image", "mimeType": "image/png",
                             "data": "Q" * 5000}])
    check("image 只给描述", img.startswith("[图片 image/png") and "未内联" in img,
          img[:80])
    check("image 不泄露 base64", "Q" * 100 not in img, img[:80])
    aud = _content_to_text([{"type": "audio", "data": "A" * 100}])
    check("audio 只给描述", "[音频" in aud and "未内联" in aud, aud)
    rt = _content_to_text([{"type": "resource", "resource": {
        "uri": "file:///a.txt", "text": "内容"}}])
    check("resource 文本展开", "file:///a.txt" in rt and "内容" in rt, rt)
    rb = _content_to_text([{"type": "resource", "resource": {
        "uri": "file:///b.bin", "mimeType": "application/octet-stream"}}])
    check("resource 二进制只报 uri/mime",
          "file:///b.bin" in rb and "二进制未展开" in rb, rb)
    check("未知类型不静默丢", "未展开" in _content_to_text([{"type": "weird"}]))
    check("空 content -> 空串", _content_to_text([]) == "")


# ── 2. 端到端：注册后调工具 ──────────────────────────
def t2_e2e():
    print("[2] 注册后调用：text+image/纯 image/resource/audio/空/isError/未知")
    cfg = {"mcp": {"enabled": True, "servers": [
        {"name": "ct", "command": sys.executable, "args": [_srv()]}]}}
    n, clients = register_mcp_tools(cfg, tool)
    try:
        check("注册工具", n >= 8, n)
        mix = execute("mcp_ct_mix", {}, _trusted=True)
        check("混合内容有 text", "hello" in mix, mix[:120])
        check("混合内容有图片描述", "[图片 image/png" in mix, mix[:200])
        check("混合内容不内联 base64", "QUJDQUJD" not in mix, mix[:120])
        img = execute("mcp_ct_image_only", {}, _trusted=True)
        check("纯图片不空", img.startswith("[图片"), img[:80])
        rt = execute("mcp_ct_res_text", {}, _trusted=True)
        check("资源文本", "文件内容" in rt, rt)
        rb = execute("mcp_ct_res_bin", {}, _trusted=True)
        check("资源二进制", "file:///b.bin" in rb, rb)
        au = execute("mcp_ct_audio", {}, _trusted=True)
        check("音频描述", "[音频" in au, au[:80])
        em = execute("mcp_ct_empty", {}, _trusted=True)
        check("空结果兜底", em == "(空结果)", em)
        er = execute("mcp_ct_err_image", {}, _trusted=True)
        check("isError 带前缀", er.startswith("[MCP 错误]") and "失败原因" in er,
              er[:120])
        we = execute("mcp_ct_weird", {}, _trusted=True)
        check("未知类型有说明", "未展开" in we, we)
    finally:
        for c in clients:
            c.stop()


def main():
    print("[*] MCP 非文本工具结果（离线）")
    t1_pure()
    t2_e2e()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("MCP 非文本工具结果测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
