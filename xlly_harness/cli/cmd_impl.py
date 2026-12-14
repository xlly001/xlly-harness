"""legacy REPL 斜杠命令实现（原 `cli/commands.py`，2026-10-29 改名）。

为什么改名
----------
仓库里同时存在 `cli/commands.py`（本文件，363 行实现）与 `cli/commands/`
（D7.2 命令元数据包，只有 registry、没有执行逻辑）。Python 导入时**包优先于
同名模块**，于是 `from . import commands` 拿到的是包，`commands.handle` 抛
AttributeError，被 `slash_commands._try_commands_module` 的
`except Exception: return False` 吞掉 —— 27 条 HELP 里列出的命令运行期一律
显示「未知命令」。改为 `cmd_impl.py` 后与元数据包彻底分离。

回归：`tests/cli_command_registry_test.py` 扫描本文件的命令字面量；
`tests/cli_subcommands_test.py` / `behavior_test.py` 覆盖分发路径。
"""
import json
import os
from .. import config, logger
from ..state import STATE, current_model
from ..ui import C, print_paged
from ..storage import memory, sessions
from ..storage import jobs as jobstore
from ..tools.registry import list_names
from ..tools.shell import abs_path
from ..tools.android import get_battery
from ..tools.web import is_online
from .help_text import HELP


def handle(cmd_line, history, app):
    parts = cmd_line.split(maxsplit=2)
    op = parts[0].lower()
    arg1 = parts[1].strip() if len(parts) > 1 else ""
    arg2 = parts[2].strip() if len(parts) > 2 else ""

    if op in ("/exit", "/quit", "/q"):
        return False, history
    if op == "/menu":
        return "menu", history
    if op == "/setup":
        return "setup", history
    if op == "/help":
        print(HELP)
    elif op == "/clear":
        history = [{"role": "system", "content": app.make_system_prompt()}]
        print(f"{C.GREEN}已清空{C.RESET}")
    elif op == "/config":
        from . import menu as m
        m.show_config(config.CFG)
    elif op == "/test":
        from . import menu as m
        m.test_connection(config.CFG)
    elif op == "/logo":
        from . import logo as lm
        if not arg1:
            print(f"当前：{C.GREEN}{lm.get_preferred()}{C.RESET}")
            print(f"可选：{'、'.join(lm.list_logos())}")
        elif arg1 == "preview":
            lm.preview_all()
        else:
            if lm.set_preferred(arg1):
                print(f"{C.GREEN}已切换为 {arg1}{C.RESET}")
                print()
                print(lm.render(arg1))
            else:
                print(f"{C.RED}未知风格：{arg1}{C.RESET}")
    elif op in ("/model", "/models", "/usage", "/history", "/tools", "/save",
                "/load", "/power", "/battery", "/net", "/pager"):
        history = _cmd_info(op, arg1, arg2, history, app)
    elif op == "/memory":
        _cmd_memory(arg1, arg2)
    elif op in ("/job", "/jobs", "/joblog", "/kill"):
        _cmd_jobs(op, cmd_line, arg1, arg2)
    elif op in ("/cd", "/pwd", "/ls"):
        history = _cmd_fs(op, arg1, history, app)
    elif op == "/log":
        _cmd_log(arg1, arg2)
    elif op == "/reload":
        _cmd_reload(arg1)
    elif op == "/upgrade":
        from . import upgrade_cmd
        upgrade_cmd.show_upgrade()
    elif op == "/backup":
        from . import upgrade_cmd
        upgrade_cmd.do_backup(arg1)
    elif op == "/backups":
        from . import upgrade_cmd
        upgrade_cmd.list_backups()
    elif op == "/rollback":
        # [2026-10-05] 分两条路，避免混用：
        #   /rollback --turn [...]  -> 每轮文件快照（agent 改用户代码的回滚点）
        #   /rollback <name>        -> 整包备份（self_upgrade 的 BACKUP_DIR）
        from . import upgrade_cmd
        if (arg1 or "").strip() in ("--turn", "-t", "turn"):
            from . import turn_undo
            turn_undo.handle(arg2)
        else:
            upgrade_cmd.do_rollback(arg1)
    elif op == "/check":
        from . import upgrade_cmd
        upgrade_cmd.do_check()
    elif op == "/plugins":
        from . import upgrade_cmd
        upgrade_cmd.list_plugins()
    elif op == "/self":
        from . import self_cmd
        self_cmd.show()
    elif op == "/voice":
        return "voice", history
    elif op == "/rag":
        _cmd_rag(arg1, arg2)
    elif op == "/unlock":
        _cmd_unlock(arg1)
    else:
        print(f"{C.RED}未知命令，/help 查看{C.RESET}")
    return True, history


