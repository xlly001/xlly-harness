# -*- coding: utf-8 -*-
"""[model_keys] 按模型存 key / 设置面板「模型与出口」/ 下拉 key 过滤 的回归。

用户原话（2026-10-26）：
  「没有能填 key 和保存 key 的，需要有自定义模型；对话框下面那个点开是用户
    已经有 key 的模型；在设置里面查看所有模型让用户配置 key。」

本测试钉住四件事：
1. 存储：`[model_keys.<id>]` 的 api_key **只落 secrets.toml**（0600 文件），
   config.toml 只有 label/base_url；带点的模型 id（gpt-4.1）往返不变形；
   redact() 必须把 key 遮掉（界面/日志拿到的永远是掩码）。
2. `/models key <编号|名字> <key>`：保存该模型 key、设为当前模型、同步
   openai.*；输出与界面 note 里**不出现 key 明文**。
3. 设置面板「模型与出口」组：最前面正好是 模型名 / Base URL / API Key /
   接口协议 四项（前三个 _edit、协议 _cycle），API Key 的 note 只显示
   已设置/未设置；CLI schema 不再重复生成同名入口。
4. 模型下拉：已配置 key 的排前面并注记「已配置 key」，未配置的仍可见但
   标记 `_need_key`，选中时不切换、只提示先配 key。

跑在临时 XLLY_DATA 下，不碰真实配置；不联网、不调模型。
"""
import contextlib
import io
import os
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="xlly-mkey-")
os.environ["XLLY_DATA"] = _TMP
os.environ.setdefault("XLLY_UI", "plain")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from xlly_harness import config_loader as CL      # noqa: E402
from xlly_harness import model_keys as MK         # noqa: E402
from xlly_harness.cli import setup as _setup      # noqa: E402
from xlly_harness.cli import tui_settings as TS   # noqa: E402
from tui_app_test import FakeTerm                 # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _reset_cfg():
    """把临时数据根下的配置清空，测试之间互不污染。"""
    for p in (CL.CONFIG_PATH, CL.get_secrets_path()):
        try:
            if os.path.exists(p):
                os.remove(p)
        except OSError:
            pass


def _read(p):
    try:
        with io.open(p, encoding="utf-8-sig") as f:
            return f.read()
    except OSError:
        return ""


SECRET = "sk-unit-test-0123456789"


# ══════════════════════════════════════════════
#  1. 存储：key 只进 secrets.toml / 带点 id 不变形 / 脱敏
# ══════════════════════════════════════════════
def test_store_key_only_in_secrets():
    _reset_cfg()
    ok, msg = MK.save_key("deepseek-flash", SECRET,
                          base_url="https://api.deepseek.com/v1",
                          label="DeepSeek-V4.1-Flash")
    check("保存成功", ok, msg)
    check("提示串不含 key 明文", SECRET not in msg, msg)
    check("has_key 为真", MK.has_key("deepseek-flash"))
    check("状态文案只有已配置", MK.masked("deepseek-flash") == "已配置 key",
          MK.masked("deepseek-flash"))
    cfg_txt = _read(CL.CONFIG_PATH)
    sec_txt = _read(CL.get_secrets_path())
    check("config.toml 不含 key 明文", SECRET not in cfg_txt, cfg_txt[:300])
    check("secrets.toml 含 key", SECRET in sec_txt, sec_txt[:300])
    check("config.toml 留了 label", "DeepSeek-V4.1-Flash" in cfg_txt, cfg_txt[:300])
    cfg = CL.load()
    check("load() 合并回 api_key", MK.has_key("deepseek-flash", cfg))
    red = CL.redact(cfg)
    check("redact 遮掉 model_keys 的 key",
          SECRET not in str(red.get("model_keys")), red.get("model_keys"))


def test_store_dotted_model_id_roundtrip():
    """模型 id 带点（gpt-4.1）/ 斜杠（openai/gpt-4o）时 TOML 往返不能变形。"""
    _reset_cfg()
    for mid in ("gpt-4.1", "openai/gpt-4o", "plain_id"):
        ok, _msg = MK.save_key(mid, SECRET + mid, label=mid)
        check("保存 %s" % mid, ok)
    got = MK.load_all()
    for mid in ("gpt-4.1", "openai/gpt-4o", "plain_id"):
        check("往返后仍有 %s" % mid,
              mid in got and got[mid].get("api_key") == SECRET + mid, list(got))


