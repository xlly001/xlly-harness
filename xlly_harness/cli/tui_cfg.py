# -*- coding: utf-8 -*-
"""TUI 配置读写簇：配置键读写、设置页两级导航、配置一览页。

[2026-10-27 · 0.44.2 第二十一刀] 从 `cli/tui_loop.py` 整段迁出，行为逐字不变：
  `_cfg_val` / `_config_set_bg` / `_config_set` / `_fold_slash_items` /
  `_open_slash_group` / `_open_slash_back` / `_open_config`。

这一簇是「配置这件事」的唯一入口：
  · `_config_set`  —— 写单个键（`POST /v1/web/config/set`），失败如实提示，
    敏感键（api_key/token/secret…）**不回显明文**；成功后立刻失效快照并
    同步设置面板；
  · `_config_set_bg` —— 显示/折叠类开关走后台线程，不阻塞主线程；
  · `_cfg_val` —— 读一个点分路径的当前值；
  · `_fold_slash_items` / `_open_slash_group` / `_open_slash_back` —— 设置面板
    「组列表 ↔ 组子页」的折叠与换页；
  · `_open_config` —— 只读的配置一览（与 /status 同源）。

`_palette_click_index`（候选行命中）不属于配置，留在 `tui_loop`。

依赖说明：本簇**不需要** `V`（不渲染、不算几何）；`threading` 仍在
`_config_set_bg` 方法体内导入，保持原样、避免顶层拉起线程模块。
因此顶层只有 `from __future__`，是比其它 mixin 更轻的叶子。
"""
from __future__ import annotations