def _cmd_info(op, arg1, arg2, history, app):
    """模型/用量/历史/存档/省电/电量/网络/分页（无副作用的内省类命令）。"""
    if op == "/model":
        if arg1:
            STATE["model"] = arg1
            print(f"{C.GREEN}模型 -> {arg1}{C.RESET}")
        else:
            # [2026-09-29 fix2] 显示正式名，与状态栏/横幅同源；接口 id 只作
            # dim 附注，避免同一台机器上两处写两种名字。
            from .. import config as _cfgmod2
            _mid = current_model()
            print(f"当前：{C.GREEN}{_cfgmod2.model_label(_mid)}{C.RESET}"
                  f"  {C.DIM}({_mid}){C.RESET}")
    elif op == "/models":
        # 模型目录：预置一堆模型让用户挑，填 key 就能用；也支持自定义。
        # cmd_line 是按 maxsplit=2 切的，arg2 天然就是完整剩余串。
        from . import models_cmd
        models_cmd.handle(arg1, arg2)
    elif op == "/usage":
        t = STATE["tokens"]
        print(f"调用 {t['calls']} 次，"
              f"prompt {t['prompt']} + completion {t['completion']} = {t['total']} tokens")
    elif op == "/history":
        print(f"当前 {len(history)} 条消息")
    elif op == "/tools":
        print("、".join(list_names()))
    elif op == "/save":
        sessions.save(history)
        print(f"{C.GREEN}已保存{C.RESET}")
    elif op == "/load":
        loaded = sessions.load()
        if loaded:
            history = loaded
            print(f"{C.GREEN}已加载 {len(history)} 条{C.RESET}")
        else:
            print(f"{C.RED}无存档{C.RESET}")
    elif op == "/power":
        STATE["power_save"] = not STATE["power_save"]
        # [2026-10-29 修·真缺陷] 原来无条件写 history[0]；而
        # `slash_commands._try_commands_module` 传进来的是空列表，
        # 于是 /power 必抛 `IndexError: list assignment index out of range`，
        # 被上层 `except Exception: return False` 吞成「未知命令」。
        if history:
            history[0] = {"role": "system",
                          "content": app.make_system_prompt()}
        print(f"{C.GREEN}省电：{'开' if STATE['power_save'] else '关'}{C.RESET}")
    elif op == "/battery":
        pct, st = get_battery()
        print(f"电量 {pct}%，{st}" if pct is not None else "无法读取")
    elif op == "/net":
        print(f"{'在线' if is_online() else '离线'}")
    elif op == "/pager":
        if arg1.lower() == "on":
            STATE["pager"] = True
        elif arg1.lower() == "off":
            STATE["pager"] = False
        print(f"分页：{'开' if STATE['pager'] else '关'}")
    return history


