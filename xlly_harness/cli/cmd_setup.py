# -*- coding: utf-8 -*-
"""`xlly init / model / config` —— 配置类子命令（D6.1）。

- `xlly init`：首启向导。交互选模型/填 key/数据根/权限档 + 健康检查；
  非交互 `--yes` 用默认值（供打包测试/脚本）。已初始化时提示跳过，`--force` 重配。
- `xlly model`：列出预设与当前模型；`xlly model <name>` 切换。
- `xlly config`：脱敏打印；`get` / `set` 白名单键。

所有写操作走 `config_loader.set_value` / `remember_provider_creds`（原子落盘），
不手工改文件。
"""
from __future__ import annotations

import contextlib
import getpass
import io
import json
import sys

from .. import config as _cfg
from .. import config_loader as _cl


#: 权限档位（与 safety/permission.py 的 LEVELS 对齐；仅展示/校验用）
_PERM_LEVELS = ("safe", "caution", "dangerous", "critical", "full")
#: 分命令帮助：[2026-11-11 修·帮助不准确] 原来 init/model/config 三个 `--help`
#: 都打印同一份混排总帮助，`xlly help config` 里塞着 init 的选项。拆成三份，
#: 各自只印自己的说明；`_HELP` 仍保留合并版供旧调用方（/setup 面板等）使用。
_HELP_INIT = """xlly init [--yes] [--force] [--model <名>] [--permission <档>] [--json]
  首启向导：选模型 / 填 API key / 确认数据根 / 权限档 / 健康检查。
  --yes     全部用默认值（默认模型、环境变量 XLLY_API_KEY、当前数据根、auto 档）
  --force   数据根已有 config.toml 也重配
"""

_HELP_MODEL = """xlly model                     列出所有模型 + 当前模型 + 每个模型的 key 状态
xlly model list [--json]       同上（显式写法）
xlly model use <名字|id|编号>   切换当前模型（等价旧写法 xlly model <名字>）
xlly model key <名字> <key> [--base-url <地址>]
                               给这个模型单独存 key 并切过去（key 落 secrets.toml）
xlly model key <名字>          只看这个模型的 key 状态（不会回显 key）
xlly model add <名字|id[|地址[|上下文长度]]>
                               加自定义模型（与 /models add 同一份逻辑）
xlly model switch [<编号|名字>] [--restart] [--json]
                               一键切换模型：云端（目录/自定义/按模型存 key）
                               + 本地 janas 的 .jns；不带参数时列出清单，
                               终端里会交互选择；--restart 切到本地模型时
                               重启本地推理服务（janas 不支持热换模型）
xlly model cur [--json]        只看当前模型
"""

_HELP_CONFIG = """xlly config [get <key> | set <section> <key> <value>] [--json]
  打印脱敏配置；get 查单键；set 原子写单键（白名单段）
"""

_HELP = _HELP_INIT + _HELP_MODEL + _HELP_CONFIG


def _perm_choices() -> str:
    return " / ".join(_PERM_LEVELS)


def _ask(text: str, default: str) -> str:
    """交互提问，回车用默认。非 TTY 时直接返回默认（--yes 同路径）。"""
    if not sys.stdin.isatty():
        return default
    try:
        ans = input("%s [%s]: " % (text, default)).strip()
    except EOFError:
        return default
    return ans or default


def _ask_key(text: str) -> str:
    if not sys.stdin.isatty():
        return ""
    try:
        return getpass.getpass(text).strip()
    except (EOFError, KeyboardInterrupt):
        return ""


