# -*- coding: utf-8 -*-
"""「表被写成字符串」的回归（2026-10-28 用户实测事故）。

用户原话：「添加模型后为什么我之前的模型没了」。
现场（`C:\\xlly\\xlly-portable\\data\\config.toml`）：

    [models]
    custom = "{'a': {'name': '只有名字模型A', 'id': 'model-a', ...}}"

    [providers]
    xiaomi = "{'api_key': '...', 'base_url': '...'}"

整张自定义模型表 / 厂商凭据表被当成**一个字符串**落盘。后果不是"少一项"，
而是整段消失：

* `custom_models()` 里 `raw = cfg["models"]["custom"]`，`isinstance(raw, dict)`
  为假 → 直接 `return []` → 界面上用户加过的自定义模型**全部不见了**；
* `_carry_provider_creds()` 把字符串槽位当空槽位，切厂商时会新建一个假槽位，
  用户的 key 被覆盖掉。

成因：`set_config` 工具（以及旧界面）把 dict 用 `str()` / JSON 文本传下来，
`set_value()` 原样写进配置 —— TOML 里就是一个带引号的字符串。

本套件钉四件事：
1. `coerce_structured()` 能还原 Python repr / JSON 文本，普通字符串不动；
2. `normalize_structured()` 能就地修好这三处结构段；
3. `set_value()` 在写入边界还原，且**拒绝**用字符串覆盖已有的表；
4. 读边界兜底：盘上已经是坏字符串时，`custom_models()` 仍能读出来；
5. 模型下拉里**自定义模型永远列出**（没配 key 也不藏），否则用户会以为"没了"。

运行：python tests/model_cfg_string_shape_test.py
"""
import os
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="xlly-cfgshape-")
os.environ["XLLY_DATA"] = _TMP
os.environ.setdefault("XLLY_UI", "plain")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from xlly_harness import config_loader as CL      # noqa: E402
from xlly_harness import models_catalog as MC     # noqa: E402
from model_key_store_test import _app, _reset_cfg  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


# ══════════════════════════════════════════════════════
# T1 coerce_structured：只认"一看就是容器"的字符串
# ══════════════════════════════════════════════════════
def t1_coerce():
    print("\n[T1] coerce_structured()")
    c = CL.coerce_structured
    check("dict 原样返回", c({"a": 1}) == {"a": 1})
    check("普通字符串不动", c("deepseek-chat") == "deepseek-chat")
    check("空串不动", c("") == "")
    check("Python repr 还原",
          c("{'a': {'name': 'A', 'id': 'model-a'}}")
          == {"a": {"name": "A", "id": "model-a"}})
    check("JSON 还原",
          c('{"a": {"name": "A"}}') == {"a": {"name": "A"}})
    check("JSON 列表还原", c('["a", "b"]') == ["a", "b"])
    check("不像容器的字符串仍返回原串",
          c("[提示] 这里不是列表") == "[提示] 这里不是列表")
    check("数字串不动", c("123") == "123")


# ══════════════════════════════════════════════════════
# T2 normalize_structured：就地修好三处结构段
# ══════════════════════════════════════════════════════
def t2_normalize():
    print("\n[T2] normalize_structured()")
    cfg = {
        "models": {"custom": "{'a': {'name': '只有名字模型A', 'id': 'model-a'}}"},
        "providers": {"xiaomi": "{'api_key': 'sk-x', 'base_url': 'https://x/v1'}",
                      "deepseek": {"api_key": "sk-d"}},
        "model_keys": {"deepseek-v4-pro": "{'api_key': 'sk-m'}"},
    }
    fixed = CL.normalize_structured(cfg)
    check("models.custom 变成 dict", isinstance(cfg["models"]["custom"], dict),
          type(cfg["models"]["custom"]).__name__)
    check("providers.xiaomi 变成 dict", isinstance(cfg["providers"]["xiaomi"], dict))
    check("model_keys.<id> 变成 dict",
          isinstance(cfg["model_keys"]["deepseek-v4-pro"], dict))
    check("已经是 dict 的不乱动", cfg["providers"]["deepseek"] == {"api_key": "sk-d"})
    check("返回修正路径", set(fixed) >= {"models.custom", "providers.xiaomi"},
          fixed)
    check("幂等（再跑一次没有新修正）", CL.normalize_structured(cfg) == [])