def _cmd_memory(arg1, arg2) -> None:
    """长记忆：recall / stats / graph / audit / --all / 默认列分层记忆（保持旧行为）。"""
    _sub = str(arg1 or "").strip().lower()
    if _sub in ("audit", "卫生", "check"):
        # [2026-11-03 记忆卫生] 只读审计 + 可选修复计划（默认只预览）
        from ..memory import audit as _A
        print(_A.format_text(_A.run()))
        _rest = str(arg2 or "").strip().lower()
        if _rest:
            from ..memory import remediate as _RM
            plan = _RM.fix_plan()
            if not plan["moves"] and not plan["duplicates"]:
                print(f"{C.GREEN}没有可修复的问题。{C.RESET}")
                return
            if plan["moves"]:
                print(f"{C.BOLD}层级迁移建议{C.RESET}（{len(plan['moves'])} 条）：")
                for m in plan["moves"]:
                    print("  %s @ %s → %s 层（置信度 %.2f）"
                          % (m["key"], m["scope"], m["to_layer"],
                             m["confidence"]))
            if plan["duplicates"]:
                print(f"{C.YELLOW}需人工确认的重复 key{C.RESET}：%d 组"
                      "（内容可能不同，不自动合并）" % len(plan["duplicates"]))
                for d in plan["duplicates"][:5]:
                    print("  %s ×%d（%s）" % (d["key"], d["count"],
                                              "、".join(d["scopes"][:3])))
            _apply = "apply" in _rest
            if not _apply:
                print(f"{C.DIM}预览模式：加 --apply 执行层级迁移"
                      f"（重复项永远不自动删）{C.RESET}")
                return
            for m in plan["moves"]:
                res = _RM.move(m["key"], m["scope"], m["to_layer"],
                               dry_run=False)
                if res.get("ok"):
                    print(f"{C.GREEN}[ok]{C.RESET} {res.get('done')}")
                else:
                    print(f"{C.RED}[!!]{C.RESET} {m['key']}: "
                          f"{res.get('error')}")
        return
    if _sub in ("graph", "relations", "relation", "g"):
        # [2026-10-31 P2] 关系图只读视图（与 /v1/memory/graph、memory_graph 工具同源）
        from ..memory import graph as _g
        _q = str(arg2 or "").strip()
        try:
            if _q:
                rows = _g.recall(_q, session=STATE.get("session"), limit=12)
                if not rows:
                    print(f"{C.DIM}(关系图里没有匹配){C.RESET}")
                for r in rows:
                    via = (f" {C.DIM}← {r.get('via')}{C.RESET}"
                           if r.get("via") else "")
                    print(f"  {C.YELLOW}{r['name']}{C.RESET} "
                          f"[{C.DIM}{r['kind']}{C.RESET}] "
                          f"提及 {r['mentions']} 次{via}")
            else:
                snap = _g.snapshot(20)
                print(f"{C.BOLD}记忆关系图{C.RESET}  "
                      f"{len(snap['entities'])} 实体 / "
                      f"{len(snap['relations'])} 关系")
                for e in snap["entities"][:20]:
                    print(f"  {C.YELLOW}{e['name']}{C.RESET} "
                          f"[{C.DIM}{e['kind']}{C.RESET}] "
                          f"提及 {e.get('mentions', 0)} 次")
                for rel in snap["relations"][:20]:
                    print(f"  {C.DIM}{rel['src']} --{rel['rel']}--> "
                          f"{rel['dst']}{C.RESET}")
        except Exception as e:                               # noqa: BLE001
            print(f"{C.RED}关系图读取失败：{e}{C.RESET}")
        return
    if _sub in ("recall", "search", "r"):
        _q = str(arg2 or "").strip()
        if not _q:
            print(f"{C.RED}用法：/memory recall <关键词>{C.RESET}")
        else:
            from ..memory import longterm as _lt
            for ln in _lt.recall_lines(_q, top=8):
                print("  " + ln)
    elif _sub in ("stats", "stat", "info"):
        from ..memory import longterm as _lt
        _st = _lt.stats()
        print(f"{C.BOLD}长记忆{C.RESET}  {_st['total']} 条  "
              f"{C.DIM}{_st['db']}{C.RESET}")
        for _sc, _n in sorted(_st["by_scope"].items()):
            print(f"  {C.YELLOW}{_sc}{C.RESET} = {_n}")
        if not _st["total"]:
            print(f"{C.DIM}(空：用 memory_remember 或 /memory add 写入){C.RESET}")
    elif arg1 == "--all":
        rows = memory.all_(all_scopes=True) if not arg2 else memory.search(arg2, all_scopes=True)
    else:
        rows = memory.all_() if not arg1 else memory.search(arg1)
    if _sub in ("recall", "search", "r", "stats", "stat", "info"):
        return
    if not rows:
        print(f"{C.DIM}(空){C.RESET}")
    else:
        for sc, k, v in rows:
            print(f"  {C.DIM}[{sc}]{C.RESET} {C.YELLOW}{k}{C.RESET} = {v}")