def cmd_init(argv) -> int:
    """`xlly init`：首启向导。返回退出码。"""
    force = "--force" in argv
    yes = "--yes" in argv
    if "--help" in argv or "-h" in argv:
        print(_HELP_INIT)
        return 0
    import os
    json_out = "--json" in argv

    cfg_path = _cl.CONFIG_PATH
    if os.path.exists(cfg_path) and os.path.getsize(cfg_path) > 0 and not force:
        msg = "[init] 已初始化：%s（xlly init --force 重配）" % cfg_path
        print(msg)
        return 0 if yes else 0

    # 0) 先校验 --permission：非法值必须在建目录/写凭据之前拒绝。
    # [2026-11-11 修·静默回退] 原来非法档位被悄悄换成 auto：`xlly init
    # --permission bogus --yes` 返回 0 并打印「权限=auto」，用户看不出自己
    # 给的值没生效。现在明确报错（rc=2），且不写任何配置。
    perm = "auto"
    perm_given = ""
    for _i, _a in enumerate(argv):
        if _a.startswith("--permission"):
            perm_given = (_a.split("=", 1)[1] if "=" in _a else
                          argv[_i + 1] if _i + 1 < len(argv) else "")
            break
    if perm_given:
        if perm_given not in _PERM_LEVELS:
            sys.stderr.write(
                "[init] --permission 只接受 %s，收到 %r；未写入任何配置\n"
                % (" / ".join(_PERM_LEVELS), perm_given))
            return 2
        perm = perm_given

    # 1) 数据根
    root = _cfg.ROOT_DIR
    if not yes:
        root = _ask("数据根（会话/记忆/配置目录）", root)
    root = os.path.abspath(os.path.expanduser(root))
    os.makedirs(root, exist_ok=True)

    # 2) 模型
    presets = _cl.list_presets()
    model = ""
    for a in argv:
        if a.startswith("--model"):
            model = (a.split("=", 1)[1] if "=" in a else
                     argv[argv.index(a) + 1] if argv.index(a) + 1 < len(argv) else "")
            break
    if not model:
        # [2026-11-10 修] 默认模型跟随模型目录，而不是写死的历史型号：
        # 目录在线快照已换成 GPT-6 系列，写死 gpt-4o-mini 会让新用户
        # 配不了 key（目录里找不到），首跑必然失败。
        from .. import models_catalog as _mc
        _pk = _cl.load().get("provider") or "openai"
        model = _mc.default_model_for(_pk)[0] or "gpt-4o-mini"
        if not yes:
            print("可用预设：" + ("，".join(presets) if presets else "(无)"))
            model = _ask("默认模型", model)
    model = model.strip() or "gpt-4o-mini"

    # 3) API key（只写 providers，脱敏后打印；空 key 允许——可能用本地/ollama）
    provider = _cl.load().get("provider") or "openai"
    api_key = os.environ.get("XLLY_API_KEY", "")
    if not yes:
        api_key = _ask_key("API key（%s，可留空）: " % provider) or api_key
    base_url = (_cl.load().get(provider) or {}).get("base_url") or ""
    if api_key:
        _cl.remember_provider_creds(provider, api_key=api_key, base_url=base_url)

    # 4) 权限档（--permission 已在入口校验）
    if not yes and perm not in _PERM_LEVELS:
        perm = _ask("权限档（%s）" % _perm_choices(), perm)
    perm = perm if perm in _PERM_LEVELS else "auto"

    # 5) 落盘
    _cl.set_value("openai", "model", model)
    _cl.set_value("permission", "level", perm)
    _cl.set_value("agent", "max_steps", _cfg.MAX_STEPS)

    # 6) 健康检查
    from ..boot import health as _h
    rep = _h.boot_health(auto_fix=True, verbose=False)
    summary = {"total": len(rep.checks), "ok": rep.ok_count(), "fail": rep.fail_count()}

    result = {
        "root": root, "model": model, "permission": perm,
        "provider": provider, "health": summary,
    }
    if json_out:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("[init] 完成：模型=%s 权限=%s 数据根=%s" % (model, perm, root))
        print("[init] 健康检查：%d/%d 通过" % (summary["ok"], summary["total"]))
        if summary["fail"]:
            for c in rep.checks:
                if not c["ok"]:
                    print("  [!!] %s：%s" % (c["name"], c.get("detail") or c.get("suggestion") or ""))
    return 0


_MODEL_SUBS = ("list", "ls", "key", "use", "set", "add", "cur", "current", "switch")


def _model_flag_value(argv, flag):
    """取 `--flag value` / `--flag=value` 的值；没给返回空串。"""
    for i, a in enumerate(argv):
        if a == flag and i + 1 < len(argv):
            return str(argv[i + 1])
        if a.startswith(flag + "="):
            return a.split("=", 1)[1]
    return ""