def test_configured_ids_and_forget():
    _reset_cfg()
    MK.save_key("m-a", SECRET)
    check("configured_ids 含已存模型", "m-a" in MK.configured_ids())
    # 当前模型即使没单独存也按「可用」算（老用户只在 [openai] 里写了 key）
    cfg = CL.load()
    cfg["provider"] = "openai"
    cfg.setdefault("openai", {})["api_key"] = "sk-global"
    cfg["openai"]["model"] = "DeepSeek-V4.1-Flash"
    cfg["model_meta"] = {"id": "deepseek-flash", "name": "DeepSeek-V4.1-Flash"}
    check("当前模型算已配置", "deepseek-flash" in MK.configured_ids(cfg),
          MK.configured_ids(cfg))
    ok, _ = MK.forget("m-a")
    check("forget 删除成功", ok and not MK.has_key("m-a"))


# ══════════════════════════════════════════════
#  2. /models key + 列表标注
# ══════════════════════════════════════════════
def test_models_cmd_key_sets_current_and_hides_secret():
    _reset_cfg()
    from xlly_harness.cli import models_cmd
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        models_cmd.handle("key", "deepseek-flash %s" % SECRET)
    out = buf.getvalue()
    check("/models key 输出不含 key 明文", SECRET not in out, out[:400])
    check("/models key 提示已保存", "已保存" in out, out[:400])
    cfg = CL.load()
    check("设为当前模型", str(cfg["openai"]["model"]).lower().find("deepseek") >= 0,
          cfg["openai"]["model"])
    check("同步了 openai.api_key", cfg["openai"].get("api_key") == SECRET)
    check("model_keys 也记住了", MK.has_key("deepseek-flash", cfg))

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        models_cmd.cmd_list()
    out = buf.getvalue()
    check("列表标注已配置 key", "已配置 key" in out, out[:600])
    check("列表标注未配置", "未配置" in out, out[:600])
    check("列表不含 key 明文", SECRET not in out, out[:600])
    # 已配置的排前面：deepseek-flash 那一行应出现在第一个未配置行之前
    _i_key = out.find("deepseek-flash")
    _i_plain = out.find("未配置")
    check("已配置排前面", 0 <= _i_key < _i_plain, (_i_key, _i_plain))


def test_cli_model_list_and_key():
    _reset_cfg()
    from xlly_harness.cli.cmd_setup import cmd_model
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = cmd_model(["list"])
    out = buf.getvalue()
    check("xlly model list 退出码 0", rc == 0, rc)
    check("xlly model list 输出含 key 状态",
          "已配置 key" in out and "未配置" in out, out[:500])

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = cmd_model(["key", "deepseek-flash", SECRET])
    out = buf.getvalue()
    check("xlly model key 退出码 0", rc == 0, (rc, out[:300]))
    check("xlly model key 不回显 key", SECRET not in out, out[:400])
    check("xlly model key 已保存", "已保存" in out, out[:400])

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = cmd_model(["key", "deepseek-flash"])
    out = buf.getvalue()
    check("xlly model key 只查状态时也回「已配置」",
          rc == 0 and "已配置 key" in out, out[:300])
    check("只查状态也不回显 key", SECRET not in out, out[:300])


# ══════════════════════════════════════════════
#  3. 设置面板「模型与出口」组
# ══════════════════════════════════════════════
class FakeCfgClient:
    """web_config 返回给定 config；models() 返回给定目录。"""

    def __init__(self, cfg=None, models=None, apply_patch=False):
        self.cfg = dict(cfg or {})
        self._models = models or {}
        self.apply_patch = apply_patch
        self.patches = []

    def web_config(self):
        return self.cfg

    def web_config_set(self, patch):
        self.patches.append(dict(patch or {}))
        if self.apply_patch:
            for k, v in (patch or {}).items():
                cur = self.cfg
                parts = str(k).split(".")
                for p in parts[:-1]:
                    cur = cur.setdefault(p, {})
                cur[parts[-1]] = v
        return {"ok": True}

    def config_reload(self):
        return {"ok": True}

    def models(self):
        return self._models

    def status(self, retries=None):
        return {"model": "M", "session": "main", "workspace": "ws"}


