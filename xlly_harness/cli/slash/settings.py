# -*- coding: utf-8 -*-
"""设置与界面：setup/models/config/test/preset/pick、i18n、params、视图。

本文件由 cli/slash_commands.py 按域切出；对外符号仍经主文件重导出。
"""

import sys
from ... import config
from ...quiet import note as _qnote
from ...ui import C
from ..banner import _banner

from .common import (
    _RPL,
    _UNHANDLED,
)


def _slash_setup_cmds(op, a1, a2):
    """本地设置类命令（不调模型、零 token）：setup/models/config/test/preset/pick。"""
    if op in ("/setup", "/settings"):
        from .. import setup as _setupmod
        from ... import config_loader as _cl
        try:
            _setupmod.wizard(_cl.load(), first_run=False)
        except (EOFError, KeyboardInterrupt):
            print()
        # 菜单里可能直接改过配置，回来统一种热加载
        try:
            from ... import config as _cfgmod
            _cfgmod.apply(_cl.load())
            _cfgmod.refresh_model_ids()
        except Exception as _e:
            _qnote(_e, "repl:setup reload")
        return None
    if op == "/models":
        from .. import models_cmd as _mcmd
        try:
            _mcmd.handle(a1, a2)
        except (EOFError, KeyboardInterrupt):
            print()
        return None
    if op == "/config":
        from .. import menu as _mnu
        _mnu.show_config(config.CFG)
        return None
    if op == "/test":
        from .. import menu as _mnu
        _mnu.test_connection(config.CFG)
        return None
    if op == "/preset":
        from .. import setup as _setupmod
        from ... import config_loader as _cl
        cfg2 = _cl.load()
        cfg2, changed = _setupmod._apply_preset(cfg2)
        if changed and _cl.save(cfg2):
            from ... import config as _cfgmod
            _cfgmod.apply(cfg2)
            print(f"{C.GREEN}已保存并生效{C.RESET}")
        return None
    if op == "/pick":
        from .. import media_picker
        if not media_picker.available():
            print(f"{C.RED}[!] 需要 termux-api{C.RESET}")
            return None
        kind = (a1 or "any").strip().lower()
        if kind in ("image", "img", "photo", "pic"):
            paths = media_picker.pick_image(multi=True)
        else:
            paths = media_picker.pick_file(multi=True, kind=kind)
        if not paths:
            print(f"{C.DIM}(未选择){C.RESET}")
            return None
        print(f"{C.GREEN}[ok] 已选中 {len(paths)} 个：{C.RESET}")
        for p in paths:
            print(f"  - {p}")
        # 存入全局，下次输入自动带上
        _RPL()._PICKED_FILES = paths
        print(f"{C.DIM}下次发消息时会自动带上这些文件{C.RESET}")
        return None
    return _UNHANDLED


def _slash_i18n_cmd(op, a1):
    """`/language`（别名 `/locale`）：界面语言查看与切换（G9，2026-10-29）。

    与 `/lang` 的区别：`/lang` 是 agents_lang 的设备间协议语言（在
    `_slash_arch_cmds` 里），本命令只改**界面文本**语言，两者互不影响。
    新增的界面文本一律走 `tui_i18n.t()`，不再写死。
    """
    if op not in ("/language", "/locale"):
        return _UNHANDLED
    from .. import tui_i18n as _i18n
    _langs = " / ".join(_i18n.available())
    # [2026-11-09 R136.66] 用 normalize 归一（`zh-tw` / `ZH-TW` -> `zh-TW`）；
    # 不能用 `.lower()`，否则带地区码的语种永远匹配不上。
    code = _i18n.normalize(a1)
    if not code:
        print(_i18n.t("language.current", name=_i18n.language_name(),
                      code=_i18n.current(), langs=_langs))
        print(_i18n.t("language.usage"))
        return None
    if code not in _i18n.available():
        print("%s[!!] %s%s" % (C.YELLOW,
                               _i18n.t("language.unknown", code=code,
                                       langs=_langs), C.RESET))
        print(_i18n.t("language.usage"))
        return None
    ok, err = _i18n.set_language(code)
    print(_i18n.t("language.switched", name=_i18n.language_name(code),
                  code=code))
    if ok:
        print("%s[ok] %s%s" % (C.GREEN, _i18n.t("language.saved"), C.RESET))
    else:
        print("%s[!!] %s%s" % (C.YELLOW,
                               _i18n.t("language.save_failed", err=err),
                               C.RESET))
    return None


