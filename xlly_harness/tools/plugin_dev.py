"""插件开发工具：让 agent 自己写插件到 ~/.xlly_harness/plugins/。"""
import os
from .registry import tool
from .. import config
from .. import plugin_state

PLUGIN_DIR = config.PLUGIN_DIR


@tool("plugin_create",
      "创建一个新插件文件到 ~/.xlly_harness/plugins/。"
      "参数 name 是文件名（不含 .py），code 是完整的 Python 代码。"
      "插件必须定义 register(tool) 函数，里面用 @tool 装饰器注册工具。"
      "写插件目录 = 往 agent 里注入可执行代码，必须过二次确认；"
      "配置了 [plugins] hmac_secret 时写入后会立即签名（见 plugin_sign）。",
      {"name": {"type": "string"}, "code": {"type": "string"}},
      ["name", "code"])
def _plugin_create(name, code):
    if not name or not all(c.isalnum() or c == "_" for c in name):
        return "[错误] 插件名只能包含字母数字下划线"
    # [D4.5] 写插件目录是注入可执行代码的高危动作：DEV 确认 + 审计留痕
    from ..safety.double_confirm import require_if_high_risk
    ok, msg = require_if_high_risk("plugin_create", {"name": name})
    if not ok:
        return f"[权限未通过] {msg}"
    os.makedirs(PLUGIN_DIR, exist_ok=True)
    path = os.path.join(PLUGIN_DIR, f"{name}.py")
    if os.path.exists(path):
        # [2026-11-07 修·静默覆盖] 旧的 `open(path,"w")` 会把同名插件直接截断
        # 重写，用户丢掉旧实现且没有任何提示。覆盖必须显式，不能靠默认。
        return (f"[错误] 插件「{name}」已存在（{path}），本次未写入："
                f"覆盖会丢掉旧实现。请换个名字，或先删除旧文件再创建。")
    try:
        compile(code, path, "exec")
    except SyntaxError as e:
        return f"[语法错误] 第 {e.lineno} 行：{e.msg}"
    # [2026-11-07 修·非原子写] 原来 `open(path,"w")` 直写、无 fsync：掉电/被杀
    # 就留下半截插件，而半截插件正好会被热加载当成真插件 import 进来。
    # 改走 utils.io.save_text（同目录 tmp -> fsync -> os.replace），
    # 临时文件前缀 .tmp-text- 不带 .py 后缀，不会被 hotload 的 *.py 扫到。
    from ..utils.io import save_text
    ok, why = save_text(path, code)
    if not ok:
        # [写入失败] 不在 ERR_PREFIXES 里，会被 result_ok 判成成功 —— 用 [错误]。
        return f"[错误] 插件写入失败（{path}）：{why}"
    try:
        note = f"插件已写入 {path}\n重启 xlly 或用 /plugins 重载后生效"
        # [D4.5] 签名校验启用时：写后立即签名，否则新插件会被信任门拦下
        if plugin_state._hmac_secret():
            sok, smsg = plugin_state.sign_plugin(name)
            note += f"\n{smsg}"
        return note
    except Exception as e:
        return f"[错误] 插件已写入但签名失败：{e}"


@tool("plugin_list", "列出已安装的插件。", {}, [])
def _plugin_list():
    if not os.path.isdir(PLUGIN_DIR):
        return "(无插件)"
    items = [f for f in sorted(os.listdir(PLUGIN_DIR))
             if f.endswith(".py") and not f.startswith("_")]
    if not items:
        return "(无插件)"
    return "\n".join(f"- {i}" for i in items)


@tool("plugin_template",
      "生成一个插件模板代码，方便改。参数：name 文件名、tool_name 工具名、desc 描述。",
      {"name": {"type": "string"}, "tool_name": {"type": "string"},
       "desc": {"type": "string"}},
      ["name", "tool_name", "desc"])
def _plugin_template(name, tool_name, desc):
    return f'''"""{name}.py —— 自动生成"""
from xlly_harness.tools.registry import tool

# 插件清单：plugin_state.read_manifest() 用 ast 静态读它（不执行插件代码），
# /plugin 列表里的版本/作者/说明就来自这里。缺了也能跑，只是显示"无 manifest"。
PLUGIN = {{
    "name": "{name}",
    "version": "1.0",
    "desc": "{desc}",
    "author": "",
}}


def register(tool):
    @tool("{tool_name}", "{desc}", {{}}, [])
    def _{tool_name}():
        return "TODO: 在这里实现功能"
'''


