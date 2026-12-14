# -*- coding: utf-8 -*-
"""TUI / WebUI 写配置的「结构保护」回归（2026-10-28 事故全网排查）。

背景事故
--------
用户在设置/模型面板里改了一个键，结果整段配置被替换成**一个字符串**：

    [models]
    custom = "{'a': {'name': '只有名字模型A', ...}}"

坏掉的不是某个值，而是"后面所有代码都读不出来"——`custom_models()` 见非 dict
直接 `return []`，自定义模型全部消失。

排查后发现三条路都能把结构写坏，本套件逐条钉住：

1. `server/routes_web._apply_updates()` —— TUI / WebUI **所有**单键写入的公共落点
   （`POST /v1/web/config/set`），原先对"用标量覆盖表"毫无防备；
2. `tui_setting_pages._page_open_edit()` —— 打开输入页就等于给了用户一条
   "敲一个字覆盖整段"的路（`mcp.servers` 尤其危险：默认空数组，一敲就变字符串）；
3. `_page_coerce()` / `_settings_edit_commit()` —— `list` 型配置没有对应分支，
   原样写字符串（`permission.auto.allow_tools` 会被写成 `"a,b,c"`）。

运行：python tests/config_write_guard_test.py
"""
import atexit
import os
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="xlly-writeguard-")
os.environ["XLLY_DATA"] = _TMP
os.environ.setdefault("XLLY_UI", "plain")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from xlly_harness import config_loader as CL              # noqa: E402
from xlly_harness.server import routes_web as RW         # noqa: E402
from model_key_store_test import _app, _reset_cfg          # noqa: E402
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, _TMP)
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

FAILS = []