def _slash_params_cmd(op, client):
    """`/params` 与 `/banner`：重读配置并打印当前生效参数。"""
    if op not in ("/params", "/banner"):
        return _UNHANDLED
    # [2026-09-29] 状态栏只在启动时画一次，改完配置看不到变化。
    # 这里重读磁盘配置 -> 回灌内存 -> 重画横幅，并直接列出当前生效参数。
    from ... import config_loader as _cl
    from ... import config as _cfg
    _c = _cl.load()
    try:
        _cfg.apply(_c)
    except Exception:
        _qnote(sys.exc_info()[1], "cli/repl:2288")
        pass
    # [2026-09-29 fix2] 这里改成直接打印 status_facts()：跟状态栏同一份
    # 数据，界面上看到的数字就是后面真正发给模型的参数。
    _ff = _cfg.status_facts()
    _pre_raw = _ff.get("preset_key") or "(未设)"
    _eff_raw = _ff.get("effort_key") or "-"
    _pre_txt = _ff.get("preset") or _pre_raw
    _eff_txt = _ff.get("effort") or "-"
    if _pre_txt != _pre_raw:
        _pre_txt = f"{_pre_txt}（{_pre_raw}）"
    if _eff_txt != _eff_raw:
        _eff_txt = f"{_eff_txt}（{_eff_raw}）"
    print(f"{C.BOLD}当前生效参数{C.RESET}")
    print(f"  模型      {C.CYAN}{_ff.get('model') or '-'}{C.RESET}"
          f"  {C.DIM}接口 {_ff.get('model_id') or '-'}{C.RESET}")
    print(f"  预设      {C.CYAN}{_pre_txt}{C.RESET}")
    print(f"  思考档位  {C.CYAN}{_eff_txt}{C.RESET}")
    print(f"  温度      {C.CYAN}{_ff.get('temperature')}{C.RESET}")
    print(f"  上下文窗  {C.CYAN}{_ff.get('ctx_window')}{C.RESET}"
          f"  {C.DIM}({_cfg.human_tokens(_ff.get('ctx_window'))}){C.RESET}")
    print(f"  最大输出  {C.CYAN}{_ff.get('out_cap') or '-'}{C.RESET}"
          + (f"  {C.DIM}({_cfg.human_tokens(_ff.get('out_cap'))}){C.RESET}"
             if _ff.get("out_cap") else ""))
    # [2026-09-30] 预设标签 vs 实际参数：手动改过参数后标签仍显示预设名
    # （如"均衡"），会让人误以为参数还是预设值。这里把偏离字段列出来，
    # 全项目参数对账（HANDOFF 3.3）实测发现的残留不一致点。
    try:
        from ...config_loader import PRESETS as _PRE
        _pk = (_ff.get("preset_key") or "").strip()
        if _pk and _pk in _PRE:
            _dev = []
            for _sec in ("model_params", "agent"):
                for _k, _pv in (_PRE[_pk].get(_sec) or {}).items():
                    _cur = ((_cfg.CFG or {}).get(_sec) or {}).get(_k)
                    if _cur is None:
                        continue
                    # 统一字符串比较，避免 int/str/bool 型别误报
                    if str(_cur).strip('"').lower() != str(_pv).lower():
                        _dev.append(f"{_k}：当前 {_cur}，预设 {_pv}")
            if _dev:
                print(f"  {C.YELLOW}已偏离「{_pre_txt}」预设的参数"
                      f"（手动改过，以当前值为准）：{C.RESET}")
                for _d in _dev[:10]:
                    print(f"    {C.YELLOW}-{C.RESET} {_d}")
                if len(_dev) > 10:
                    print(f"    {C.DIM}…等共 {len(_dev)} 项{C.RESET}")
    except Exception:
        _qnote(sys.exc_info()[1], "cli/repl:preset_dev")
    _banner(client)
    print(f"  {C.DIM}注：以上即运行时真正生效的参数，界面显示与调用参数同源；"
          f"改完需重启 xlly 生效{C.RESET}")
    return None