def _app(cfg=None, models=None, apply_patch=False):
    from xlly_harness.cli import tui_loop as L
    return L.App(client=FakeCfgClient(cfg, models, apply_patch),
                 term=FakeTerm([], (100, 30)))


def _group_items(app):
    app._open_slash()
    from xlly_harness.cli.tui_settings import iter_group_leaves
    groups = getattr(app, "_slash_groups", None) or {}
    return groups.get(TS.MODEL_GROUP) or []


def test_settings_group_order_and_editables():
    _reset_cfg()
    app = _app({})
    items = _group_items(app)
    check("「模型与出口」组存在", bool(items), list(
        (getattr(app, "_slash_groups", None) or {}).keys())[:6])
    labels = [str(it.get("label") or "") for it in items]
    check("组内前 4 项顺序正确",
          labels[:4] == ["模型名", "Base URL", "API Key", "接口协议"], labels[:6])
    ed = {it.get("label"): (it.get("_edit") or {}) for it in items}
    check("模型名是 _edit(openai.model)",
          ed.get("模型名", {}).get("path") == "openai.model", ed.get("模型名"))
    check("Base URL 是 _edit(openai.base_url)",
          ed.get("Base URL", {}).get("path") == "openai.base_url",
          ed.get("Base URL"))
    check("API Key 是 _edit(openai.api_key, secret)",
          ed.get("API Key", {}).get("path") == "openai.api_key"
          and ed.get("API Key", {}).get("type") == "secret", ed.get("API Key"))
    prov = next(it for it in items if it.get("label") == "接口协议")
    check("接口协议是 _cycle(provider) 且 openai/ollama",
          list((prov.get("_cycle") or {}).get("values") or []) == ["openai", "ollama"],
          prov.get("_cycle"))
    check("有「所有模型（配置 key）」入口",
          any(it.get("_model_keys") for it in items), labels)


def test_settings_key_note_never_shows_secret():
    _reset_cfg()
    MK.save_key("deepseek-flash", SECRET)
    # 服务端 /v1/web/config 是脱敏后的视图：api_key 只会是掩码
    masked_cfg = {"provider": "openai", "openai": {"model": "DeepSeek-V4.1-Flash",
                                                  "api_key": "sk-sec...3456"}}
    app = _app(masked_cfg)
    items = _group_items(app)
    key_item = next(it for it in items if it.get("label") == "API Key")
    check("API Key note = 已设置", key_item.get("note") == "已设置",
          key_item.get("note"))
    # 未设置时
    app2 = _app({"provider": "openai", "openai": {}})
    items2 = _group_items(app2)
    key_item2 = next(it for it in items2 if it.get("label") == "API Key")
    check("API Key 未设置时 note = 未设置", key_item2.get("note") == "未设置",
          key_item2.get("note"))
    # 整个面板所有 label/note 都不许出现 key 明文
    blob = repr([(it.get("label"), it.get("note")) for it in items])
    check("面板 note 不含 key 明文", SECRET not in blob, blob[:400])


