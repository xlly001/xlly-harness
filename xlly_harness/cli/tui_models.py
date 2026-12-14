# -*- coding: utf-8 -*-
"""TUI 模型选择：目录、收藏、切换（从 tui_loop.py 抽出）。

[2026-10-22 · 路线图 0.35 拆模块，第五刀]
模型选择原来和主循环混在一个 6800 行文件里：目录查询、收藏、Enter 切换、
失败判定都堆在 App 上。抽成 ModelsMixin 后 tui_loop 只负责把 `models` 动作
路由到这里。
"""
from __future__ import annotations


class ModelsMixin:
    """模型目录 / 收藏 / 切换。"""

    def _open_models(self):
        """模型选择：/v1/models 是权威数据源（内置目录 + 联网快照 + 自定义）。"""
        if self.client is not None and self._async_ui:
            self._hint("正在读取模型目录…", 8)
            self.dirty = True
            self._spawn_job("读取模型目录", self._models_payload,
                            self._show_models)
            return
        try:
            r = self._models_payload()
        except Exception as e:                               # noqa: BLE001
            self._notice("读取模型目录失败：%s" % e)
            r = {}
        self._show_models(r)


    def _models_payload(self):
        if self.client is None:
            return {}
        return self.client.models() or {}


    def _show_models(self, r):
        """模型选择器：按「提供商 → 模型」列出，状态由 `model_state` 统一判定。

        [2026-10-28 P0 重构] 以前这里自己算 `model_keys.configured_ids()`，
        并且**把没配 key 的内置模型直接藏掉**，只留一行「另有 N 个模型未配 key」。
        用户看到的表现就是「我明明加了两个模型，怎么只剩一个」「我的模型没了」。
        现在三条硬规则：
          1. **全列**：目录里有什么就列什么，不再隐藏（用户添加过的模型永远在）；
          2. **原因可见**：不能用就写清为什么（没密钥 / 可用环境变量 X / 地址没配）；
          3. **判定单一真源**：可用性一律走 `model_state.model_usable()`，
             与 WebUI、CLI 同一个结论，不再各算一遍。
        参数 `r` 仍接受 `/v1/models` 的 payload（网络目录），但只用来补全 provider 标签；
        真正的判定与分组基于本地配置（离线也能给出一致的结论）。
        """
        self.st.hint = ""
        from .. import model_state as MS
        try:
            _cfg = self._cfg_get() or {}
        except Exception:                                    # noqa: BLE001
            _cfg = {}
        rows = MS.all_models(_cfg)
        # [2026-10-28] 服务端 `/v1/models` 里多出来的模型（厂商现拉的、或远端
        # 服务端才有的）也要列出来：本地配置是**状态**的权威，服务端目录是
        # **可见性**的补充。两边都收，缺一就会出现"服务端有、界面里看不到"。
        live = {}
        if isinstance(r, dict) and not r.get("error"):
            _have = {str(m.get("id") or "") for m in rows}
            for prov in (r.get("providers") or []):
                if not isinstance(prov, dict):
                    continue
                pkey = str(prov.get("key") or "")
                plabel = str(prov.get("label") or pkey)
                for m in (prov.get("models") or []):
                    if not isinstance(m, dict):
                        continue
                    mid = str(m.get("id") or m.get("name") or "").strip()
                    if not mid:
                        continue
                    nm = str(m.get("name") or mid)
                    live[mid] = nm
                    if mid in _have:
                        continue
                    _ok, _why, _src = MS.model_usable(_cfg, pkey, mid, nm)
                    # [2026-11-03 修] source=custom 的模型曾被硬编码 custom=False 藏掉。
                    rows.append({
                        "id": mid, "name": nm,
                        "ctx": int(m.get("context_window") or 0),
                        "out": int(m.get("max_output_tokens") or 0),
                        "vision": bool(m.get("vision")),
                        "custom": (str(m.get("source") or "").lower() == "custom" or str(pkey).lower() == "custom"),
                        "provider": pkey, "provider_label": plabel,
                        "usable": _ok, "why": _why, "source": _src,
                    })
        cur0 = str(getattr(self.st, "model", "") or "")
        items, n_collapsed = [], 0
        for m in rows:
            mid = str(m.get("id") or "")
            name = live.get(mid) or str(m.get("name") or mid)
            if not name:
                continue
            _usable = bool(m.get("usable"))
            # [2026-10-28 折叠规则] 只有"纯内置目录 + 不可用"的模型折叠成一行统计：
            # 用户自己声明/添加过的（`providers.*.models`、`[models.custom]`）
            # 以及当前模型**永远单独列出**，不管有没有 key —— 否则又会变成
            # "我加的模型怎么不见了"。
            if (not _usable and not m.get("custom")
                    and mid != cur0 and name != cur0):
                n_collapsed += 1
                continue
            _env = MS.provider_env(m.get("provider"))[0]
            note = str(m.get("provider_label") or "")
            ctx = int(m.get("ctx") or 0)
            if ctx >= 1000:
                note += " · %.0fk" % (ctx / 1000.0)
            elif ctx:
                note += " · %d" % ctx
            note += " · " + MS.why_text(m.get("why"), env=_env)
            items.append({"label": name, "note": note,
                          "_model": name, "_mid": mid,
                          "_need_key": not _usable,
                          "_source": "custom" if m.get("custom") else ""})
        if not items:
            items = [{"label": "(目录里还没有模型)", "note":
                      "点下面的「＋ 添加自定义模型」加一个，或先配一个 Key",
                      "disabled": True}]
        else:
            items.sort(key=lambda it: 1 if it.get("_need_key") else 0)
        # 标出当前模型；当前模型不在目录里时如实提示（不假装已切换）
        cur = str(getattr(self.st, "model", "") or "")
        _found = False
        for it in items:
            if cur and it.get("_model") == cur:
                it["label"] = "✓ " + str(it.get("label") or "")
                it["note"] = "当前 · " + str(it.get("note") or "")
                it["_need_key"] = False
                _found = True
        if cur and not _found:
            items.insert(0, {"label": "当前：%s（不在目录，请重新选择）" % cur,
                             "note": "旧模型已下线", "disabled": True})
        favs = set(self._get_favorites())
        for it in items:
            nm = it.get("_model")
            if nm and nm in favs:
                it["note"] = "★ " + str(it.get("note") or "")
        if n_collapsed:
            items.append({"label": "另有 %d 个内置模型未配置密钥" % n_collapsed,
                          "note": "点开可逐个配 key（或用环境变量）；配好就出现在上面",
                          "_model_keys": True, "kw": "key 未配置 missing 展开"})
        items.append({"label": "＋ 添加自定义模型",
                      "note": "打开向导：选提供商 → 填模型 ID / 地址 / Key",
                      "_model_add": True,
                      "kw": "add 添加 自定义 模型 新 provider base_url"})
        items.append({"label": "＋ 给模型配 API Key",
                      "note": "列出所有模型，逐个配 key（也可用环境变量）",
                      "_model_keys": True,
                      "kw": "key api_key 配置 所有模型 密钥"})
        self.st.dialog = {"kind": "models", "title": "切换模型",
                          "items": items, "all": list(items), "sel": 0,
                          "filter": "",
                          "hint": "Enter 切换 · Ctrl+F 收藏 · 输入筛选 · Esc 关闭"}
        self.dirty = True


    def _model_action(self, it):
        """模型下拉里的动作行：添加自定义模型 / 给模型配 key。命中返回 True。

        [2026-10-25 用户要求] 动作按钮竖着放在列表里，每条一行；逻辑留在本模块，
        tui_loop 只负责「命中就 return」，避免巨石文件继续长。
        """
        if it.get("_model_keys"):
            self._settings_model_keys(it)
            return True
        if it.get("_model_add"):
            # [2026-10-25 用户]「添加自定义模型并没有对应的配置选项」：改成
            # 打开设置页输入（字段说明 + 校验），不再只是把命令预填进输入框。
            self._settings_model_add(it)
            return True
        return False

    def _apply_model(self, name):
        """切模型：测试/嵌入可注入 model_switch；否则本地 /models use + 服务端 reload。"""
        if self.model_switch is not None:
            self.model_switch(name)
            self.st.model = name
            return
        try:
            from .slash_commands import run_command_capture
            out = (run_command_capture(None, "/models use %s" % name) or "").strip()
            for ln in out.splitlines():
                if ln.strip():
                    self._notice(ln.strip())
            # [2026-10-22] 失败时不要写 st.model（否则界面显示"切了"但实际没切）
            bad = ("目录里没找到", "切换失败", "失败：", "没有权限", "无效")
            if any(b in out for b in bad):
                self._notice("切换模型失败：%s" % (out.splitlines()[-1].strip()
                                                 if out else name))
                return
            if self.client is not None:
                try:
                    self.client.config_reload()
                except Exception:                            # noqa: BLE001
                    pass
                self.refresh_status()
                # 服务端可能没热加载成功：如实提示，别假装切好了
                try:
                    sv = str((self.client.status() or {}).get("model") or "")
                except Exception:                            # noqa: BLE001
                    sv = ""
                if sv and sv != name:
                    self._notice("模型已写入配置，但服务端仍是 %s；请重启服务端" % sv)
            self.st.model = name
        except Exception as e:                               # noqa: BLE001
            self._notice("切换模型失败：%s" % e)

    # ── 主循环 ──


    def _cycle_model(self):
        """F2：在模型目录里循环切换（opencode model_cycle_recent 的简化版）。"""
        if self.client is None:
            self._notice("后端未连接，切不了模型")
            return
        try:
            r = self.client.models()
        except Exception as e:                               # noqa: BLE001
            self._notice("读取模型目录失败：%s" % e)
            return
        names = []
        for prov in (r.get("providers") or []) if isinstance(r, dict) else []:
            if not isinstance(prov, dict):
                continue
            for m in (prov.get("models") or []):
                if isinstance(m, dict):
                    nm = str(m.get("name") or m.get("id") or "")
                    if nm:
                        names.append(nm)
        if not names:
            self._notice("模型目录为空，F2 无候选")
            return
        # 收藏优先：F2 先循环收藏的模型，再循环全部（opencode model_cycle_recent 的简化）
        favs = set(self._get_favorites())
        names = ([n for n in names if n in favs]
                 + [n for n in names if n not in favs])
        cur = self.st.model
        try:
            i = names.index(cur)
        except ValueError:
            i = -1
        nxt = names[(i + 1) % len(names)]
        self._apply_model(nxt)
        self._notice("模型 → %s（F2 循环）" % nxt)


    def _toggle_favorite(self, name):
        if not name:
            return
        favs = self._get_favorites()
        if name in favs:
            favs.remove(name)
            msg = "已取消收藏"
        else:
            favs.append(name)
            msg = "已收藏"
        self._save_favorites(favs)
        self._notice("%s：%s" % (msg, name))
        self._open_models()