def _cmd_jobs(op, cmd_line, arg1, arg2) -> None:
    """后台任务：/job 起、/jobs 列、/joblog 看、/kill 停。"""
    if op == "/job":
        if not arg1:
            print(f"{C.RED}用法：/job <命令>{C.RESET}")
        else:
            cmd = cmd_line[len("/job "):]
            r = jobstore.start(cmd, cmd[:40])
            if isinstance(r, tuple):
                print(f"{C.RED}启动失败：{r[1]}{C.RESET}")
            else:
                print(f"{C.GREEN}已启动 {r}{C.RESET}：{cmd[:60]}")
    elif op == "/jobs":
        running = jobstore.running()
        if not running:
            print(f"{C.DIM}无运行中任务{C.RESET}")
        else:
            for jid, j in running:
                print(f"  {C.YELLOW}{jid}{C.RESET}  pid={j['proc'].pid}  {j['name']}")
    elif op == "/joblog":
        if not arg1:
            print(f"{C.RED}用法：/joblog <id> [行数]{C.RESET}")
        else:
            n = int(arg2) if arg2.isdigit() else 40
            print_paged(jobstore.tail(arg1, n), STATE["pager_lines"], STATE["pager"])
    elif op == "/kill":
        if not arg1:
            print(f"{C.RED}用法：/kill <id>{C.RESET}")
        else:
            ok, msg = jobstore.kill(arg1)
            print(f"{C.GREEN if ok else C.RED}{msg}{C.RESET}")


def _cmd_fs(op, arg1, history, app):
    """/cd 换目录（重建 system prompt）、/pwd 打印、/ls 列目录。"""
    if op == "/cd":
        target = abs_path(arg1) if arg1 else config.HOME
        if os.path.isdir(target):
            STATE["cwd"] = target
            # [2026-10-29 修·真缺陷] 同 /power：空 history 时不要写 history[0]，
            # 否则 IndexError 被吞成「未知命令」，/cd 永久不可用。
            if history:
                history[0] = {"role": "system",
                              "content": app.make_system_prompt()}
            print(f"{C.GREEN}-> {target}{C.RESET}")
        else:
            print(f"{C.RED}不存在：{target}{C.RESET}")
    elif op == "/pwd":
        print(STATE["cwd"])
    elif op == "/ls":
        try:
            items = sorted(os.listdir(abs_path(arg1 or ".")))
            print_paged("\n".join(items) if items else "(空)",
                        STATE["pager_lines"], STATE["pager"])
        except Exception as e:
            print(f"{C.RED}{e}{C.RESET}")
    return history


def _cmd_log(arg1, arg2) -> None:
    """/log 子命令：无参数保持旧行为（主日志最后 40 行）。"""
    _sub = arg1.lower()
    if not _sub:
        # [0.28 fix] 原来直接把 logger.tail() 的**字典列表**交给 print_paged()
        # （它要字符串，内部 text.splitlines()）—— 敲 /log 必崩。改用 tail_text()。
        print_paged(logger.tail_text(40), STATE["pager_lines"], STATE["pager"])
    elif _sub == "tail":
        n = int(arg2) if arg2.isdigit() else 40
        rows = logger.tail(n)
        lines = []
        for _r in rows:
            lines.append(f"  {_r.get('ts', '')} {_r.get('level', '')} "
                         f"[{_r.get('tag', '')}] {_r.get('msg', '')}")
        print_paged("\n".join(lines) if lines else "(空)",
                    STATE["pager_lines"], STATE["pager"])
    elif _sub == "files":
        rows = logger.list_files() + logger.list_turn_files()
        if not rows:
            print(f"{C.DIM}(无日志文件){C.RESET}")
        else:
            for _it in rows:
                print(f"  {_it['size']:>10} B  {_it['mtime'][:19]}  {_it['name']}")
            print(f"{C.DIM}目录：{logger.log_dir()}{C.RESET}")
    elif _sub == "level":
        _lv = (arg2 or "").upper()
        if not _lv:
            print(f"当前级别：{C.GREEN}{logger.get_level()}{C.RESET}"
                  f"{C.DIM}  用法：/log level <DEBUG|INFO|WARN|ERROR>{C.RESET}")
        elif logger.set_level(_lv):
            print(f"{C.GREEN}日志级别 -> {_lv}{C.RESET}")
        else:
            print(f"{C.RED}用法：/log level <DEBUG|INFO|WARN|ERROR>{C.RESET}")
    elif _sub == "turn":
        n = int(arg2) if arg2.isdigit() else 20
        recs = logger.turn_tail(n)
        if not recs:
            print(f"{C.DIM}(无回合日志){C.RESET}")
        else:
            for _r in recs:
                print(json.dumps(_r, ensure_ascii=False))
    elif _sub in ("on", "off"):
        # 思考正文体积大且含隐私，默认关；这里是运行期开关
        config.LOG_PERSIST_THOUGHTS = (_sub == "on")
        print(f"{C.GREEN}思考持久化 LOG_PERSIST_THOUGHTS -> "
              f"{config.LOG_PERSIST_THOUGHTS}{C.RESET}")
    elif _sub == "prune":
        _n = logger.prune_turns()
        print(f"{C.GREEN}已清理回合日志 {_n} 个文件{C.RESET}")
    else:
        print(f"{C.RED}用法：/log [tail [n]|files|level <DEBUG|INFO|WARN|ERROR>"
              f"|turn [n]|on|off|prune]{C.RESET}")


