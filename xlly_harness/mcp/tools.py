import os
import re
import sys

from .stdio import MCPStdioClient
from .. import logger

#: 本进程已注册的 MCP 客户端（供 /v1/status 与 doctor 观测；只读快照用）
_CLIENTS = []


def mcp_status():
    """运行期 MCP 快照（不含敏感信息）：是否启用/连接数/工具数/放行清单。"""
    clients = list(_CLIENTS)
    connected = [c for c in clients if not getattr(c, "_dead", False)]
    return {
        "enabled": bool(clients),
        "servers": len(clients),
        "connected": len(connected),
        "tools": sum(len(getattr(c, "tools", []) or []) for c in clients),
        "names": [getattr(c, "name", "?") for c in clients],
        "allowlist": bool(os.environ.get("XLLY_MCP_ALLOW", "").strip()),
    }


def _make_caller(client, original_name):
    def _call(**kwargs):
        try:
            r = client.call_tool(original_name, kwargs)
        except Exception as e:
            # [2026-11-03] 只对「连接已断开」做一次自动重连：超时可能是工具真的
            # 慢，重启 server 反而丢状态，不在这里处理。重连失败/重试仍失败都
            # 直接返回错误（不无限重试、不掩盖失败）。
            if "断开" not in str(e):
                return f"[MCP 错误] {e}"
            try:
                client.restart()
            except Exception as e2:
                return f"[MCP 错误] {e}（已尝试重连 1 次，重连失败：{e2}）"
            try:
                r = client.call_tool(original_name, kwargs)
            except Exception as e3:
                return f"[MCP 错误] 重连后仍失败（不再重试）：{e3}"
        if not isinstance(r, dict):
            return str(r)
        body = _content_to_text(r.get("content") or [], save_images=True,
                                hint="%s_%s" % (getattr(client, "name", "mcp"),
                                                original_name))
        if not body:
            body = "(空结果)"
        if r.get("isError"):
            return "[MCP 错误] " + body
        return body
    return _call


MAX_IMAGE_BYTES = 4 * 1024 * 1024
_IMG_EXT = {"image/png": "png", "image/jpeg": "jpg", "image/jpg": "jpg",
            "image/webp": "webp", "image/gif": "gif", "image/bmp": "bmp"}


def _save_image(data_b64, mime, hint=""):
    """把 MCP image content 落地到 <数据根>/tool_out/mcp_images/（≤4MB）。

    返回相对数据根的路径（见 see_image 工具口径）；失败/超限/坏 base64 返回 ""，
    调用方回落成「未内联」描述。图片不塞进上下文是硬约束。
    """
    import base64
    import hashlib
    import tempfile

    from .. import config
    try:
        raw = base64.b64decode(str(data_b64 or ""), validate=False)
    except Exception as e:                                   # noqa: BLE001
        from ..quiet import note as _qnote
        _qnote(e, "mcp/tools._save_image/decode")
        return ""
    if not raw or len(raw) > MAX_IMAGE_BYTES:
        return ""
    ext = _IMG_EXT.get(str(mime or "").lower(), "bin")
    root = os.path.join(config.ROOT_DIR, "tool_out", "mcp_images")
    try:
        os.makedirs(root, exist_ok=True)
    except OSError:
        return ""
    name = "%s_%s.%s" % (_safe_name(hint)[:40] or "mcp",
                         hashlib.sha1(raw).hexdigest()[:12], ext)
    path = os.path.join(root, name)
    if os.path.isfile(path):
        return os.path.relpath(path, config.ROOT_DIR).replace("\\", "/")
    try:
        fd, tmp = tempfile.mkstemp(prefix=".tmp-mcpimg-", dir=root)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except Exception:
            try:
                os.remove(tmp)
            except OSError:
                pass
            return ""
    except Exception:                                        # noqa: BLE001
        return ""
    return os.path.relpath(path, config.ROOT_DIR).replace("\\", "/")