def _write(path, text):
    """把一段 TOML 原文写进临时数据根（模拟"盘上已经是坏文件"的历史现场）。"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


# ══════════════════════════════════════════════════════
# T1 _apply_updates：容器字符串先还原成结构
# ══════════════════════════════════════════════════════
def t1_apply_coerces():
    print("\n[T1] _apply_updates：把容器字符串还原成 dict/list")
    cfg = {"models": {"custom": {}}, "permission": {"auto": {}}}
    RW._apply_updates(cfg, {"models.custom":
                            "{'a': {'name': 'A', 'id': 'model-a'}}"})
    check("字符串被还原成 dict", isinstance(cfg["models"]["custom"], dict),
          type(cfg["models"]["custom"]).__name__)
    check("条目在里面", cfg["models"]["custom"].get("a", {}).get("id") == "model-a")
    RW._apply_updates(cfg, {"permission.auto.allow_tools": "['read', 'write']"})
    check("列表字符串被还原成 list",
          cfg["permission"]["auto"]["allow_tools"] == ["read", "write"])


# ══════════════════════════════════════════════════════
# T2 _apply_updates：拒绝标量覆盖表（并回报原因）
# ══════════════════════════════════════════════════════
def t2_apply_rejects():
    print("\n[T2] _apply_updates：拒绝用标量覆盖表 / 表数组")
    cfg = {"models": {"custom": {"a": {"name": "A"}}},
           "mcp": {"servers": [{"name": "s1", "command": "x"}]},
           "openai": {"model": "DeepSeek-V4-Pro"}}
    rejected = []
    RW._apply_updates(cfg, {"models.custom": "随便打的一行",
                            "mcp.servers": "name=s2 command=y",
                            "openai.model": "别的模型"}, rejected=rejected)
    check("models.custom 没被覆盖", isinstance(cfg["models"]["custom"], dict),
          type(cfg["models"]["custom"]).__name__)
    check("mcp.servers 没被覆盖", isinstance(cfg["mcp"]["servers"], list),
          type(cfg["mcp"]["servers"]).__name__)
    check("普通标量照常写入", cfg["openai"]["model"] == "别的模型")
    check("被拒的两条都登记了", len(rejected) == 2,
          [r.get("path") for r in rejected])
    check("拒因可读",
          all("结构化配置" in str(r.get("reason") or "") for r in rejected))
    # 表 → 表：允许（MCP 面板就是这么整段写回的）
    RW._apply_updates(cfg, {"mcp.servers": [{"name": "s3"}]})
    check("表写表仍然允许", cfg["mcp"]["servers"] == [{"name": "s3"}])


# ══════════════════════════════════════════════════════
# T3 config_set：被拒时回传 error/rejected，不假装成功
# ══════════════════════════════════════════════════════
def t3_config_set_reports():
    print("\n[T3] config_set：拒绝时如实回报")
    _reset_cfg()
    CL.set_value("models", "custom", {"a": {"name": "A", "id": "model-a"}})
    res = RW.config_set({"updates": {"models.custom": "一行文本"}})
    check("返回 error", isinstance(res, dict) and bool(res.get("error")), res)
    check("返回 rejected 列表", bool(res.get("rejected")), res)
    cfg = CL.load()
    check("盘上的表仍然是表", isinstance(cfg["models"]["custom"], dict),
          type(cfg["models"]["custom"]).__name__)
    res2 = RW.config_set({"updates": {"openai.model": "DeepSeek-V4-Pro"}})
    check("正常写入不报错", isinstance(res2, dict) and not res2.get("error"), res2)


# ══════════════════════════════════════════════════════
# T4 list 型控件：切成真数组，而不是一个字符串
# ══════════════════════════════════════════════════════
def t4_list_widget():
    print("\n[T4] _page_coerce：list 型输入切成数组")
    _reset_cfg()
    app = _app({})
    ok, val, err = app._page_coerce({"type": "list"}, "read, write、delete\nshell")
    check("切分成 4 项", ok and val == ["read", "write", "delete", "shell"],
          (ok, val, err))
    ok2, _v2, err2 = app._page_coerce({"type": "list"}, " , , ")
    check("全空被拒", (not ok2) and bool(err2), err2)
    ok3, v3, _e3 = app._page_coerce({"type": "int", "min": 1, "max": 9}, "5")
    check("数字范围校验仍生效", ok3 and v3 == 5)
    ok4, _v4, err4 = app._page_coerce({"type": "int", "min": 1, "max": 9}, "99")
    check("超范围仍被拒", (not ok4) and bool(err4), err4)


# ══════════════════════════════════════════════════════
# T5 结构化配置不开输入页（含默认空数组的 mcp.servers）
# ══════════════════════════════════════════════════════
def t5_no_text_editor_for_structures():
    print("\n[T5] _page_open_edit：结构化配置不开自由文本页")
    _reset_cfg()
    app = _app({"mcp": {"servers": []},
                "models": {"custom": {"a": {"name": "A", "id": "model-a"}}}})

    def _try(path, typ="str"):
        before = len(app._page_stack())
        app._page_open_edit({"label": "测试项",
                             "_edit": {"path": path, "type": typ}})
        after = len(app._page_stack())
        said = " ".join(str(m.text) for m in app.st.msgs[-2:])
        return before, after, said

    b, a, said = _try("mcp.servers")
    check("mcp.servers（默认空数组）不开输入页", a == b, (b, a))
    check("给出替代入口提示", "结构化配置" in said and "MCP" in said, said)

    b, a, said = _try("models.custom")
    check("models.custom 不开输入页", a == b, (b, a))
    check("指向自定义模型向导", "自定义模型" in said, said)

    b, a, said = _try("openai.model")
    check("普通文本项照常开页", a == b + 1, (b, a))


# ══════════════════════════════════════════════════════
# T6 空容器也不能被标量顶掉（默认值是数组/表时同样拒绝）
# ══════════════════════════════════════════════════════
def t6_empty_container():
    print("\n[T6] 空数组 / 空表：按默认值判定，仍不许写标量")
    cfg = {"mcp": {"servers": []}}
    rejected = []
    RW._apply_updates(cfg, {"mcp.servers": "name=x command=y"},
                      rejected=rejected)
    check("默认是数组 → 标量被拒", len(rejected) == 1,
          [r.get("path") for r in rejected])
    check("mcp.servers 仍是空数组",
          cfg["mcp"]["servers"] == [], cfg["mcp"]["servers"])
    RW._apply_updates(cfg, {"mcp.servers": []})
    check("写空数组本身是允许的", cfg["mcp"]["servers"] == [])
    _reset_cfg()
    ok, _old, err = CL.set_value("mcp", "servers", "name=x")
    check("set_value 同样拒绝标量写数组键", (not ok) and bool(err), err)
    ok2, _o2, err2 = CL.set_value("mcp", "servers", [{"name": "s1"}])
    check("set_value 写数组成功", ok2, err2)

# ══════════════════════════════════════════════════════
# T7–T9 真实数据根抓到的另两处同型损坏（2026-10-28 第二轮）
# ══════════════════════════════════════════════════════
def t7_section_string():
    print("\n[T7] permission.auto 整段被写成字符串 → 自愈")
    _reset_cfg()

    raw = ('[permission]\nlevel = "manual"\n\n'
           "[permission.auto]\n"
           'max_risk = "critical"\n'
           'allow_tools = ["agents_lang", "peer_list"]\n'
           'dev = true\n')
    # 注意：写完盘**不能**再 _reset_cfg()，它会把临时数据根重置成一个新文件，
    # 等于把刚写进去的"历史坏文件"当场抹掉（本轮踩过）。
    _write(os.path.join(_TMP, "config.toml"), raw)
    cfg = CL.load()
    pa = (cfg.get("permission") or {}).get("auto")
    check("permission.auto 是 dict", isinstance(pa, dict), type(pa).__name__)
    check("max_risk 读到 critical", (pa or {}).get("max_risk") == "critical", pa)
    check("allow_tools 读到 2 项",
          (pa or {}).get("allow_tools") == ["agents_lang", "peer_list"],
          (pa or {}).get("allow_tools"))


def t8_stringified_empty_list():
    print("\n[T8] mcp.servers = \"[]\"（字符串冒充空数组）→ 自愈")
    _reset_cfg()
    _write(os.path.join(_TMP, "config.toml"),
           '[mcp]\nenabled = true\nservers = "[]"\n')
    cfg = CL.load()
    srv = (cfg.get("mcp") or {}).get("servers")
    check("mcp.servers 是 list", isinstance(srv, list), type(srv).__name__)
    check("值是空数组", srv == [], srv)
    check("不再是一堆字符", srv != ["[", "]"], srv)


def t9_double_written_section():
    print("\n[T9] 整段被重复写进同名键（[permission.auto] auto=…）→ 并入本节")
    _reset_cfg()
    _write(os.path.join(_TMP, "config.toml"),
           "[permission]\nlevel = \"manual\"\n\n"
           "[permission.auto]\n"
           'auto = "{\'max_risk\': \'critical\', '
           "'allow_tools': ['agents_lang'], 'dev': True}\"\n")
    cfg = CL.load()
    pa = (cfg.get("permission") or {}).get("auto")
    check("permission.auto 里没有多余的 auto 键",
          isinstance(pa, dict) and "auto" not in pa, pa)
    check("真值被并入：max_risk=critical",
          (pa or {}).get("max_risk") == "critical", pa)
    check("真值被并入：allow_tools",
          (pa or {}).get("allow_tools") == ["agents_lang"], pa)
    ok = CL.save(cfg)
    check("修复后能正常落盘", bool(ok))
    cfg2 = CL.load()
    check("落盘后仍是 dict 且值未丢",
          isinstance(((cfg2.get("permission") or {}).get("auto")), dict)
          and ((cfg2.get("permission") or {}).get("auto") or {}).get("max_risk")
          == "critical",
          (cfg2.get("permission") or {}).get("auto"))

def t10_as_list():
    print("\n[T10] as_list()：配置里的「列表」不会被拆成字符")
    check("None → []", CL.as_list(None) == [])
    check("已经是 list 原样", CL.as_list([1, 2]) == [1, 2])
    check("字符串 '[]' → []（不是 ['[', ']']）", CL.as_list("[]") == [])
    check("JSON 数组还原", CL.as_list('["a", "b"]') == ["a", "b"])
    check("Python repr 还原", CL.as_list("['a', 'b']") == ["a", "b"])
    check("逗号分隔切分", CL.as_list("a, b") == ["a", "b"])
    check("中文逗号也切", CL.as_list("a，b") == ["a", "b"])
    check("单值包成一项", CL.as_list("solo") == ["solo"])

def t11_add_model_keeps_existing():
    print("\n[T11] 配置损坏时再加模型，不许吃掉已有条目")
    _reset_cfg()
    _write(os.path.join(_TMP, "config.toml"),
           "[models]\n"
           "custom = \"{'a': {'name': '模型A', 'id': 'model-a', "
           "'provider': 'custom', 'base_url': 'https://a/v1'}}\"\n")
    from xlly_harness import models_catalog as MC
    before = [(e.alias, e.id) for e in MC.custom_models()]
    check("损坏态仍能读回已有模型", ("a", "model-a") in before, before)
    ok, msg = MC.save_custom("模型B", "model-b", provider="custom")
    check("保存新模型成功", bool(ok), msg[:60])
    after = {e.id for e in MC.custom_models()}
    check("新模型进来了", "model-b" in after, after)
    check("老模型没被吃掉", "model-a" in after, after)

def t12_key_shape_guard():
    print("\n[T12] API Key 形状闸：一整段文本不许写进凭据槽")
    from xlly_harness import model_keys as MK
    _g = "这轮先给结论，再说没做完的部分。" * 60
    ok, why = MK.validate_key(_g)
    check("超长/含中文的文本被拒", not ok, why[:40])
    check("正常 key 放行", MK.validate_key("fake-test-key-not-a-secret-0001")[0])
    check("空串（清空）放行", MK.validate_key("")[0])
    _reset_cfg()
    _write(os.path.join(_TMP, "config.toml"),
           '[openai]\napi_key = "sk-real-1"\n')
    # 注意：`openai.api_key` 落盘时会被搬进 secrets.toml（config 里留空串），
    # 所以不能断言配置文件里的字面量，改为"改前改后同一个值"。
    _before = (CL.load().get("openai") or {}).get("api_key")
    ok2, msg2 = MK.save_key("m-1", _g)
    check("save_key 拒绝把文本当 key", not ok2, msg2[:50])
    _after = (CL.load().get("openai") or {}).get("api_key")
    check("拒绝后原 key 没被覆盖", _after == _before, (_before, _after)[1])

def main():
    t1_apply_coerces()
    t2_apply_rejects()
    t3_config_set_reports()
    t4_list_widget()
    t5_no_text_editor_for_structures()
    t6_empty_container()
    t7_section_string()
    t8_stringified_empty_list()
    t9_double_written_section()
    t10_as_list()
    t11_add_model_keeps_existing()
    t12_key_shape_guard()
    print("\n" + "=" * 52)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("配置写入结构保护测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