class CfgMixin:
    """配置键读写、设置页两级导航、配置一览页。"""

    def _cfg_val(self, path):
        cur = self._cfg_get()
        for p in str(path).split("."):
            if not isinstance(cur, dict):
                return None
            cur = cur.get(p)
        return cur

    def _config_set_bg(self, path, value):
        """后台写配置：折叠/显示类开关不阻塞主线程（HTTP 往返移到线程）。

        [A-05] 失败不再静默吞掉（以前只 `pass`，用户以为设置生效了）：
          1. 后台先重试一次，瞬时网络错误通常能过；
          2. 仍失败则把内存态回滚到写入前的值，界面与落盘状态保持一致；
          3. 通过 `warning` 事件在对话里留一条**持久**告警（不是会消失的
             hint），并写明可在设置里再切换一次重试。
        """
        if self.client is None:
            return
        _leaf = str(path).rsplit(".", 1)[-1]
        _old = self._cfg_pref_old(path, value)

        def _w():
            _err = ""
            for _attempt in (0, 1):
                try:
                    _r = self.client.web_config_set({str(path): value})
                    # 服务端也可能用 {"error": ...} 拒绝而不抛异常，同 `_config_set`。
                    if isinstance(_r, dict) and _r.get("error"):
                        raise RuntimeError(str(_r.get("error")))
                    self._cfg = None
                    return
                except Exception as e:                   # noqa: BLE001
                    _err = str(e) or e.__class__.__name__
            self._ui_pref_write_failed(path, _leaf, value, _old, _err)
        try:
            import threading
            threading.Thread(target=_w, daemon=True).start()
        except Exception as e:                           # noqa: BLE001
            self._ui_pref_write_failed(path, _leaf, value, _old, str(e))

    def _cfg_pref_old(self, path, value):
        """写入前的旧值：优先读配置快照，快照没有时按布尔开关取反。"""
        cur = getattr(self, "_cfg", None)
        for p in str(path).split("."):
            if not isinstance(cur, dict):
                cur = None
                break
            cur = cur.get(p)
        if isinstance(cur, bool):
            return cur
        if isinstance(value, bool):
            return not value
        return None

    def _ui_pref_write_failed(self, path, leaf, value, old, err):
        """[A-05] 偏好写失败：回滚内存态 + 留下一条可见、可恢复的告警。"""
        # 局部导入：保持本模块顶层只有 `from __future__` 的轻量叶子约定。
        from .tui_i18n import t
        st = getattr(self, "st", None)
        # 只在界面仍停在失败的那个值上才回滚：期间用户又切过就别拿旧值盖掉。
        if (st is not None and old is not None and hasattr(st, leaf)
                and getattr(st, leaf, None) == value):
            try:
                setattr(st, leaf, old)
            except Exception:                            # noqa: BLE001
                pass
        if isinstance(old, bool):
            _old_txt = t("ui.pref.value.on" if old else "ui.pref.value.off")
        else:
            _old_txt = "-" if old is None else str(old)
        msg = t("ui.pref.save_failed", path=str(path), old=_old_txt,
                err=str(err or "?"))
        _q = getattr(self, "events", None)
        if _q is not None:
            _q.put(("warning", {"text": msg}))
        else:
            try:
                self._notice(msg)
            except Exception:                            # noqa: BLE001
                pass
        try:
            self.dirty = True
        except Exception:                                # noqa: BLE001
            pass

    def _config_set(self, path, value, quiet=False):
        """写单个配置键（POST /v1/web/config/set），失败如实提示、不假装成功。"""
        if self.client is None:
            if not quiet:
                self._notice("后端未连接，改不了配置")
            return False
        try:
            r = self.client.web_config_set({str(path): value})
            if isinstance(r, dict) and r.get("error"):
                raise RuntimeError(str(r.get("error")))
        except Exception as e:                               # noqa: BLE001
            if not quiet:
                self._notice("写入配置失败：%s" % e)
            return False
        # 快照必须立刻失效：面板/状态条要显示新值，不能靠 refresh_now 内部的
        # 清理（那一步在 reload_cfg=False 时不做，且被替换成桩时也不该丢语义）。
        self._cfg = None
        # [2026-10-28 空壳修] 换行宽度 / 显示类配置在 statusbar 里有进程级缓存，
        # 写完必须清掉，否则「设置里改了宽度，界面宽度不变」。
        try:
            from . import statusbar as _sb
            _sb.invalidate_wrap_cache()
        except Exception:                                    # noqa: BLE001
            pass
        # [2026-10-26 用户反馈「保存的配置过了好长时间才生效」] 设置面板里写完
        # 立即同步界面状态（见 tui_status.refresh_now）。
        if isinstance(self.st.dialog, dict) and (
                self.st.dialog.get("kind") in ("slash", "setting")):
            self.refresh_now(reload_cfg=False)
        if not quiet:
            # [2026-10-26 用户硬约束「密钥不许明文回显」] 设置面板内改 key 时，
            # 原来这句「已更新 openai.api_key = sk-xxx」会把明文写进对话记录
            # （可被复制/截图/进历史），敏感键一律只报「已设置」。
            _tail = str(path).split(".")[-1].lower()
            if _tail in ("api_key", "apikey", "key", "password",
                         "token", "secret"):
                self._notice("已更新 %s（已设置，不回显）" % path)
            else:
                self._notice("已更新 %s = %s" % (path, value))
        self.dirty = True
        return True

    def _fold_slash_items(self, items):
        """设置页分组折叠：返回只含展开组子项的列表（保留组标题）。"""
        folded = set(getattr(self, "_slash_folded", set()) or set())
        out, hidden = [], False
        for it in items:
            if it.get("_header"):
                hidden = str(it.get("label") or "") in folded
                out.append(it)
            elif not hidden:
                out.append(it)
        return out

    def _open_slash_group(self, it):
        """组列表页 → 组子页：换 dialog items 为该组全部设置项。"""
        _g = str(it.get("_group") or "")
        _gi = (self._slash_groups or {}).get(_g)
        if not _gi:
            return
        self._slash_group_now = _g
        _shown = [{"label": "← 返回设置", "_back": True,
                   "note": "全部组", "kw": "back 返回 设置 全部"}] + list(_gi)
        dlg = self.st.dialog
        if isinstance(dlg, dict):
            _sel = next((i for i, it in enumerate(_shown)
                         if not it.get("_back")), 0)
            dlg.update({"items": _shown, "all": list(_shown),
                        "filter": "", "sel": _sel,
                        "title": "设置 · %s" % _g, "_group_path": _g})
        self.dirty = True

    def _open_slash_back(self, it):
        """组子页 → 组列表页。"""
        self._slash_group_now = ""
        dlg = self.st.dialog
        _top = list(getattr(self, "_slash_top", None) or [])
        if isinstance(dlg, dict):
            dlg.update({"items": _top, "all": list(_top),
                        "filter": "", "sel": 0, "title": "设置"})
            dlg.pop("_group_path", None)
        self.dirty = True

    def _open_config(self):
        """配置一览：版本/模型/会话/上下文/显示开关/后端，和 /status 同源。"""
        st = self.st
        d = {}
        if self.client is not None:
            try:
                d = self.client.status(retries=0) or {}
            except Exception:                                # noqa: BLE001
                d = {}
        rows = [
            ("版本", str(d.get("version") or "?")),
            ("模型", str(d.get("model") or st.model or "?")),
            ("提供方", str(d.get("provider") or "?")),
            ("会话", str(d.get("session") or st.session or "?")),
            ("工作目录", str(st.cwd or "?")),
        ]
        if getattr(st, "branch", ""):
            rows.append(("Git 分支", str(st.branch)))
        ctx = d.get("ctx") or {}
        if isinstance(ctx, dict) and ctx:
            rows.append(("上下文", "%s 字符 · %.0f%% · 预算 %s" % (
                ctx.get("chars", 0), float(ctx.get("ratio") or 0),
                ctx.get("budget", "?"))))
        rows.extend([
            ("思考显示", "展开" if st.show_thinking else "折叠（Ctrl+T）"),
            ("工具详情", "展开" if st.show_tool_detail else "折叠（Ctrl+O）"),
            ("侧栏", "开" if st.sidebar else "关（Ctrl+X B）"),
            ("后端", "已连接" if st.connected else "未连接"),
        ])
        if d.get("data_root"):
            rows.append(("数据根", str(d.get("data_root"))))
        items = [{"label": a, "note": b} for a, b in rows]
        self.st.dialog = {"kind": "config", "title": "配置", "items": items,
                          "all": list(items), "sel": 0, "filter": "",
                          "hint": "Esc 关闭"}
        self.dirty = True
