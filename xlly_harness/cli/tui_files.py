# -*- coding: utf-8 -*-
"""TUI 文件/收藏/图片/健康检查（FilesMixin）。

[0.44.2 第十一刀] 从 `tui_loop.py` 整段迁出（9 个方法 / 210 行）：
收藏（模型 tab 的常用项）、文件引用面板、图片附件、健康检查 `/doctor`、
外部程序打开、默认文件清单。行为逐字不变，`App` 通过本 mixin 继承。

为什么选这一簇：它**不依赖 `tui_loop` 的任何模块级 helper**（不碰
`_git_branch` / `_ago_short` / `_decode_console`），只用到 `self.*` 与
`os/json/subprocess` 三个标准库 —— 是最安全的一刀。

纪律：
  · 不新增/改配置键；不发 HTTP（面板数据由 App 的 provider 注入）；
  · 失败一律 `_notice` / `_toast` 说出口，不静默（`_get_favorites` 读不到
    收藏属于"没有数据"的合理情形，保持原有的空列表语义）。
"""
from __future__ import annotations

import json
import os
import subprocess


class FilesMixin:

    def _fav_path(self):
        if self.favorites_file:
            return str(self.favorites_file)
        try:
            from .. import config as _C
            root = _C.ROOT_DIR
        except Exception:                                    # noqa: BLE001
            root = os.path.expanduser("~/.xlly_harness")
        return os.path.join(root, "tui_favorites.json")

    def _get_favorites(self):
        if self._favorites is not None:
            return list(self._favorites)
        data = None
        try:
            with open(self._fav_path(), encoding="utf-8") as f:
                data = json.load(f)
        except Exception:                                    # noqa: BLE001
            data = None
        if isinstance(data, list):
            self._favorites = [str(x) for x in data if str(x).strip()]
        else:
            self._favorites = []
        return list(self._favorites)

    def _save_favorites(self, names):
        self._favorites = [str(n) for n in names]
        # [2026-10-20 修·atomic_write_guard] 原来手写 tmp+replace 但缺 fsync，
        # 守卫判成"非原子写"（rename 可能先于数据落盘 -> 文件在、内容空）。
        # 全项目已有唯一正确实现，这里直接调它，别再抄一份。
        try:
            from ..utils.io import save_json
            ok, why = save_json(self._fav_path(), self._favorites, backup=False)
        except Exception as e:                               # noqa: BLE001
            self._notice("保存模型收藏失败：%s" % e)
            return
        if not ok:
            self._notice("保存模型收藏失败：%s" % why)

    def _open_files(self, kind="any"):
        self._at_start = max(0, int(self.st.cur or 0) - 1)
        try:
            files = list(self.file_provider() or [])
        except Exception as e:                               # noqa: BLE001
            self._notice("列文件失败：%s" % e)
            files = []
        ext = {
            "image": (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"),
            "pdf": (".pdf",),
        }.get(str(kind or "any"), ())
        if ext:
            files = [p for p in files if str(p).lower().endswith(ext)]
        title = {"image": "选择图片（随消息附加）", "pdf": "选择 PDF"}.get(
            str(kind or "any"), "引用文件（@）")
        items = [{"label": p, "note": "", "_file": p} for p in files]
        if not items:
            items = [{"label": "(没有可引用的文件)", "note": ""}]
        self.st.dialog = {"kind": "files", "title": title,
                          "items": items, "all": list(items), "sel": 0,
                          "filter": "", "_pick": str(kind or "any"),
                          "hint": ("Enter 附加图片 · 输入筛选 · Esc 关闭"
                                   if str(kind) == "image"
                                   else "Enter 插入 · 输入筛选 · Esc 关闭")}
        self.dirty = True

    def _attach_image(self, path):
        """把图片读成 data_url，随下一条消息发给后端（Claude Code 图片附件）。"""
        import base64
        import mimetypes
        path = str(path)
        try:
            if not os.path.isfile(path):
                self._notice("图片不存在：%s" % path)
                return
            if len(self._pending_images) >= self._image_max:
                self._notice("一条消息最多附加 %d 张图片" % self._image_max)
                return
            size = os.path.getsize(path)
            if size > 8 * 1024 * 1024:
                self._notice("图片太大（%.1fMB，上限 8MB）" % (size / 1048576.0))
                return
            mime = mimetypes.guess_type(path)[0] or "image/png"
            if not mime.startswith("image/"):
                self._notice("不是图片文件：%s" % path)
                return
            with open(path, "rb") as f:
                data = base64.b64encode(f.read()).decode("ascii")
            self._pending_images.append({
                "data_url": "data:%s;base64,%s" % (mime, data),
                "name": os.path.basename(path)})
            self.st.attach_count = len(self._pending_images)
            self._notice("已附加图片：%s（发送时上传，共 %d 张）"
                         % (os.path.basename(path),
                            len(self._pending_images)))
            self.dirty = True
        except Exception as e:                               # noqa: BLE001
            self._notice("附加图片失败：%s" % e)

    def _open_doctor(self):
        """Claude Code /doctor 的 TUI 版：关键健康项一屏。"""
        import platform
        import shutil
        st = self.st
        checks = []
        checks.append(("后端", "已连接" if st.connected else "未连接（工具不可用）"))
        checks.append(("模型", st.model or "未设置"))
        checks.append(("会话", st.session or "main"))
        checks.append(("权限", {"manual": "手动", "auto": "自动",
                                "full": "全权"}.get(st.permission,
                                                    st.permission or "?")))
        checks.append(("架构", st.arch or "xlly"))
        checks.append(("鼠标", "已启用" if st.mouse else "未启用（用键盘）"))
        checks.append(("Vim", ("开" if st.vim_mode else "关")))
        checks.append(("上下文", "%.1fK 字符 · %.0f%%"
                       % (st.ctx_chars / 1000.0, st.ctx_ratio)))
        checks.append(("Python", platform.python_version()))
        try:
            from .. import config as _C
            root = getattr(_C, "ROOT_DIR", "") or os.getcwd()
        except Exception:                                    # noqa: BLE001
            root = os.getcwd()
        try:
            du = shutil.disk_usage(root)
            checks.append(("磁盘", "%.1fGB 可用 / %.1fGB"
                           % (du.free / 1073741824.0,
                              du.total / 1073741824.0)))
        except Exception:                                    # noqa: BLE001
            pass
        checks.append(("数据根", root))
        if self.terminal_caps is not None:
            try:
                from .tui.terminal.capabilities import terminal_summary
                checks.append(("终端", terminal_summary(self.terminal_caps)))
            except Exception:                                # noqa: BLE001
                pass
        items = [{"label": k, "note": str(v)} for k, v in checks]
        items.append({"label": "重新检查", "note": "刷新当前健康项",
                      "_refresh": "doctor"})
        self.st.dialog = {"kind": "doctor", "title": "健康检查",
                          "items": items, "all": list(items), "sel": 0,
                          "filter": "", "hint": "Enter 重新检查 · Esc 关闭"}
        self.dirty = True

    def _open_external(self, path):
        """用外部编辑器/系统默认程序打开文件（/export 结果用）。"""
        path = str(path or "")
        if not os.path.isfile(path):
            self._toast("文件不存在：%s" % path)
            return
        try:
            if self.editor_cmd:
                subprocess.Popen(list(self.editor_cmd) + [path])
            elif (self.services is not None
                  and self.services.opener is not None
                  and self.services.opener.open(path)):
                pass
            else:
                self._toast("没有可用的打开命令（设置 $EDITOR）")
                return
            self._toast("已打开：%s" % os.path.basename(path))
        except Exception as e:                               # noqa: BLE001
            self._toast("打开失败：%s" % e)

    def _open_images(self):
        if not self._pending_images:
            self._notice("还没有附加图片（/pick image 选择）")
            return
        items = [{"label": "清空全部图片", "note": "%d 张"
                  % len(self._pending_images), "_clear_images": True}]
        for im in self._pending_images:
            items.append({"label": "图片：" + str(im.get("name") or "?"),
                          "note": ""})
        self.st.dialog = {"kind": "images", "title": "待发送图片",
                          "items": items, "all": list(items), "sel": 0,
                          "filter": "", "hint": "Enter 清空 · Esc 关闭"}
        self.dirty = True

    def _default_file_provider(self):
        """当前目录的文件相对路径（跳过 .git/node_modules 等噪音，上限 4000）。"""
        root = self.root or os.getcwd()
        skip = {".git", ".hg", ".svn", "node_modules", "__pycache__",
                ".venv", "venv", ".mypy_cache", ".pytest_cache", "dist",
                "build", ".idea", ".vscode", ".selftest", "data"}
        out = []

        def walk(d, rel, depth):
            if depth > 5 or len(out) >= 4000:
                return
            try:
                entries = sorted(os.scandir(d), key=lambda e: e.name)
            except OSError:
                return
            for e in entries:
                if len(out) >= 4000:
                    return
                if e.name.startswith("."):
                    continue
                r = (rel + "/" + e.name) if rel else e.name
                try:
                    if e.is_dir(follow_symlinks=False):
                        if e.name not in skip:
                            walk(e.path, r, depth + 1)
                    elif e.is_file():
                        out.append(r)
                except OSError:
                    continue

        walk(root, "", 0)
        return out