def test_no_duplicate_settings_paths():
    """CLI schema 组与手写「模型与出口」组按 path 去重，不出现两套入口。"""
    _reset_cfg()
    app = _app({})
    app._open_slash()
    from xlly_harness.cli.tui_settings import iter_group_leaves
    groups = getattr(app, "_slash_groups", None) or {}
    paths = []
    for it in iter_group_leaves(groups):
        p = ((it.get("_edit") or {}).get("path")
             or (it.get("_cycle") or {}).get("path")
             or (it.get("_bool") or {}).get("path"))
        if p:
            paths.append(p)
        # 手写 TUI 原生控件底层也是 ui.* 配置键（与 tui_settings 的去重同口径）
        for k in ("_toggle_local", "_toggle_term", "_cycle_term"):
            v = it.get(k)
            if v:
                paths.append("ui.%s" % str(v))
        if it.get("_cycle_theme"):
            paths.append("ui.theme")
    for p in ("provider", "openai.model", "openai.base_url", "openai.api_key"):
        check("设置键 %s 只出现一次" % p, paths.count(p) == 1,
              [x for x in paths if x == p])
    # CLI schema 的键仍然全在（自动进 TUI 那套不能因为去重丢键）；
    # 纯动作型手写项（如 Vim 模式 = `_cmd`）用 label 等价覆盖，与既有
    # tui_settings_full_test 同口径。
    cli_paths = set()
    for _g, gitems in _setup._ALL_SETTINGS:
        for sec, key, *_rest in gitems:
            cli_paths.add(("%s.%s" % (sec, key)) if sec else str(key))
    hand_labels = set()
    for _gn, gitems in groups.items():
        for it in gitems:
            if not any(it.get(k) for k in ("_cycle", "_bool", "_edit")):
                hand_labels.add(str(it.get("label") or ""))
    label_of = {}
    for _g, gitems in _setup._ALL_SETTINGS:
        for sec, key, label, *_rest in gitems:
            label_of[("%s.%s" % (sec, key)) if sec else str(key)] = str(label)
    missing = sorted(p for p in cli_paths - set(paths)
                     if label_of.get(p) not in hand_labels)
    check("CLI schema 键全在设置面板（除手写等价项）", not missing, missing[:8])


def test_settings_all_models_dialog_marks_and_edits_key():
    _reset_cfg()
    MK.save_key("deepseek-flash", SECRET)
    models = {"providers": [{"key": "deepseek", "label": "DeepSeek 官方",
                             "models": [{"id": "deepseek-v4-pro",
                                         "name": "DeepSeek-V4-Pro"},
                                        {"id": "deepseek-flash",
                                         "name": "DeepSeek-V4.1-Flash"}]}]}
    # 服务端 /v1/web/config 的真实形态：敏感值已脱敏（非空即「已设置」）
    srv_cfg = {"openai": {"api_key": "***"},
               "model_keys": {"deepseek-flash": {"api_key": "sk-sec...3456"}}}
    app = _app(srv_cfg, models)
    items = _group_items(app)
    entry = next(it for it in items if it.get("_model_keys"))
    app.st.dialog["sel"] = items.index(entry)
    app._settings_model_keys(entry)
    dlg = app.st.dialog
    check("打开所有模型弹层", bool(dlg) and dlg.get("title") == "所有模型（配置 key）",
          dlg and dlg.get("title"))
    rows = [x for x in (dlg.get("items") or []) if x.get("_key_edit")]
    check("列出全部模型（含未配置）", len(rows) == 2, len(rows))
    check("已配置 key 的排前面", rows[0].get("_key_edit", {}).get("mid")
          == "deepseek-flash", rows[0].get("_key_edit"))
    check("未配置的标注未配置", "未配置 key" in str(rows[1].get("note") or ""),
          rows[1].get("note"))
    # Enter 未配置项 → 打开独立的「填 key」输入页（不再是筛选行）
    app.st.dialog["sel"] = dlg["items"].index(rows[1])
    app.handle_key("enter")
    dlg2 = app.st.dialog
    check("进入填 key 输入页", bool(dlg2)
          and dlg2.get("_page_kind") == "input",
          dlg2 and dlg2.get("_page_kind"))
    check("输入页标题含模型名",
          "DeepSeek-V4-Pro" in str((dlg2 or {}).get("title") or ""),
          (dlg2 or {}).get("title"))
    # 输入 key 并提交 → 落进 model_keys，且不留在界面里
    for ch in "sk-new-key-999":
        app.handle_key(("char", ch))
    app.handle_key("enter")
    check("key 已保存到 model_keys", MK.has_key("deepseek-v4-pro"))
    shown = repr([(m.kind, m.text) for m in app.st.msgs if m.kind == "notice"])
    check("提示里不含 key 明文", "sk-new-key-999" not in shown, shown[:400])