def _model_rows():
    """[(entry, 是否已配置 key)] —— 当前厂商里可选的模型清单。

    [2026-10-26 用户要求「设置里能看所有模型配 key」] CLI 侧与 TUI 同一口径：
    已配置 key 的排前面，状态来自 model_keys。
    """
    from .. import model_keys, models_catalog as mc
    cfg = _cl.load()
    key_ids = model_keys.configured_ids(cfg)
    meta = cfg.get("model_meta") or {}
    pk = (str((meta or {}).get("provider") or "") if str(cfg.get("provider") or "") != "ollama"
          else "ollama") or str(cfg.get("provider") or "openai")
    lst = mc.all_models(pk)
    # [2026-11-11 修·用户视角] 切到自定义模型后当前厂商是 "custom"，而
    # all_models("custom") 没有内置目录，列表只剩自定义项——目录模型的编号
    # 全消失，`xlly model use <编号>` 用不了。内置目录属于 cfg.provider 对应的
    # 厂商（云端恒 openai），这里把内置清单补回来；JSON 的 provider 字段保持原值。
    if not mc.builtin_models(pk):
        _base_pk = str(cfg.get("provider") or "openai")
        if _base_pk != pk and mc.builtin_models(_base_pk):
            lst = list(mc.all_models(_base_pk)) + lst
            # JSON 的 provider 字段描述的是这份清单来自哪个目录，保持自洽。
            pk = _base_pk
    # [2026-11-11 修·用户视角] `xlly model add` 加的自定义模型 provider 是
    # "custom"，而 all_models(当前厂商) 会按厂商过滤掉它们——用户按提示看到
    # 「已保存」，转头 `xlly model list` 却找不到，以为没加上。自定义模型本来
    # 就能被 `xlly model use` 直接切，这里一律列出来。
    # 去重按 (id, 名字)：用户可以拿目录里已有的 id 配自己的中转/别名，
    # 只按 id 去重会把刚加的那条又藏起来。
    _seen = {(e.id, e.name) for e in lst}
    for e in mc.custom_models():
        if (e.id, e.name) not in _seen:
            lst.append(e)
            _seen.add((e.id, e.name))
    ordered = ([e for e in lst if e.id in key_ids]
               + [e for e in lst if e.id not in key_ids])
    return [(e, e.id in key_ids) for e in ordered], pk, key_ids


def _model_list(json_out=False):
    """`xlly model list`：模型 + key 状态（已配置排前面）。"""
    rows, pk, key_ids = _model_rows()
    name, mid, label, _ctx, _src = _current_model_info()
    if json_out:
        print(json.dumps({
            "current": {"name": name, "id": mid, "provider": label},
            "provider": pk,
            "models": [{"name": e.name, "id": e.id,
                        "has_key": bool(hk)} for e, hk in rows],
        }, ensure_ascii=False, indent=2))
        return 0
    print("当前模型：%s（id=%s，厂商 %s）" % (name, mid or "未知", label))
    if not rows:
        print("这个厂商的内置目录是空的；可以 `xlly model add 名字|id|地址` 加一个")
        return 0
    print("可选模型（已配置 key 的排在前面）：")
    for i, (e, hk) in enumerate(rows, 1):
        mark = "已配置 key" if hk else "未配置"
        print("  %2d) %-28s id=%-28s %s" % (i, e.name, e.id, mark))
    print("已配置 key：%d / %d 个" % (len([1 for _e, hk in rows if hk]), len(rows)))
    print("配 key：xlly model key <名字> <key>   切换：xlly model use <编号|名字>")
    return 0


def _current_model_info():
    """当前模型 (name, id, provider label)。与 /models cur 同源（models_catalog.current）。"""
    from .. import models_catalog as mc
    return mc.current()