def _reload_now():
    """启停后立刻热重载，不用重启 xlly。失败不抛，返回结果或 None。"""
    try:
        from .. import hotload
        return hotload.scan_and_reload(force=True, reason="cli")
    except Exception:
        return None


def _few(items, limit=3):
    """只列前几个，其余报「总数 + 省略了多少」。

    force=True 是**全量**重载，会连 50+ 个内置模块一起重载、列出几百个工具名。
    原样拼进工具结果会把上下文撑爆（实测一次 7000+ 字符），所以这里必须收敛。
    [2026-11-07 修·截断不透明] 旧版只写「等 N 个」，N 是总数，读者分不清
    「N 是总数还是省略数」；现在同时给出总数、实际列出数与省略数。
    """
    seq = list(items or [])
    shown = "、".join(str(x) for x in seq[:limit])
    if len(seq) > limit:
        shown += (f" 等 {len(seq)} 个（此处只列前 {limit} 个，"
                  f"省略 {len(seq) - limit} 个）")
    return shown


def _reload_note(res):
    """把重载结果压成一句给模型看的话。"""
    if not isinstance(res, dict):
        return "（热重载未执行，改动会在下一轮对话生效）"
    parts = []
    for key, label in (("added", "新加载"), ("reloaded", "重载"),
                       ("removed", "卸载")):
        if res.get(key):
            parts.append(f"{label} {_few(res[key])}")
    if res.get("new_tools"):
        parts.append("新工具 " + _few(sorted(set(res["new_tools"]))))
    for k, v in list((res.get("failed") or {}).items())[:3]:
        parts.append(f"失败 {k}：{v}")
    return "；".join(parts) if parts else "无变化"


@tool("plugin_enable",
      "启用一个被禁用的插件（把 <name>.py.disabled 改回 <name>.py）并立即热重载。"
      "真正的开关是文件名：hotload 只加载 *.py。",
      {"name": {"type": "string"}}, ["name"])
def _plugin_enable(name):
    if not name:
        return "[参数缺失] 请给出插件名（不含 .py）"
    ok, msg = plugin_state.set_enabled(name, True)
    if not ok:
        return f"[错误] {msg}"
    return f"{msg}；{_reload_note(_reload_now())}"


@tool("plugin_disable",
      "禁用一个插件（改名为 <name>.py.disabled，文件保留）并立即热重载，"
      "它注册的工具会被卸载。",
      {"name": {"type": "string"}}, ["name"])
def _plugin_disable(name):
    if not name:
        return "[参数缺失] 请给出插件名（不含 .py）"
    ok, msg = plugin_state.set_enabled(name, False)
    if not ok:
        return f"[错误] {msg}"
    return f"{msg}；{_reload_note(_reload_now())}"


@tool("plugin_sign",
      "给已存在的插件签名（HMAC-SHA256，签名记入 plugins.json）。"
      "配置 [plugins] hmac_secret 后，hotload 只加载通过签名校验的插件；"
      "未签名/被篡改的插件会被拒绝加载（信任门）。改过插件源码后必须重新签名。",
      {"name": {"type": "string"}}, ["name"])
def _plugin_sign(name):
    if not name:
        return "[参数缺失] 请给出插件名（不含 .py）"
    ok, msg = plugin_state.sign_plugin(name)
    return f"[{'ok' if ok else '错误'}] {msg}"


@tool("plugin_prune",
      "把插件目录里的杂物（*.bak*、*.pyc、*.orig）搬进 _backup/ 子目录。"
      "只搬不删；这是高危操作，必须过二次确认。",
      {}, [])
def _plugin_prune():
    from ..safety.double_confirm import require_if_high_risk
    ok, msg = require_if_high_risk("plugin_prune", {})
    if not ok:
        return f"[权限未通过] {msg}"
    moved, dest = plugin_state.prune_backups()
    if not moved:
        return "没有需要清理的杂物"
    return f"已搬走 {moved} 个文件到 {dest}（只搬不删）"