def _cmd_reload(arg1) -> None:
    """完整热加载：配置 + 新插件 + 改过的工具模块（all=无视指纹）。"""
    from .. import config_loader, hotload
    try:
        config.apply(config_loader.load())
    except Exception as e:
        print(f"{C.RED}配置重载失败：{e}{C.RESET}")
    res = hotload.scan_and_reload(force=(arg1 == "all"), reason="cli")
    print(f"{C.GREEN}已重载{C.RESET}")
    for key, label in (("added", "新加载"), ("reloaded", "重载"),
                       ("removed", "卸载")):
        if res[key]:
            print(f"  {label}：{', '.join(res[key])}")
    if res["new_tools"]:
        print(f"  {C.GREEN}新工具：{', '.join(sorted(set(res['new_tools'])))}{C.RESET}")
    for k, v in res["failed"].items():
        print(f"  {C.RED}失败 {k}：{v}{C.RESET}")
    if not res["changed"] and not res["failed"]:
        print(f"  {C.DIM}没有变化{C.RESET}")


def _cmd_rag(arg1, arg2) -> None:
    """知识库：list / index <路径> / clear。"""
    if arg1 == "clear":
        from ..memory import rag
        rag.clear_all()
        print(f"{C.GREEN}知识库已清空{C.RESET}")
    elif arg1 == "list":
        from ..memory import rag
        rag.init()
        docs = rag.list_docs()
        if not docs:
            print(f"{C.DIM}(知识库为空){C.RESET}")
        else:
            for d in docs:
                print(f"  {d[0]}  ({d[2]} 块)")
    elif arg1 == "index" and arg2:
        from ..memory import rag
        rag.init()
        ok, msg = rag.index_file(arg2)
        print(f"{C.GREEN if ok else C.RED}{msg}{C.RESET}")
    else:
        print(f"{C.RED}用法：/rag list | index <路径> | clear{C.RESET}")


def _cmd_unlock(arg1) -> None:
    """工具解锁：all / reset / list。"""
    if arg1 == "all":
        from ..tools.registry import CORE_TOOLS, TOOL_MAP, unlock
        names = [n for n in TOOL_MAP.keys() if n not in CORE_TOOLS]
        unlock(names)
        print(f"{C.GREEN}已解锁全部 {len(names)} 个工具{C.RESET}")
    elif arg1 == "reset":
        from ..tools.registry import lock_all
        lock_all()
        print(f"{C.GREEN}已重置解锁状态{C.RESET}")
    elif arg1 == "list":
        from ..tools.registry import _UNLOCKED
        if not _UNLOCKED:
            print(f"{C.DIM}(无){C.RESET}")
        else:
            print("、".join(sorted(_UNLOCKED)))
    else:
        print("用法：/unlock all | reset | list")