def _model_use(q):
    from .. import config as _c2, models_catalog as mc
    if not q:
        sys.stderr.write("[model] 要切到哪个？xlly model use <名字|id|编号>\n")
        return 2
    target = None
    if str(q).isdigit():
        rows, _pk, _kids = _model_rows()
        i = int(q)
        if 1 <= i <= len(rows):
            target = rows[i - 1][0]
        else:
            sys.stderr.write("[model] 编号超出范围（当前厂商 %d 个）\n" % len(rows))
            return 2
    else:
        target = mc.get_model(q)
    if target is None:
        # [2026-10-26] 兼容旧行为：目录里没有的名字也允许直接写进配置
        # （以前 `xlly model <任意名字>` 就是这么干的，脚本依赖退出码 0）。
        # [2026-11-10 修·会误导] 但必须**说出来**：目录不认的 id 发请求大概率
        # 404，静默返回成功会让用户以为切换已完成。
        ok, old, err = _cl.set_value("openai", "model", str(q))
        if not ok:
            sys.stderr.write("[model] 切换失败：%s\n" % err)
            return 1
        from ..i18n import t as _t
        sys.stderr.write("[model] %s\n" % _t("model.use_unknown_warn", name=q))
        print("[model] %s -> %s" % (old if old != "(未设置)" else "", q))
        return 0
    ok, msg = mc.activate(target)
    if not ok:
        sys.stderr.write("[model] %s\n" % msg)
        return 1
    try:
        _c2.apply(_cl.load())
        _c2.refresh_model_ids()
    except Exception as e:                                  # noqa: BLE001
        sys.stderr.write("[model] 配置已写，但热加载失败：%s（重启后生效）\n" % e)
    print("[model] %s" % msg)
    return 0


def _model_key(argv):
    """`xlly model key <名字> <key> [--base-url URL]`：按模型存 key 并切过去。"""
    from .. import model_keys, models_catalog as mc
    _bv = _model_flag_value(argv, "--base-url")
    # 位置参数：去掉 --flag 与它的值；名字里带空格时用引号整体传。
    args = [a for a in argv if not a.startswith("--") and a != _bv]
    if not args:
        sys.stderr.write("[model] 用法：xlly model key <名字> <key> [--base-url URL]\n")
        return 2
    q = args[0]
    key = args[1] if len(args) > 1 else ""
    e = mc.get_model(q)
    if e is None and key:
        # [2026-11-10 修] 历史配置里的模型可能不在当前目录（旧默认值/自定义别名）。
        # 只要它正是**当前模型**，就按原 id 存 key —— 否则用户会卡在
        # 「目录里没找到」，连自救都做不到。
        _cur_sec = _cl.load().get("openai") or {}
        _cur = str((_cur_sec or {}).get("model") or "")
        if q == _cur:
            base = _bv or str((_cur_sec or {}).get("base_url") or "")
            ok, msg = model_keys.activate_with_key(q, key, base_url=base, label=q)
            if not ok:
                sys.stderr.write("[model] %s\n" % msg)
                return 1
            try:
                from .. import config as _c2
                _c2.apply(_cl.load())
                _c2.refresh_model_ids()
            except Exception as ex:                         # noqa: BLE001
                sys.stderr.write("[model] 配置已写，但热加载失败：%s（重启后生效）\n" % ex)
            print("[model] %s" % msg)
            return 0
    if e is None:
        sys.stderr.write("[model] 目录里没找到 %s（先 xlly model add 名字|id|地址）\n" % q)
        return 1
    if not key:
        # 只问状态：绝不回显 key
        print("%s（id=%s）：%s" % (e.name, e.id, model_keys.masked(e.id)))
        print("配 key：xlly model key %s <key>" % q)
        return 0
    base = _bv or mc.entry_alias_url(e) or mc.provider_info(e.provider).get("base_url", "")
    ok, msg = model_keys.activate_with_key(e.id, key, base_url=base,
                                           label=e.name or e.id)
    if not ok:
        sys.stderr.write("[model] %s\n" % msg)
        return 1
    try:
        from .. import config as _c2
        _c2.apply(_cl.load())
        _c2.refresh_model_ids()
    except Exception as ex:                                 # noqa: BLE001
        sys.stderr.write("[model] 配置已写，但热加载失败：%s（重启后生效）\n" % ex)
    print("[model] %s" % msg)
    return 0


