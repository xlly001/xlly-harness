# -*- coding: utf-8 -*-
"""模型配置三个实测 bug 的回归（2026-10-25 用户截图反馈）。

用户原话：
  「配置里面 DeepSeek 有 key，为什么显示没有配置；添加自定义模型并没有对应的
    配置选项；甚至选择模型添加 key 却显示还是默认模型。」

钉住三件事：
1. **有 key 必须显示已配置**：TUI 的配置快照一次空响应（启动竞态）以前会被
   永久缓存，整块面板于是永远显示「默认 / 未设置 / 已配 key 0 个」。现在空结果
   不缓存，下一次调用能重新取到真实配置。
2. **添加自定义模型要真有配置页**：从模型下拉进「＋ 添加自定义模型」应打开
   独立页面（字段说明 + 输入行），非法输入就地报错且不落库，合法输入注册进
   模型目录并在结果页列出。
3. **给某个模型配 key 后要切到它**：只存 key 不切模型，用户会看到「还是默认
   模型」；现在保存成功即设为当前模型（`st.model` 与 `openai.model` 同步）。
"""
import os
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="xlly-addmodel-")
os.environ["XLLY_DATA"] = _TMP
os.environ.setdefault("XLLY_UI", "plain")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from xlly_harness import config_loader as CL      # noqa: E402
from xlly_harness import models_catalog as MC     # noqa: E402
from xlly_harness import model_keys as MK         # noqa: E402
from xlly_harness.cli import tui_settings as TS   # noqa: E402
from model_key_store_test import _app, _reset_cfg  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


# ── 1. 空快照不再锁死面板 ──────────────────────────────────────────
def test_empty_config_snapshot_not_cached():
    """空快照不缓存：一次抖动（返回 {}）之后必须能自己恢复成真实配置。"""
    _reset_cfg()
    app = _app({"openai": {"model": "DeepSeek-V4.1-Flash",
                           "api_key": "sk-live-000001"}})
    real = app.client.cfg
    app._cfg = None

    # a) 服务端第一次返回 {}（启动竞态）→ 同一次调用内重试就要拿到真实配置
    seq = [{}, real]

    def _flaky():
        return seq.pop(0) if seq else real

    app.client.web_config = _flaky
    got = app._cfg_get()
    check("一次抖动后立刻拿到真实配置（空结果没被当成快照）",
          bool(got) and "openai" in got, got)

    # b) 连续失败时返回空，但**不缓存**；服务端恢复后下一次能取到
    app._cfg = None
    app.client.web_config = lambda: {}
    empty = app._cfg_get()
    check("全失败时返回空 dict", empty == {}, empty)
    check("空结果没有被缓存成快照", app._cfg is None, app._cfg)
    app.client.web_config = lambda: real
    back = app._cfg_get()
    check("服务端恢复后能重新取到配置", bool(back) and "openai" in back, back)

    # c) 面板按真实配置显示「已设置 / 已配 key 1 个」
    app.st.dialog = None
    app._open_slash()
    groups = getattr(app, "_slash_groups", None) or {}
    items = [x for gitems in groups.values() for x in (gitems or [])]
    key_row = next((x for x in items
                    if str(x.get("label")) == "API Key"), None)
    check("API Key 显示已设置", key_row is not None
          and "已设置" in str(key_row.get("note")), key_row)
    stats = next((x for x in items
                  if str(x.get("label") or "").startswith("所有模型")), None)
    check("已配 key 数量不是 0", stats is not None
          and "已配 key 0 个" not in str(stats.get("note")), stats)


# ── 2. 添加自定义模型有页面、可校验 ────────────────────────────────
def _open_add_page(app):
    app._cfg_get = lambda: {"model_keys": {"deepseek-flash":
                                           {"api_key": "sk-x"}}}
    app._open_models()
    rows = (app.st.dialog or {}).get("items") or []
    idx = next((i for i, r in enumerate(rows) if r.get("_model_add")), None)
    if idx is None:
        return None
    app.st.dialog["sel"] = idx
    app.handle_key("enter")
    return app.st.dialog


def test_custom_model_add_page():
    _reset_cfg()
    app = _app({})
    dlg = _open_add_page(app)
    check("从下拉打开「添加自定义模型」页面", bool(dlg)
          and dlg.get("kind") == "setting", dlg and dlg.get("kind"))
    check("面包屑里有「添加自定义模型」",
          "添加自定义模型" in str((dlg or {}).get("title") or ""),
          (dlg or {}).get("title"))
    labels = [str(x.get("label") or "") for x in (dlg or {}).get("items") or []]
    check("页面有逐项说明与字段行",
          any("逐项填写" in l for l in labels)
          and any(l.startswith("模型 ID") for l in labels),
          labels[:5])
    check("有「获取可用模型」动作",
          any("获取可用模型" in l for l in labels), labels)

    # 非法：不填模型 ID 直接保存 → 留在本页报错，不注册
    sel = None
    for i, x in enumerate((app.st.dialog or {}).get("items") or []):
        if isinstance(x, dict) and x.get("_mf_action") == "save":
            sel = i
    check("找到保存动作", sel is not None)
    if sel is not None:
        app.st.dialog["sel"] = sel
        app.handle_key("enter")
    dlg = app.st.dialog or {}
    warns = [str(x.get("label") or "") for x in dlg.get("items") or []
             if "⚠" in str(x.get("label") or "")]
    check("非法输入就地报错（留在表单）", bool(warns), warns)
    check("非法输入没有注册模型", MC.get_model("model-a-1") is None)

    # 合法：逐字段填 模型 ID / 名称 / 地址，再保存 → 结果页 + 入目录
    def _field(name):
        for i, x in enumerate((app.st.dialog or {}).get("items") or []):
            if isinstance(x, dict) and x.get("_mf_field") == name:
                app.st.dialog["sel"] = i
                return True
        return False

    def _fill(name, text):
        if not _field(name):
            return False
        app.handle_key("enter")
        for ch in text:
            app.handle_key(("char", ch))
        app.handle_key("enter")
        return True

    check("填模型 ID", _fill("mid", "model-a-1"))
    check("填名称", _fill("name", "模型A"))
    check("填接口地址", _fill("url", "https://api.example.com/v1"))
    if sel is not None:
        app.st.dialog["sel"] = sel
        app.handle_key("enter")
    dlg = app.st.dialog or {}
    texts = [str(x.get("label") or "") for x in dlg.get("items") or []]
    check("合法输入进入结果页", dlg.get("kind") == "setting", dlg.get("kind"))
    check("结果页写明已添加", any("已注册模型" in t or "添加模型" in t
                                  for t in texts), texts[:4])
    check("模型已注册到目录", MC.get_model("model-a-1") is not None)



