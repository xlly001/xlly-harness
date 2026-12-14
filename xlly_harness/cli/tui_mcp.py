# -*- coding: utf-8 -*-
"""TUI MCP 服务器管理面板：启用/停用、新增、编辑、删除。

[2026-10-26 第七刀] 从 `tui_loop.py` 整段迁入（182 行）：这簇功能自带
「一行配置」解析器、写回与确认框，和通用对话循环耦合很弱；独立成 Mixin
后 `tui_loop.py` 落到 5400 行以内，行为逐字不变。

依赖约定：方法跑在 `tui_loop.App` 上（`st / _cfg_get / _config_set /
_notice / _mcp_edit`），写配置一律经 `_config_set`（客户端封装），
本模块不直连 HTTP。
"""
from __future__ import annotations


class McpMixin:
    def _open_mcp(self):
        """MCP 服务器：启用/停用 + 新增/编辑/删除（写回服务端 config.toml）。"""
        cfg = self._cfg_get() or {}
        mcp = cfg.get("mcp") if isinstance(cfg.get("mcp"), dict) else {}
        enabled = bool(mcp.get("enabled"))
        servers = mcp.get("servers") or []
        items = [{"label": "MCP：%s" % ("已启用" if enabled else "未启用"),
                  "note": "Enter 切换启用/停用", "_mcp_act": "toggle",
                  "_on": enabled}]
        items.append({"label": "＋ 新增服务器", "note": "Enter 输入一行配置",
                      "_mcp_act": "add"})
        for i, s in enumerate(servers):
            if isinstance(s, dict):
                name = str(s.get("name") or s.get("id") or "?")
                cmd = " ".join([str(s.get("command") or "")]
                               + [str(a) for a in (s.get("args") or [])]).strip()
                note = cmd or str(s.get("url") or "")
            else:
                name, note = str(s), ""
            items.append({"label": "  • " + name, "note": note,
                          "_mcp_act": "edit", "_idx": i})
        if not servers:
            items.append({"label": "  （未配置 MCP 服务器）",
                          "note": "config.toml [mcp] servers = [...]"})
        items.append({"label": "提示",
                      "note": "改配置后重启后端才会注册工具；Del 删除选中服务器"})
        items.append({"label": "刷新 MCP", "note": "重新读取配置",
                      "_refresh": "mcp"})
        self.st.dialog = {"kind": "mcp", "title": "MCP 服务器",
                          "items": items, "all": list(items), "sel": 0,
                          "filter": "", "hint": "Enter 操作 · Del 删除 · Esc 关闭"}
        self.dirty = True

    @staticmethod
    def _split_mcp_kv(spec):
        """把 `name=foo command=bar args=a b url="x y"` 拆成 [(k, v, quoted), ...]。

        支持双引号值（值里可含空格）；无引号值到下一个空白为止。
        quoted 标记该值是否原本被引号包裹（args 用它区分"单 token 带空格"
        还是"按空白切成多个 token"）。
        """
        out, i, n = [], 0, len(spec)
        while i < n:
            while i < n and spec[i].isspace():
                i += 1
            if i >= n:
                break
            eq = spec.find("=", i)
            if eq < 0:
                break
            key = spec[i:eq].strip()
            i = eq + 1
            if key == "args":
                # [2026-10-26 补·TUI 功能 backlog] args 吃掉整行剩余（尊重引号），
                # 交给 _parse_mcp_spec 按空白切分；因此「一行配置」里 args 必须放最后。
                rest = spec[i:]
                q = rest[0] if rest[:1] in ("'", '"') else None
                if q:
                    j = rest.rfind(q)
                    if j > 0:
                        out.append((key, rest[1:j], True))
                        break
                out.append((key, rest.strip(), False))
                break
            if i < n and spec[i] in ("'", '"'):
                q = spec[i]
                j = spec.find(q, i + 1)
                if j < 0:
                    out.append((key, spec[i + 1:], True))
                    break
                out.append((key, spec[i + 1:j], True))
                i = j + 1
            else:
                j = i
                while j < n and not spec[j].isspace():
                    j += 1
                out.append((key, spec[i:j], False))
                i = j
        return out

    def _parse_mcp_spec(self, spec):
        """解析一行 MCP 配置 -> (ok, server_dict, err_msg)。"""
        d, env = {}, {}
        for k, v, q in self._split_mcp_kv(str(spec or "")):
            if k == "name":
                d["name"] = v
            elif k == "command":
                d["command"] = v
            elif k == "args":
                # 引号值 = 单个 token（内部可含空格）；无引号 = 按空白切多个
                d["args"] = [v] if q else (v.split() if v else [])
            elif k == "url":
                d["url"] = v
            elif k.startswith("env."):
                env[k[4:]] = v
        if not d.get("name"):
            return False, {}, "缺少 name="
        if not d.get("command") and not d.get("url"):
            return False, {}, "需要 command= 或 url="
        if env:
            d["env"] = env
        return True, d, ""

    def _mcp_toggle_enabled(self, on):
        """切换 MCP 总开关（写回服务端 config.toml 的 mcp.enabled）。"""
        if self._config_set("mcp.enabled", bool(on)):
            self._open_mcp()
        else:
            self._notice("MCP 开关未保存")

    def _mcp_begin_edit(self, idx):
        """进入 MCP 服务器的「一行配置」输入模式（复用 composer 输入框）。"""
        cfg = self._cfg_get() or {}
        mcp = cfg.get("mcp") if isinstance(cfg.get("mcp"), dict) else {}
        servers = mcp.get("servers") or []
        spec = ""
        if isinstance(idx, int) and 0 <= idx < len(servers):
            s = servers[idx]
            if not isinstance(s, dict):
                s = {"name": str(s)}
            parts = ["name=%s" % s.get("name", "")]
            if s.get("command"):
                parts.append("command=%s" % s.get("command"))
            if s.get("url"):
                parts.append("url=%s" % s.get("url"))
            for k, v in (s.get("env") or {}).items():
                parts.append("env.%s=%s" % (k, v))
            # args 必须放最后（解析器吃整行剩余），所以 env 之后再拼
            if s.get("args"):
                parts.append("args=%s" % " ".join(str(a) for a in s.get("args")))
            spec = " ".join(parts)
        self._mcp_edit = {"mode": "edit" if isinstance(idx, int) else "add",
                          "idx": idx}
        self.st.dialog = None
        self.st.composer = spec
        self.st.cur = len(spec)
        self._notice("输入一行：name=NAME command=CMD args=A B url=URL；"
                     "Enter 保存 · Esc 取消")
        self.dirty = True

    def _mcp_commit_edit(self):
        """提交 MCP 服务器编辑：解析并整体写回 mcp.servers。"""
        edit = getattr(self, "_mcp_edit", None) or {}
        mode, idx = edit.get("mode"), edit.get("idx")
        ok, server, err = self._parse_mcp_spec(self.st.composer)
        if not ok:
            self._notice("MCP 格式错误：%s" % err)
            return
        cfg = self._cfg_get() or {}
        mcp = cfg.get("mcp") if isinstance(cfg.get("mcp"), dict) else {}
        # [2026-10-28] 走 as_list：配置里若是字符串（历史坏文件 "[]"），
        # list("[]") 会拆成两个字符的列表再被写回，MCP 配置就彻底坏了。
        from ..config_loader import as_list
        servers = as_list(mcp.get("servers"))
        if mode == "edit" and isinstance(idx, int) and 0 <= idx < len(servers):
            servers[idx] = server
        else:
            servers.append(server)
        if self._config_set("mcp.servers", servers):
            self._notice("已%s服务器 %s"
                         % ("更新" if mode == "edit" else "新增",
                            server.get("name")))
        self._mcp_edit = None
        self.st.composer, self.st.cur = "", 0
        self._open_mcp()

    def _mcp_confirm_delete(self, idx):
        """删除 MCP 服务器前的确认对话框。"""
        cfg = self._cfg_get() or {}
        mcp = cfg.get("mcp") if isinstance(cfg.get("mcp"), dict) else {}
        servers = mcp.get("servers") or []
        if not (isinstance(idx, int) and 0 <= idx < len(servers)):
            self._notice("服务器不存在")
            return
        s = servers[idx]
        name = str(s.get("name") if isinstance(s, dict) else s)
        items = [{"label": "删除 %s" % name, "note": "不可恢复",
                  "_mcp_del": idx},
                 {"label": "取消", "note": "返回 MCP 列表"}]
        self.st.dialog = {"kind": "confirm_mcp_del",
                          "title": "删除 MCP 服务器",
                          "items": items, "all": list(items), "sel": 0,
                          "filter": "", "hint": "Enter 确认 · Esc 取消"}
        self.dirty = True