# ══════════════════════════════════════════════════════
# T3 set_value：写入边界还原 + 拒绝字符串覆盖表
# ══════════════════════════════════════════════════════
def t3_set_value():
    print("\n[T3] set_value() 写入边界")
    _reset_cfg()
    ok, _old, err = CL.set_value("models", "custom",
                                 "{'b': {'name': 'B', 'id': 'model-b'}}")
    check("dict-repr 字符串写入成功", ok, err)
    cfg = CL.load()
    check("落盘后是 dict", isinstance(cfg["models"]["custom"], dict),
          type(cfg["models"]["custom"]).__name__)
    ok2, old2, err2 = CL.set_value("models", "custom", "纯字符串")
    check("用字符串覆盖表被拒绝", (not ok2) and bool(err2), err2)
    check("拒绝时返回旧表（便于提示）", isinstance(old2, dict), type(old2).__name__)
    cfg2 = CL.load()
    check("被拒绝后表还在", isinstance(cfg2["models"]["custom"], dict))
    ok3, _o, err3 = CL.set_value("models", "custom",
                                 {"c": {"name": "C", "id": "model-c"}})
    check("直接传 dict 覆盖成功", ok3, err3)


# ══════════════════════════════════════════════════════
# T4 读边界兜底：盘上已是坏字符串也能读出来
# ══════════════════════════════════════════════════════
def t4_read_tolerance():
    print("\n[T4] 历史坏文件：custom_models() 仍能读出自定义模型")
    _reset_cfg()
    _write(os.path.join(_TMP, "config.toml"),
           "[models]\n"
           "custom = \"{'a': {'name': '只剩名字的模型A', 'id': 'model-a', "
           "'provider': 'custom', 'base_url': '', 'ctx': 0, 'out': 0, "
           "'vision': False, 'note': ''}}\"\n")
    ents = MC.custom_models()
    check("读到 1 个自定义模型", len(ents) == 1, [e.alias for e in ents])
    if ents:
        check("别名/名字/id 都对",
              (ents[0].alias, ents[0].name, ents[0].id)
              == ("a", "只剩名字的模型A", "model-a"),
              (ents[0].alias, ents[0].name, ents[0].id))


# ══════════════════════════════════════════════════════
# T5 下拉里自定义模型永远可见（没配 key 也不藏）
# ══════════════════════════════════════════════════════
def t5_picker_shows_custom():
    print("\n[T5] 模型下拉：未配 key 的自定义模型仍然列出")
    _reset_cfg()
    app = _app({})
    payload = {"providers": [
        {"key": "deepseek", "label": "DeepSeek", "models": [
            {"name": "DeepSeek-V4-Pro", "id": "deepseek-v4-pro",
             "source": "builtin"},
            {"name": "别的内置模型", "id": "other-builtin", "source": "builtin"},
        ]},
        {"key": "custom", "label": "自定义", "models": [
            {"name": "只剩名字的模型A", "id": "model-a", "source": "custom"},
        ]},
    ]}
    app.st.model = "DeepSeek-V4-Pro"
    app._show_models(payload)
    labels = [str(it.get("label") or "") for it in app.st.dialog["items"]]
    joined = " | ".join(labels)
    check("自定义模型出现在列表里", "只剩名字的模型A" in joined, joined[:160])
    check("自定义项标记需要 key", any(
        it.get("_model") == "只剩名字的模型A" and it.get("_need_key")
        for it in app.st.dialog["items"]))
    check("未配 key 的内置模型仍被过滤（不刷屏）", "别的内置模型" not in joined)
    check("当前模型仍在", any(it.get("_model") == "DeepSeek-V4-Pro"
                              for it in app.st.dialog["items"]))


def main():
    t1_coerce()
    t2_normalize()
    t3_set_value()
    t4_read_tolerance()
    t5_picker_shows_custom()
    print("\n" + "=" * 52)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("配置结构字符串回归测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