def _slash_view_cmds(op, a1):
    """`/tokens` `/persona` `/r|reason` `/more`。"""
    from ...state import STATE
    if op == "/tokens":
        from ...storage import token_stats
        sub = a1.strip().lower() if a1 else ""
        if sub == "reset":
            token_stats.reset()
            print(f"{C.GREEN}[ok] 已重置全局统计{C.RESET}")
            return None
        if sub == "reset-session":
            token_stats.reset(session=STATE.get("session", "default"))
            print(f"{C.GREEN}[ok] 已重置会话统计{C.RESET}")
            return None

        d = token_stats.get()
        print(f"{C.BOLD}Token 统计{C.RESET}")
        print(f"  全局  {token_stats.fmt(d['total'])}")
        print()
        print(f"{C.BOLD}按会话{C.RESET}")
        for name, b in sorted(d["by_session"].items()):
            print(f"  {name:<24} {token_stats.fmt(b)}")
        print()
        print(f"{C.BOLD}按模型{C.RESET}")
        for name, b in sorted(d["by_model"].items()):
            print(f"  {config.model_label(name):<24} {token_stats.fmt(b)}")
        if d.get("updated"):
            print()
            print(f"  {C.DIM}更新于 {d['updated'][:19]}{C.RESET}")
        print()
        print(f"  {C.DIM}/tokens reset          重置全局{C.RESET}")
        print(f"  {C.DIM}/tokens reset-session  重置当前会话{C.RESET}")
        return None
    if op == "/persona":
        from ...persona.store import (list_personas, get_current,
                                     set_current, get_persona)
        parts = a1.split(maxsplit=1) if a1 else []
        if not parts:
            cur = get_current()
            print(f"{C.BOLD}人格{C.RESET}（当前：{C.GREEN}{cur}{C.RESET}）")
            for p in list_personas():
                mark = "*" if p["name"] == cur else " "
                print(f"  [{mark}] {C.CYAN}{p['name']:<12}{C.RESET} "
                      f"{p['label']:<8} {C.DIM}{p['desc']}{C.RESET}")
            print()
            print(f"  {C.DIM}/persona <名字>  切换{C.RESET}")
        else:
            name = parts[0]
            pp = get_persona(name)
            if not pp:
                print(f"{C.RED}[!!] 不存在：{name}{C.RESET}")
            else:
                set_current(name)
                print(f"{C.GREEN}[ok] 人格 -> {pp['label']}（{name}）{C.RESET}")
                print(f"{C.DIM}  下一轮生效{C.RESET}")
        return None
    if op in ("/r", "/reason"):
        # [2026-09-28] 移除冗余的 global _RPL()._REASONING_BUF（此处只读取，不赋值）
        if not _RPL()._REASONING_BUF:
            print(f"{C.DIM}(本轮没有思考内容){C.RESET}")
        else:
            n = len(_RPL()._REASONING_BUF)
            print(f"\n{C.DIM}── 思考全文（{n} 字）──{C.RESET}")
            print(f"{C.DIM}{_RPL()._REASONING_BUF}{C.RESET}")
            print(f"{C.DIM}── 结束 ──{C.RESET}\n")
        return None
    if op == "/more":
        if not _RPL()._LAST_REPLY.get("text"):
            print(f"{C.DIM}(还没有回答可看){C.RESET}")
        else:
            print(f"\n  {C.DIM}── 上一条回答 · {_RPL()._LAST_REPLY['ts']} ──{C.RESET}")
            print(_RPL()._LAST_REPLY["text"])
            print(f"  {C.DIM}── 结束 ──{C.RESET}\n")
        return None
    return _UNHANDLED