# ── 3. 配 key 即切换模型 ──────────────────────────────────────────
def test_save_key_switches_current_model():
    _reset_cfg()
    app = _app({"openai": {"model": "DeepSeek-V4.1-Flash",
                           "api_key": "sk-old"}})
    app.st.model = "DeepSeek-V4.1-Flash"
    ok = app._model_key_save("deepseek-reasoner", "DeepSeek-R1",
                            "sk-new-000001")
    check("保存 key 成功", bool(ok))
    check("当前模型已切到新模型", app.st.model in ("DeepSeek-R1",
                                              "deepseek-reasoner"),
          app.st.model)
    cfg = CL.load()
    cur = str((cfg.get("openai") or {}).get("model") or "")
    check("配置里的当前模型也切了", cur in ("DeepSeek-R1", "deepseek-reasoner"),
          cur)
    check("key 落进 secrets 而不是 config",
          "sk-new-000001" not in open(CL.CONFIG_PATH, encoding="utf-8").read())


# ── 4. 添加模型更方便（2026-10-28 用户要求）─────────────────────────
def test_model_add_entry_and_key_inherit():
    """设置组里直达「＋ 添加模型」，且同厂商加模型不用重填 Key。

    用户原话：「让模型添加更方便」。
      · 原来只能「切换模型 → 弹层最底部 → ＋ 添加自定义模型」三层绕；
      · 同厂商已有 key 时，再造一个模型也得再粘一遍 key，否则加了不能用。
    """
    _reset_cfg()
    app = _app({"providers": {"deepseek": {
        "api_key": "sk-provider-0123456789",
        "base_url": "https://api.deepseek.com/v1"}},
        "provider": "openai",
        "openai": {"model": "deepseek-chat"}})
    app._open_slash()
    groups = getattr(app, "_slash_groups", None) or {}
    items = groups.get(TS.MODEL_GROUP) or []
    labels = [str(it.get("label") or "") for it in items]
    add = next((it for it in items if it.get("_model_add")), None)
    check("设置组里有「＋ 添加模型」直达入口", add is not None, labels)
    if add is None:
        return

    app._settings_model_add(add)
    page = app._page_stack()[-1]
    check("仓库里的入口真的打开向导页",
          str(page.get("kind")) == "model_form", page.get("kind"))

    # 选中已存 key 的厂商 → Key 行提示沿用
    page["draft"] = dict(page.get("draft") or {})
    page["draft"].update({"provider": "deepseek", "plabel": "DeepSeek",
                          "url": "https://api.deepseek.com/v1"})
    rows, _hint = app._build_model_form(page)
    key_row = next((r for r in rows
                    if str(r.get("label") or "").startswith("API Key")), {})
    check("Key 行写明沿用已存 Key",
          "沿用" in str(key_row.get("label") or ""), key_row.get("label"))
    check("向导里有「测试连通」", any(r.get("_mf_action") == "test"
                                     for r in rows))

    # 不手填 key 直接保存 → 必须带上厂商 key（否则新模型不可用）
    page["draft"]["mid"] = "deepseek-reasoner"
    got = {}

    def _fake_activate(mid, key, base_url="", label=""):
        got.update({"mid": mid, "key": key, "url": base_url})
        return True, "已保存并切为当前模型"

    real_act, real_save, real_get = (MK.activate_with_key, MC.save_custom,
                                     MC.get_model)
    try:
        MK.activate_with_key = _fake_activate
        MC.save_custom = lambda *a, **k: (True, "已注册")
        MC.get_model = lambda *a, **k: None
        app._model_wizard_save(page)
    finally:
        MK.activate_with_key, MC.save_custom, MC.get_model = (
            real_act, real_save, real_get)
    check("保存时沿用厂商 Key（不重填也能用）",
          got.get("key") == "sk-provider-0123456789", got)
    check("保存的模型 id 正确", got.get("mid") == "deepseek-reasoner", got)


def main():
    for fn in (test_empty_config_snapshot_not_cached,
               test_custom_model_add_page,
               test_save_key_switches_current_model,
               test_model_add_entry_and_key_inherit):
        print("\n[%s]" % fn.__name__)
        fn()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("模型配置三处实测 bug 回归全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