def _content_to_text(content, save_images=False, hint=""):
    """MCP tools/call 的 content[] -> 可读文本。

    [2026-11-03] 非文本内容（image/audio/resource）此前被静默丢弃；现在给
    **描述而不是内联**：base64 动辄几百 KB，塞进上下文会直接挤爆预算。
    image 在工具调用路径下（save_images=True）会落盘到 tool_out/mcp_images/
    并把路径写进描述（模型可再用 see_image 查看）；纯函数调用不落盘。
    """
    parts = []
    for c in content or []:
        if not isinstance(c, dict):
            parts.append(str(c))
            continue
        typ = str(c.get("type") or "")
        if typ == "text" or (not typ and c.get("text") is not None):
            parts.append(str(c.get("text") or ""))
        elif typ == "image":
            data = str(c.get("data") or "")
            mime = str(c.get("mimeType") or "image/*")
            saved = _save_image(data, mime, hint) if save_images else ""
            if saved:
                parts.append("[图片 %s 已保存: %s（可用 see_image 查看）]"
                             % (mime, saved))
            else:
                parts.append("[图片 %s，%d 字符 base64，未内联]" % (mime, len(data)))
        elif typ == "audio":
            data = str(c.get("data") or "")
            parts.append("[音频 %s，%d 字符 base64，未内联]"
                         % (c.get("mimeType") or "audio/*", len(data)))
        elif typ == "resource":
            res = c.get("resource") if isinstance(c.get("resource"), dict) else {}
            uri = str(res.get("uri") or c.get("uri") or "")
            mime = str(res.get("mimeType") or c.get("mimeType") or "")
            txt = res.get("text") if res else c.get("text")
            if txt is not None:
                parts.append("[资源 %s]\n%s" % (uri or "(无 uri)", str(txt)[:2000]))
            else:
                parts.append("[资源 %s（%s，二进制未展开）]"
                             % (uri or "(无 uri)", mime or "unknown"))
        else:
            parts.append("[%s 内容未展开]" % (typ or "未知类型"))
    return "\n".join(p for p in parts if p)


MAX_RESOURCES = 60
MAX_RESOURCE_CHARS = 8000


def _safe_name(name):
    """工具名安全化：非 [A-Za-z0-9_] 一律换成 _，去掉首尾下划线。"""
    s = re.sub(r"[^A-Za-z0-9_]", "_", str(name or ""))
    return s.strip("_") or "mcp"


def _make_resources_list(cli):
    def _call(**kwargs):
        try:
            items = cli.list_resources()
        except Exception as e:
            return f"[MCP 错误] 列资源失败：{e}"
        if not items:
            return "(该 server 没有资源)"
        lines = []
        for x in items[:MAX_RESOURCES]:
            if not isinstance(x, dict):
                continue
            lines.append("%s\t%s\t%s"
                         % (x.get("uri") or "", x.get("name") or "",
                            x.get("mimeType") or ""))
        if len(items) > MAX_RESOURCES:
            lines.append("…（还有 %d 个资源）" % (len(items) - MAX_RESOURCES))
        return "\n".join(lines) or "(该 server 没有资源)"
    return _call


def _make_resource_read(cli):
    """资源读取：文本拼接；超长截断；blob 只报大小不展开（防上下文被塞爆）。"""
    def _call(**kwargs):
        uri = str(kwargs.get("uri") or "").strip()
        if not uri:
            return "[MCP 错误] 需要 uri"
        try:
            r = cli.read_resource(uri)
        except Exception as e:
            return f"[MCP 错误] 读资源失败：{e}"
        contents = (r or {}).get("contents") or []
        parts = []
        for c in contents:
            if not isinstance(c, dict):
                continue
            if c.get("text") is not None:
                parts.append(str(c.get("text")))
            else:
                blob = c.get("blob")
                parts.append("(二进制资源 %s，%d 字符，未展开)"
                             % (c.get("mimeType") or "unknown",
                                len(str(blob or ""))))
        out = "\n".join(parts)
        if len(out) > MAX_RESOURCE_CHARS:
            out = out[:MAX_RESOURCE_CHARS] + "\n…（资源内容已截断）"
        return out or "(空资源)"
    return _call


MAX_PROMPTS = 40
MAX_PROMPT_CHARS = 8000


def _make_prompts_list(cli):
    def _call(**kwargs):
        try:
            items = cli.list_prompts()
        except Exception as e:
            return f"[MCP 错误] 列提示模板失败：{e}"
        if not items:
            return "(该 server 没有提示模板)"
        lines = []
        for x in items[:MAX_PROMPTS]:
            if not isinstance(x, dict):
                continue
            args = ",".join(a.get("name", "") for a in (x.get("arguments") or [])
                            if isinstance(a, dict))
            lines.append("%s\t%s%s" % (x.get("name") or "",
                                       x.get("description") or "",
                                       ("\t参数：" + args) if args else ""))
        if len(items) > MAX_PROMPTS:
            lines.append("…（还有 %d 个提示模板）" % (len(items) - MAX_PROMPTS))
        return "\n".join(lines) or "(该 server 没有提示模板)"
    return _call


def _make_prompt_get(cli):
    """取提示模板：messages 按角色拼文本；超长截断。参数错误给可读文案。"""
    def _call(**kwargs):
        name = str(kwargs.get("name") or "").strip()
        if not name:
            return "[MCP 错误] 需要 name（提示模板名）"
        args = kwargs.get("arguments")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            return "[MCP 错误] arguments 必须是对象（键值对）"
        try:
            r = cli.get_prompt(name, args)
        except Exception as e:
            return f"[MCP 错误] 取提示模板失败：{e}"
        parts = []
        for m in (r or {}).get("messages") or []:
            if not isinstance(m, dict):
                continue
            c = m.get("content")
            if isinstance(c, dict) and c.get("text") is not None:
                parts.append("[%s] %s" % (m.get("role") or "?", c.get("text")))
            elif isinstance(c, str):
                parts.append("[%s] %s" % (m.get("role") or "?", c))
        out = "\n\n".join(parts)
        if len(out) > MAX_PROMPT_CHARS:
            out = out[:MAX_PROMPT_CHARS] + "\n…（提示模板已截断）"
        return out or "(空提示模板)"
    return _call