# ══════════════════════════════════════════════
#  4. 模型下拉：标注 + 未配 key 禁止切换
# ══════════════════════════════════════════════
def test_model_dropdown_lists_only_keyed_models_with_actions():
    """[2026-10-25 用户要求] 下拉只列**已经配了 key** 的模型；没有 key 的只在
    末尾显示一行统计；添加模型/配 key 两个动作竖排成两行。"""
    _reset_cfg()
    MK.save_key("deepseek-flash", SECRET)
    models = {"providers": [{"key": "deepseek", "label": "DeepSeek 官方",
                             "models": [{"id": "deepseek-v4-pro",
                                         "name": "DeepSeek-V4-Pro"},
                                        {"id": "deepseek-flash",
                                         "name": "DeepSeek-V4.1-Flash"}]}]}
    srv_cfg = {"openai": {"api_key": "***"},
               "model_keys": {"deepseek-flash": {"api_key": "sk-sec...3456"}}}
    app = _app(srv_cfg, models)
    app._show_models(models)
    items = (app.st.dialog or {}).get("items") or []
    names = [it.get("_model") for it in items if it.get("_model")]
    # [2026-10-28 P0 行为变更] 折叠规则收紧：**只有"纯内置目录 + 不可用"**的
    # 模型折叠成一行统计；用户自己声明/添加过的（providers.*.models、
    # [models.custom]）与当前模型永远单独列出。以前是"只要没 key 就藏"，
    # 于是用户加的模型会凭空消失。
    check("内置目录里未配 key 的折叠成统计行",
          names == ["DeepSeek-V4.1-Flash"], names)
    check("统计行说明是内置模型",
          any("内置模型未配置密钥" in str(it.get("label")) for it in items),
          [it.get("label") for it in items])
    labels = [str(it.get("label") or "") for it in items]
    check("添加自定义模型是独立一行", any("添加自定义模型" in l for l in labels), labels)
    check("配 API Key 是独立一行", any("配 API Key" in l for l in labels), labels)
    add = next(it for it in items if it.get("_model_add"))
    keys = next(it for it in items if it.get("_model_keys"))
    check("两个动作互不同行（各自一条 item）", add is not keys)
    # [2026-10-28 P0 新增守卫] 用户显式声明过的模型必须可见（没 key 也不许藏）
    srv_cfg2 = {"providers": {"deepseek": {
        "api_key": "***", "models": ["declared-no-key"]}},
        "model_keys": {"deepseek-flash": {"api_key": "sk-sec...3456"}}}
    app2 = _app(srv_cfg2, models)
    app2._show_models(models)
    names2 = [it.get("_model") for it in (app2.st.dialog or {}).get("items") or []
              if it.get("_model")]
    check("声明过的模型即使没 key 也列出",
          "declared-no-key" in names2, names2)

    conf = next(it for it in items if it.get("_model") == "DeepSeek-V4.1-Flash")
    check("已配置注记「已配置密钥」", "已配置密钥" in str(conf.get("note")),
          conf.get("note"))
    check("可选模型不需要再校验 key", not conf.get("_need_key"))