def _model_switch(argv):
    """`xlly model switch [<编号|名字>] [--restart] [--json]`：一键切换模型。

    [2026-11-07 用户要求「启动菜单添加切换模型」] 菜单项 8) 就是调这个。
    云端与本地 janas（.jns）在同一张清单里，编号/名字都能用；不带参数时
    列清单并交互选择（非终端只列清单，不卡住 CI/管道）。
    """
    from .. import model_switch as ms
    json_out = "--json" in argv
    restart = "--restart" in argv
    args = [a for a in argv if not a.startswith("-")]
    cands = ms.candidates()
    if json_out:
        print(json.dumps(ms.to_json(cands), ensure_ascii=False, indent=2))
        return 0
    target = args[0] if args else ""
    if not target:
        print(ms.render(cands))
        if not sys.stdin.isatty():
            # 非终端（管道/CI/菜单重定向）：只列清单就退出，绝不卡在读输入上
            return 0
        try:
            target = input("输入编号或名字切换（回车退出）: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not target:
            print("已取消：模型没改。")
            return 0
    ok, msg = ms.apply(target, restart=restart)
    print(msg)
    return 0 if ok else 1


_ADD_USAGE = ("用法：xlly model add 显示名|接口id   或   "
              "xlly model add 显示名|接口id|端点地址\n"
              "例：xlly model add 我的中转|gpt-4o-mini|https://xx.com/v1")

#: cmd_add 是 REPL `/models` 面板的实现，提示语得换回 CLI 写法。
_ADD_HINT_MAP = (("/models add", "xlly model add"),
                 ("/models use", "xlly model use"),
                 ("/models 就能看到它", "xlly model list 就能看到它"))


def _model_add(rest) -> int:
    """`xlly model add`：CLI 侧校验参数后转发到 `/models add`，退出码如实返回。

    [2026-11-11 修·退出码骗人] 原来 `_mc2.cmd_add(...); return 0`：用法错误
    （没给名字/id、段数超了）也只打印一句就返回 0，脚本据此以为加成功。
    同时 cmd_add 的提示写 `/models add`，CLI 用户照着敲会被当成未知命令。
    这里先做参数校验（错了 rc=2），输出里的斜杠命令换成 CLI 写法，最后用
    「刚加的模型是否真进了目录」判定写入成败。
    """
    spec = " ".join(rest).strip()
    if not spec:
        sys.stderr.write("[model] %s\n" % _ADD_USAGE)
        return 2
    parts = [p.strip() for p in spec.split("|")]
    if len(parts) < 2:
        sys.stderr.write("[model] 名字和 id 要分开给，中间用竖线隔开\n%s\n" % _ADD_USAGE)
        return 2
    if len(parts) > 4:
        sys.stderr.write("[model] 最多 4 段（显示名|接口id|端点地址|上下文长度），"
                         "收到 %d 段\n%s\n" % (len(parts), _ADD_USAGE))
        return 2
    name, mid = parts[0], parts[1]
    if not name or not mid:
        sys.stderr.write("[model] 显示名和接口 id 都不能为空\n%s\n" % _ADD_USAGE)
        return 2
    ctx = parts[3] if len(parts) > 3 else ""
    if ctx:
        try:
            int(ctx)
        except ValueError:
            sys.stderr.write("[model] 第 4 段上下文长度要是整数，收到 %r\n" % ctx)
            return 2
    from .. import models_catalog as mc
    from . import models_cmd as _mc2
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        _mc2.cmd_add(spec)
    out = buf.getvalue()
    for _old, _new in _ADD_HINT_MAP:
        out = out.replace(_old, _new)
    sys.stdout.write(out)
    try:
        added = any(e.id == mid for e in mc.custom_models())
    except Exception:                                        # noqa: BLE001
        added = True            # 读回失败不误报失败；cmd_add 已打印真实原因
    if not added:
        sys.stderr.write("[model] 保存后目录里没查到 %s，请检查配置是否有写入权限\n" % mid)
        return 1
    return 0


def cmd_model(argv) -> int:
    """`xlly model`：列出 / 切换 / 配 key / 加自定义模型。

    [2026-10-26 用户要求「所有模型都能配 key」] 从「只列预设+切换」扩成
    list / key / use / add / cur 入口，与 /models 和 TUI 设置面同一份数据
    （models_catalog + model_keys），不再各写一套。
    """
    if "--help" in argv or "-h" in argv:
        print(_HELP_MODEL)
        return 0
    json_out = "--json" in argv
    args = [a for a in argv if not a.startswith("-")]
    sub = str(args[0]).lower() if args else ""
    if sub in ("", "list", "ls"):
        return _model_list(json_out)
    if sub in ("cur", "current"):
        name, mid, label, _ctx, _src = _current_model_info()
        if json_out:
            print(json.dumps({"current": name, "id": mid, "provider": label},
                             ensure_ascii=False, indent=2))
        else:
            print("当前模型：%s（id=%s，厂商 %s）" % (name, mid or "未知", label))
        return 0
    if sub in _MODEL_SUBS:
        rest = args[1:]
        if sub in ("use", "set"):
            return _model_use(rest[0] if rest else "")
        if sub == "key":
            return _model_key(rest)
        if sub == "switch":
            # 位置参数在 args 里，--restart/--json 被上面的过滤摘掉了，补回去
            return _model_switch(rest + [a for a in argv if a.startswith("-")])
        if sub == "add":
            return _model_add(rest)
    # 兼容旧写法：xlly model <名字> 直接切换
    if args:
        return _model_use(args[0])
    current = _cfg.model_label(_cfg.MODEL)
    presets = _cl.list_presets()
    if json_out:
        print(json.dumps({"current": current, "presets": presets},
                         ensure_ascii=False, indent=2))
    else:
        print("当前模型：%s" % current)
        if presets:
            print("预设：" + "，".join(presets))
        print("模型清单/配 key：xlly model list / xlly model key <名字> <key>")
    return 0


_GETTABLE = ("openai.model", "openai.base_url", "permission.level",
             "permission.auto.max_risk", "agent.max_steps", "provider")

#: permission.auto.max_risk 合法值（与 core/approval_memory.RISK_ORDER 对齐）
_PERM_RISKS = ("safe", "caution", "dangerous", "critical")


def _cfg_lookup(cfg, dotted):
    """按点分路径逐层取值；路径不存在返回 None。"""
    node = cfg
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def _set_nested_value(dotted, value):
    """写嵌套点分键（如 permission.auto.max_risk），返回 (ok, old, err)。

    [2026-11-11 修·配置静默不生效] set_value 会把含点的 key 当**字面键**写
    （`"auto.max_risk" = ...`），嵌套表 permission.auto.max_risk 从没被改，
    于是命令打印成功、运行时仍读默认值。这里先定位真实叶子路径，重建父表，
    再交给 set_value 写 section 下真正的子表。
    """
    parts = dotted.split(".")
    if len(parts) < 3:
        return False, None, "不是嵌套键：%s" % dotted
    section = parts[0]
    cfg = _cl.load()
    old = _cfg_lookup(cfg, dotted)
    node = cfg.get(section)
    if not isinstance(node, dict):
        return False, old, "没有配置段：%s" % section

    def _merge(cur, path, val):
        out = dict(cur) if isinstance(cur, dict) else {}
        if len(path) == 1:
            out[path[0]] = val
        else:
            out[path[0]] = _merge(out.get(path[0]), path[1:], val)
        return out

    new_child = _merge(node.get(parts[1]), parts[2:], value)
    ok, _old_sub, err = _cl.set_value(section, parts[1], new_child)
    return ok, old, err


def _model_id_known(q):
    """模型目录里是否有这个 id/名字（只用于提示，不用于拒绝写入）。"""
    from .. import models_catalog as mc
    q = str(q or "").strip()
    if not q:
        return True
    low = q.lower()
    try:
        entries = list(mc.builtin_models()) + list(mc.custom_models())
    except Exception:                                        # noqa: BLE001
        return True
    return any(str(e.id).lower() == low or str(e.name).lower() == low
               for e in entries)


def _max_risk_note(value):
    """max_risk=critical 的可见性提示。

    [2026-11-11 修·用户可见性] CAP_CEILING 是审批记忆的设计上限：配置成
    critical 也会在运行时被压回 dangerous（core/approval_memory.py）。
    行为不改，但要让用户看见「配了 critical、实际生效 dangerous」。
    """
    if str(value or "").strip().lower() != "critical":
        return ""
    try:
        from ..core.approval_memory import CAP_CEILING as _cap
    except Exception:                                        # noqa: BLE001
        _cap = "dangerous"
    return ("[config] 注意：permission.auto.max_risk=critical 超过审批记忆上限 "
            "%s；critical 永不记忆，运行时实际生效 %s\n" % (_cap, _cap))


def cmd_config(argv) -> int:
    """`xlly config`：查看/设置配置（脱敏）。"""
    if "--help" in argv or "-h" in argv:
        print(_HELP_CONFIG)
        return 0
    json_out = "--json" in argv
    rest = [a for a in argv if not a.startswith("--")]
    if rest and rest[0] == "get" and len(rest) >= 2:
        key = rest[1]
        if key not in _GETTABLE:
            sys.stderr.write("[config] 只读白名单：%s\n" % " ".join(_GETTABLE))
            return 2
        cfg = _cl.load()
        val = _cfg_lookup(cfg, key)
        print(json.dumps(val, ensure_ascii=False) if json_out else str(val))
        if key == "permission.auto.max_risk":
            sys.stderr.write(_max_risk_note(val))
        return 0
    if rest and rest[0] == "set":
        # [2026-11-10 修·静默失败] 原来只认 4 段 `<set> <section> <key> <value>`；
        # 用户按 get 的点分习惯执行 `set agent.max_steps 60`（3 段）时，
        # 条件不成立 → 落到「打印整份配置」并返回 0，看起来成功、实际一个字没写。
        # 现在两种写法都认；认不出就明确报用法错误，不再伪装成功。
        # [2026-11-11 修·参数被静默忽略] 4 段写法后面多给的参数原来被丢掉
        # （`set agent max_steps 30 extra` 返回 0、只写 30）。现在段数不对就报用法。
        if len(rest) == 4:
            section, key, value = rest[1], rest[2], rest[3]
        elif len(rest) == 3 and "." in rest[1]:
            section, _, key = rest[1].partition(".")
            value = rest[2]
        else:
            from ..i18n import t as _t
            sys.stderr.write("[config] %s\n" % _t("config.set_usage"))
            return 2
        full = "%s.%s" % (section, key)
        if full not in _GETTABLE and key not in ("model", "level"):
            sys.stderr.write("[config] 白名单外键：%s.%s\n" % (section, key))
            return 2
        # [2026-11-11 修·非法值静默接受] 风险上限是权限守卫的闸门，写错值不能
        # 假装成功：运行时认不出会 fail-closed 回默认 caution，与用户意图相反。
        if full == "permission.auto.max_risk" and value not in _PERM_RISKS:
            sys.stderr.write("[config] permission.auto.max_risk 只接受 %s，"
                             "收到 %r；已拒绝写入\n"
                             % (" / ".join(_PERM_RISKS), value))
            return 2
        if "." in key:
            ok, old, err = _set_nested_value(full, value)
        else:
            ok, old, err = _cl.set_value(section, key, value)
        if not ok:
            sys.stderr.write("[config] 写入失败：%s\n" % err)
            return 1
        print("[config] %s.%s = %s（原 %s）" % (section, key, value, old))
        # [2026-11-11 修·用户可见性] 显式写目录外的模型不拒绝（自定义端点/
        # 中转合法），但要告诉用户目录里没有它，别以为拼错了也「成功」。
        if full == "openai.model" and not _model_id_known(value):
            sys.stderr.write(
                "[config] 注意：模型目录里没有 %r（自定义端点/中转可忽略；"
                "要登记请用 xlly model add 名字|id|地址）\n" % value)
        if full == "permission.auto.max_risk":
            sys.stderr.write(_max_risk_note(value))
        return 0
    cfg = _cl.redact(_cl.load())
    if json_out:
        print(json.dumps(cfg, ensure_ascii=False, indent=2, default=str))
    else:
        for sec in sorted(cfg):
            if not isinstance(cfg[sec], dict):
                print("%s = %s" % (sec, cfg[sec]))
                continue
            for k, v in sorted(cfg[sec].items()):
                if isinstance(v, dict):
                    print("%s.%s = {...}" % (sec, k))
                else:
                    print("%s.%s = %s" % (sec, k, v))
    return 0
