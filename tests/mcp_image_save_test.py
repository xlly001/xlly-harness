# -*- coding: utf-8 -*-
"""MCP 图片结果落盘回归（2026-11-03）。

口径
----
· 工具调用路径（save_images=True）把 image content 写到
  `<数据根>/tool_out/mcp_images/`，描述里给路径（供 see_image 用）；
· 用 sha1 去重、文件名含 server_tool 前缀、扩展名按 mime；
· base64 永不进上下文；坏 base64 / 超 4MB / 空 -> 回落「未内联」描述；
· 纯函数调用（save_images=False）不落盘（doctor/测试可安全调用）。
"""
import base64
import io
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-mcpimg-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness import config  # noqa: E402
from xlly_harness.mcp.tools import (_content_to_text, _save_image,  # noqa: E402
                                    register_mcp_tools)
from xlly_harness.tools.registry import execute, tool  # noqa: E402

FAILS = []

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x01\x02" * 40


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _abs(rel):
    return os.path.join(config.ROOT_DIR, rel.replace("/", os.sep))


# ── 1. 落盘与去重 ────────────────────────────────────
def t1_save():
    print("[1] _save_image：落盘/字节一致/sha1 去重/坏 base64/超限")
    data = base64.b64encode(PNG).decode()
    rel = _save_image(data, "image/png", "srv_shot")
    check("返回相对路径", bool(rel) and rel.startswith("tool_out/mcp_images/"), rel)
    p = _abs(rel) if rel else ""
    check("文件存在", bool(p) and os.path.isfile(p), p)
    check("字节一致", bool(p) and open(p, "rb").read() == PNG)
    check("文件名带 hint 与 png", "srv_shot" in rel and rel.endswith(".png"), rel)
    check("同图二次调用去重", _save_image(data, "image/png", "srv_shot") == rel)
    check("坏 base64 返回空", _save_image("%%%notbase64", "image/png", "s") == "")
    big = base64.b64encode(b"x" * (4 * 1024 * 1024 + 10)).decode()
    check("超 4MB 不落盘", _save_image(big, "image/png", "s") == "")


# ── 2. 纯函数描述 vs 工具路径描述 ────────────────────
def t2_content():
    print("[2] _content_to_text：纯函数不落盘；工具路径给已保存路径")
    data = base64.b64encode(PNG).decode()
    c = [{"type": "image", "mimeType": "image/png", "data": data}]
    plain = _content_to_text(c)
    check("纯函数给未内联描述", "未内联" in plain and data[:20] not in plain, plain)
    saved = _content_to_text(c, save_images=True, hint="srv_shot")
    check("工具路径给已保存", "已保存" in saved and "tool_out/mcp_images/" in saved,
          saved)
    check("仍未泄露 base64", data not in saved, saved[:120])
    before = len([f for f in os.listdir(os.path.join(config.ROOT_DIR,
                                                     "tool_out", "mcp_images"))
                  if f.endswith(".png")])
    _content_to_text(c)
    after = len([f for f in os.listdir(os.path.join(config.ROOT_DIR,
                                                    "tool_out", "mcp_images"))
                 if f.endswith(".png")])
    check("纯函数调用不新增文件", before == after, (before, after))


# ── 3. 端到端：外部 server 返回图片 ─────────────────
def t3_e2e():
    print("[3] 注册后调用：输出含已保存路径，文件是真的")
    fake = os.path.join(tempfile.mkdtemp(prefix="mcpimg-srv-"), "s.py")
    b64 = base64.b64encode(PNG).decode()
    with open(fake, "w", encoding="utf-8") as f:
        f.write(
            "import json,sys\n"
            "sys.stdin.reconfigure(encoding='utf-8')\n"
            "sys.stdout.reconfigure(encoding='utf-8')\n"
            "TOOLS=[{'name':'shot','inputSchema':{'type':'object'}}]\n"
            "for line in sys.stdin:\n"
            "    m=json.loads(line); meth=m.get('method'); mid=m.get('id')\n"
            "    if meth=='initialize':\n"
            "        print(json.dumps({'jsonrpc':'2.0','id':mid,'result':"
            "{'protocolVersion':'2024-11-05','capabilities':{},"
            "'serverInfo':{'name':'img'}}}),flush=True)\n"
            "    elif meth=='tools/list':\n"
            "        print(json.dumps({'jsonrpc':'2.0','id':mid,"
            "'result':{'tools':TOOLS}}),flush=True)\n"
            "    elif meth=='tools/call':\n"
            "        print(json.dumps({'jsonrpc':'2.0','id':mid,'result':"
            "{'content':[{'type':'image','mimeType':'image/png',"
            "'data':%r}]}}),flush=True)\n" % b64)
    cfg = {"mcp": {"enabled": True, "servers": [
        {"name": "img", "command": sys.executable, "args": [fake]}]}}
    n, clients = register_mcp_tools(cfg, tool)
    try:
        out = execute("mcp_img_shot", {}, _trusted=True)
        check("输出含已保存", "已保存" in out, out[:160])
        check("输出含路径", "tool_out/mcp_images/" in out, out[:160])
        rel = out.split("已保存: ", 1)[1].split("（", 1)[0].strip()
        p = _abs(rel)
        check("文件存在且字节一致", os.path.isfile(p)
              and open(p, "rb").read() == PNG, p)
    finally:
        for c in clients:
            c.stop()


def main():
    print("[*] MCP 图片结果落盘（离线）")
    t1_save()
    t2_content()
    t3_e2e()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("MCP 图片结果落盘测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