def register_mcp_tools(cfg, tool_decorator):
    # [2026-11-03] 服务器列表统一走 client.load_servers（enabled 门禁 + servers 口径
    # 只留一处；此前后者被 triaged 成"重复实现"，测试一碰就报清单过时）。
    from .client import load_servers
    servers = load_servers(cfg)
    if not servers:
        return 0, []

    clients = []
    count = 0
    used_names = set()
    seen_servers = set()

    for spec in servers:
        name = spec.get("name", "mcp")
        cmd = spec.get("command")
        args = spec.get("args") or []
        env = spec.get("env") or {}
        if not cmd:
            logger.log(f"MCP {name}: 未指定 command")
            continue
        # 消毒后同名的 server 直接跳过（不启动子进程、不注册半套工具）。
        skey = _safe_name(name)
        if skey in seen_servers:
            logger.log(f"MCP server 名冲突（消毒后 {skey}），跳过：{name}")
            continue
        seen_servers.add(skey)

        try:
            cli = MCPStdioClient(name, cmd, args, env).start()
            clients.append(cli)
        except Exception as e:
            logger.log(f"MCP {name} 启动失败：{e}")
            sys.stderr.write(f"  ! MCP [{name}] 启动失败：{e}\n")
            continue

        tool_count = 0
        base = f"mcp_{_safe_name(name)}"
        for t in cli.tools:
            tname = t.get("name", "")
            if not tname:
                continue
            local_name = f"{base}_{_safe_name(tname)}"
            if local_name in used_names:
                logger.log(f"MCP {name}/{tname} 工具名冲突，跳过：{local_name}")
                continue
            desc = t.get("description") or f"[MCP/{name}] {tname}"
            schema = t.get("inputSchema") or {}
            props = schema.get("properties") or {}
            required = schema.get("required") or []
            fn = _make_caller(cli, tname)
            try:
                tool_decorator(local_name, desc, props, required)(fn)
                used_names.add(local_name)
                count += 1
                tool_count += 1
            except Exception as e:
                logger.log(f"MCP {name}/{tname} 注册失败：{e}")

        sys.stderr.write(f"  MCP [{name}] 已连接（{tool_count} 个工具）\n")
        # [2026-11-03] resources 能力：声明了才注册两个只读工具（list / read）。
        caps = getattr(cli, "capabilities", None) or {}
        if isinstance(caps, dict) and "resources" in caps:
            n_res = f"{base}_resources"
            n_read = f"{base}_read_resource"
            if not ({n_res, n_read} & used_names):
                try:
                    tool_decorator(
                        n_res,
                        f"[MCP/{name}] 列出该 server 的资源（uri/name/mimeType）",
                        {}, [])(_make_resources_list(cli))
                    tool_decorator(
                        n_read,
                        f"[MCP/{name}] 读取一个资源（uri -> 文本；超长截断、二进制只报大小）",
                        {"uri": {"type": "string"}}, ["uri"])(
                        _make_resource_read(cli))
                    used_names.update({n_res, n_read})
                    count += 2
                    tool_count += 2
                except Exception as e:                       # noqa: BLE001
                    logger.log(f"MCP {name} resources 注册失败：{e}")
            else:
                logger.log(f"MCP {name} resources 工具名冲突，跳过")
        # [2026-11-03] prompts 能力：声明了才注册两个提示模板工具（list / get）。
        if isinstance(caps, dict) and "prompts" in caps:
            n_ls = f"{base}_prompts"
            n_get = f"{base}_get_prompt"
            if not ({n_ls, n_get} & used_names):
                try:
                    tool_decorator(
                        n_ls,
                        f"[MCP/{name}] 列出该 server 的提示模板（name/description/参数）",
                        {}, [])(_make_prompts_list(cli))
                    tool_decorator(
                        n_get,
                        f"[MCP/{name}] 取一个提示模板并渲染（name + arguments 键值对）",
                        {"name": {"type": "string"},
                         "arguments": {"type": "object"}}, ["name"])(
                        _make_prompt_get(cli))
                    used_names.update({n_ls, n_get})
                    count += 2
                    tool_count += 2
                except Exception as e:                       # noqa: BLE001
                    logger.log(f"MCP {name} prompts 注册失败：{e}")
            else:
                logger.log(f"MCP {name} prompts 工具名冲突，跳过")

    _CLIENTS.extend(clients)
    return count, clients