def test_settings_api_key_edit_saves_and_note_updates():
    """在设置面板里直接改 API Key：写入配置、note 立刻「已设置」、不回显明文。"""
    _reset_cfg()
    app = _app({"provider": "openai",
                "openai": {"model": "m1", "base_url": "https://x/v1"}},
               apply_patch=True)
    app._open_slash()
    app._open_slash_group({"_group": TS.MODEL_GROUP})
    dlg = app.st.dialog
    items = dlg["items"]
    idx = next(i for i, it in enumerate(items) if it.get("label") == "API Key")
    dlg["sel"] = idx
    app.handle_key("enter")
    # [2026-10-26 设置页化] 原实现是面板底部挂输入行（_editing）；现在每项有
    # 独立页面：kind=setting，敏感项只显示「已设置/未设置」且输入不回显。
    _page_dlg = app.st.dialog or {}
    _page_blob = repr([(x.get("label"), x.get("note"))
                       for x in (_page_dlg.get("items") or [])])
    check("API Key 项打开独立设置页（敏感项）",
          _page_dlg.get("kind") == "setting"
          and ("未设置" in _page_blob or "已设置" in _page_blob),
          _page_dlg.get("kind"))
    check("敏感页不回显原 key", SECRET not in _page_blob, _page_blob[:300])
    for ch in SECRET:
        app.handle_key(("char", ch))
    app.handle_key("enter")
    patches = getattr(app.client, "patches", [])
    check("提交写 openai.api_key", bool(patches)
          and "openai.api_key" in patches[-1], patches[-1:])
    check("写进去的是原值", app.client.cfg["openai"].get("api_key") == SECRET)
    # 面板重建后 note 立刻变「已设置」
    items2 = _group_items(app)
    key_item = next(it for it in items2 if it.get("label") == "API Key")
    check("保存后 note 立刻 = 已设置", key_item.get("note") == "已设置",
          key_item.get("note"))
    notices = [m.text for m in app.st.msgs if m.kind == "notice"]
    check("提示里不含 key 明文", not any(SECRET in t for t in notices),
          notices[-2:])
    blob = repr([(it.get("label"), it.get("note")) for it in items2])
    check("面板不含 key 明文", SECRET not in blob, blob[:300])

    # 模型名 / Base URL 两个 str 项同样可编辑
    app._open_slash_group({"_group": TS.MODEL_GROUP})
    dlg = app.st.dialog
    idx = next(i for i, it in enumerate(dlg["items"]) if it.get("label") == "模型名")
    dlg["sel"] = idx
    app.handle_key("enter")
    for ch in "my-model-2":
        app.handle_key(("char", ch))
    app.handle_key("enter")
    check("模型名写进 openai.model",
          app.client.cfg["openai"].get("model") == "my-model-2",
          app.client.cfg["openai"].get("model"))


def test_cli_model_use_and_add():
    _reset_cfg()
    from xlly_harness.cli.cmd_setup import cmd_model
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = cmd_model(["use", "DeepSeek-V4.1-Flash"])
    out = buf.getvalue()
    check("xlly model use 退出码 0", rc == 0, (rc, out[:300]))
    cfg = CL.load()
    check("use 写进 openai.model",
          str(cfg["openai"].get("model") or "").lower().find("deepseek") >= 0,
          cfg["openai"].get("model"))
    # 目录外的名字保持旧行为（直接写配置，退出码 0）
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = cmd_model(["test-model-x"])
    check("xlly model <任意名字> 仍退出 0", rc == 0, rc)
    check("任意名字写进配置",
          CL.load()["openai"].get("model") == "test-model-x")
    # add：与 /models add 同一逻辑
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = cmd_model(["add", "我的中转|gpt-4o-mini|https://relay.example/v1"])
    out = buf.getvalue()
    check("xlly model add 退出码 0", rc == 0, (rc, out[:300]))
    check("add 后目录里能查到",
          any(e.name == "我的中转" for e in
              __import__("xlly_harness.models_catalog", fromlist=["x"]).custom_models()))


def main():
    print("\n[T1] [model_keys] 存储：key 只进 secrets.toml")
    test_store_key_only_in_secrets()
    print("\n[T2] 带点/斜杠模型 id 的 TOML 往返")
    test_store_dotted_model_id_roundtrip()
    print("\n[T3] configured_ids / forget")
    test_configured_ids_and_forget()
    print("\n[T4] /models key 与列表标注")
    test_models_cmd_key_sets_current_and_hides_secret()
    print("\n[T5] xlly model list / key")
    test_cli_model_list_and_key()
    print("\n[T6] 设置面板「模型与出口」组顺序与可编辑项")
    test_settings_group_order_and_editables()
    print("\n[T7] 设置面板 API Key note 不回显")
    test_settings_key_note_never_shows_secret()
    print("\n[T8] 设置面板无重复 path")
    test_no_duplicate_settings_paths()
    print("\n[T9] 所有模型（配置 key）弹层")
    test_settings_all_models_dialog_marks_and_edits_key()
    print("\n[T10] 模型下拉标注 + 未配 key 禁止切换")
    test_model_dropdown_lists_only_keyed_models_with_actions()
    print("\n[T11] 设置面板直接填 key / 模型名")
    test_settings_api_key_edit_saves_and_note_updates()
    print("\n[T12] xlly model use / add")
    test_cli_model_use_and_add()
    print()
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), FAILS))
        return 1
    print("model_key_store_test 通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
