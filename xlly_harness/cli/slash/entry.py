# -*- coding: utf-8 -*-
"""命令行识别/归一、设置菜单入口、媒体意图、readline、旧命令兜底转交。

本文件由 cli/slash_commands.py 按域切出；对外符号仍经主文件重导出。
"""

import os
import re
import sys
from ...quiet import note as _qnote
from ...ui import C

COMMAND_WORDS = {
    "save-task", "load-task", "list-task",
    "task", "ckg", "plugin", "batch",
}

_COMMAND_WORDS_CACHE = None

from .common import (
    _RPL,
)


def _route_input(line, state=None):
    """决定一行输入该去哪，返回 (action, payload)。

    action 取值：
      answer    这行是对提问的回答，走 client.answer，绝不投插话
      reject    回答不合法（数字越界 / 这题不许自由输入），提示重输
      interrupt 请求中断当前回合
      steer     普通插话，走 client.steer
      noop      空输入，忽略

    关键：提问进行中（state.active）时，先按「对提问说话」解析。
    连「取消」这种中断词，只要它正好是某个选项，就优先当选项；
    只有不在选项里时才当逃生用的中断。这样等答案期间永远
    不会把用户的回答误投成插话。
    """
    st = _RPL()._ASK_STATE if state is None else state
    s = str(line or "").strip()
    if not s:
        return ("noop", None)
    abort = s.lower() in _RPL()._ABORT_WORDS
    opts = list(st.get("options") or [])
    if st.get("active"):
        from ...tools.ask_tools import resolve_choice
        if opts:
            kind, val = resolve_choice(s, opts)
            if kind == "choice":
                return ("answer", val)
            if abort:
                # 不在选项里的「取消/停」：留个逃生口，
                # 别把用户困在提问里出不来。
                return ("interrupt", None)
            if kind == "invalid":
                return ("reject",
                        f"回 1-{len(opts)} 的数字来选，或直接打字说你的想法")
            if not st.get("allow_input", True):
                return ("reject",
                        f"这个问题只能从选项里选，请输入 1-{len(opts)}")
            return ("answer", s)
        if abort:
            return ("interrupt", None)
        return ("answer", s)
    if abort:
        return ("interrupt", None)
    return ("steer", s)


def _advanced_params(cfg):
    """交互式修改 model_params。就地更新 cfg，返回是否改动过。"""
    changed = False
    while True:
        mp = cfg.setdefault("model_params", {})
        print()
        print(f"{C.BOLD}--- 高级参数 ---{C.RESET}")
        for i, (k, label, _) in enumerate(_RPL()._ADV_FIELDS, 1):
            print(f"  {i}. {label:16s} {mp.get(k, '(默认)')}")
        print(f"  {len(_RPL()._ADV_FIELDS) + 1}. effort            {mp.get('effort', 'low')}")
        print()
        print(f"  {C.DIM}输入编号修改，直接回车返回{C.RESET}")
        try:
            ans = input(_RPL()._rl_prompt(f"{C.BOLD}高级 > {C.RESET}")).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return changed
        if ans in ("", "0", "q"):
            return changed
        if not ans.isdigit():
            print("[!!] 无效输入")
            continue
        idx = int(ans)
        if 1 <= idx <= len(_RPL()._ADV_FIELDS):
            key, label, caster = _RPL()._ADV_FIELDS[idx - 1]
            try:
                raw = input(f"{label} [{mp.get(key, '')}] > ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                return changed
            if not raw:
                continue
            try:
                val = caster(raw)
            except ValueError:
                print(f"[!!] 需要{'整数' if caster is int else '数字'}")
                continue
            mp[key] = val
            changed = True
            print(f"{C.GREEN}[ok] {label} = {val}{C.RESET}")
        elif idx == len(_RPL()._ADV_FIELDS) + 1:
            try:
                raw = input(f"effort [low/high/max] [{mp.get('effort', 'low')}] > ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                print()
                return changed
            if raw in ("low", "high", "max"):
                mp["effort"] = raw
                changed = True
                print(f"{C.GREEN}[ok] effort = {raw}{C.RESET}")
            elif raw:
                print("[!!] 只能是 low / high / max")
        else:
            print("[!!] 未知选项")


def _settings_menu():
    """[2026-10-03] 统一到 setup.wizard。

    以前这里是一套只有 8 项的精简菜单，和 /settings 走的 setup.wizard
    是两套实现 —— 结果「敲 设置」和「敲 /settings」看到的界面不一样，
    新增的配置项只在其中一边。现在全部走 wizard（含 e 全部设置）。
    """
    from .. import setup as _setupmod
    from ... import config_loader as _cl
    try:
        _setupmod.wizard(_cl.load(), first_run=False)
    except (EOFError, KeyboardInterrupt):
        print()
    try:
        from ... import config as _cfgmod
        _cfgmod.apply(_cl.load())
        _cfgmod.refresh_model_ids()
    except Exception as _e:
        _qnote(_e, "slash_commands:_settings_menu reload")


def _reload_self():
    """原地重启 xlly 客户端：execv 换掉进程镜像，加载最新源码。

    客户端是纯 Python（editable 安装），改完源码无需构建，重启进程即生效。
    会话历史存在磁盘上，重启后接着聊。仅在 execv 抛错时返回，调用方据此
    退回普通退出。终端在 input() 期间是熟模式，直接 exec 安全。
    """
    import os as _os
    import subprocess as _sp
    import sys as _sys
    # 安全网：先验证新代码能 import，避免 exec 之后起不来把主人丢在命令行
    try:
        chk = _sp.run([_sys.executable, "-c", "import xlly_harness.cli.repl"],
                      capture_output=True, text=True, timeout=25)
    except Exception as e:
        chk = None
        print(f"{C.YELLOW}[!] 预检未完成({e})，仍尝试重启{C.RESET}")
    if chk is not None and chk.returncode != 0:
        print(f"{C.RED}[!!] 新代码 import 失败，已取消重启（当前会话不受影响）{C.RESET}")
        for ln in (chk.stderr or "").strip().splitlines()[-4:]:
            print(f"{C.DIM}  {ln}{C.RESET}")
        return
    try:
        _sys.stdout.write("\033[0m")
        _sys.stdout.flush()
    except Exception:
        _qnote(sys.exc_info()[1], "cli/repl:2233")
        pass
    argv = [_sys.executable] + list(_sys.argv or [])
    try:
        _os.execv(_sys.executable, argv)
    except Exception as e:
        print(f"{C.RED}[!!] 重启失败: {e}{C.RESET}")
        print(f"{C.DIM}  请手动 /exit 后重新运行 xlly{C.RESET}")


def _help_command_names():
    """从 help_text.HELP 抽出全部 /命令 名（与 completion.py 同源）。"""
    try:
        from ..help_text import HELP
    except Exception:                                   # noqa: BLE001
        return []
    import re as _re
    return _re.findall(r"(/[A-Za-z][\w\-]*)", HELP or "")


def _command_words():
    """全部可作为裸词输入的命令名（带缓存，HELP 是静态常量）。"""
    global _COMMAND_WORDS_CACHE
    if _COMMAND_WORDS_CACHE is None:
        words = set(COMMAND_WORDS)
        for cmd in _help_command_names():
            words.add(cmd.lstrip("/").lower())
        _COMMAND_WORDS_CACHE = words
    return _COMMAND_WORDS_CACHE


def is_command_line(line):
    """这一行该交给命令层，还是该发给模型？

    判定：以 / 开头，或**首词恰好是已知命令名**。
    刻意不做模糊匹配：不认识的首词一律当聊天内容，避免用户正常说话
    （例如「任务完成了」「插件写得不错」）被误当命令吃掉。
    """
    s = str(line or "").strip()
    if not s:
        return False
    if s.startswith("/"):
        return True
    import re as _re
    first = _re.split(r"[\s。，,.!?！？~～]+", s.lower())[0]
    return first in _command_words()


def normalize_command(line):
    """把裸命令补上前缀，并统一子命令大小写。

    `ckg build .`      -> `/ckg build .`
    `/unlock ALL`      -> `/unlock all`   （修掉现存的大小写不一致：
                                          原来 a1 保留原样，/unlock ALL 不生效）
    """
    s = str(line or "").strip()
    if not s or s.startswith("/"):
        # 斜杠命令也要统一子命令大小写
        if s.startswith("/"):
            parts = s.split(maxsplit=2)
            if len(parts) > 1:
                parts[1] = parts[1].lower()
            return " ".join(parts)
        return s
    parts = s.split(maxsplit=2)
    head = parts[0].lower()
    if head not in _command_words():
        return s
    parts[0] = "/" + head
    if len(parts) > 1:
        parts[1] = parts[1].lower()
    return " ".join(parts)


def _try_commands_module(line):
    """把未命中的命令转交 commands.py 的实现。返回 True 表示已处理。

    [2026-10-04 新增] commands.py 是个「孤儿模块」：里面有一批命令的完整实现，
    但它的入口 handle() 全项目没有任何调用点 —— 源码里 2026-09-30 的注释
    也承认了这一点（当时只把 /setup /models /config /test 等少数几个搬了过来，
    注释原文：「commands.py 里有一份实现，而 commands.handle 全项目无人调用」）。

    结果是这些命令长期处于「help 里写着、代码里有、敲下去只得到未知命令」：
      /memory /usage /model /logo /save /load /backup /backups /jobs /joblog
      /job /kill /cd /pwd /ls /power /battery /voice /plugins /check /upgrade
      /rollback /log /net /pager

    这里用重定向 stdout 的方式复用它，而不是把实现重抄一遍到本文件 ——
    重抄就意味着以后两处要同步维护，那正是当初留下这个坑的原因。

    [2026-10-29 修·真缺陷] 原来写的是 `from . import commands as _cmd`，而仓库里
    同时存在 `cli/commands.py`（本实现）与 `cli/commands/`（D7.2 元数据包）。
    Python 优先导入**包**，于是 `_cmd` 拿到的是只有 registry 的包，`_cmd.handle`
    抛 AttributeError，被本函数的 `except Exception: return False` 静默吞掉 ——
    用户看到的永远是「未知命令」。实测受影响 27 条：/model /logo /save /load
    /switch /usage /memory /jobs /job /joblog /kill /cd /pwd /ls /power /battery
    /log /voice /upgrade /backup /backups /rollback /check /plugins /net /new /pager。
    实现模块已改名为 `cli/cmd_impl.py`，与元数据包彻底分开。
    """
    import io
    import contextlib
    try:
        from .. import cmd_impl as _cmd
    except Exception as _e:                              # noqa: BLE001
        _qnote(_e, "cli/slash_commands:_try_commands_module:import")
        return False

    class _AppShim:
        """commands.handle 只用到 make_system_prompt()，给个最小实现。"""

        @staticmethod
        def make_system_prompt():
            try:
                from ...agent.prompt import build_system_prompt
                return build_system_prompt()
            except Exception:
                return ""

    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            _cmd.handle(line, [], _AppShim)
    except SystemExit:
        raise
    except Exception as _e:                              # noqa: BLE001
        # [2026-10-29] 这里原来只有 `return False`：实现里的 IndexError /
        # AttributeError 全被吞掉，用户只看到「未知命令」，与「命令不存在」
        # 无法区分。改成留痕（XLLY_DEBUG=1 可查），并如实告知是哪条命令出错。
        _qnote(_e, "cli/slash_commands:_try_commands_module:run:%s" % line.strip())
        print("\033[33m[!!] /%s 执行出错：%s：%s\033[0m"
              % (line.strip().lstrip("/").split(" ")[0],
                 type(_e).__name__, _e))
        return True

    out = buf.getvalue()
    # handle() 对未识别的命令只打印「未知命令」提示、不抛异常，
    # 所以只能靠输出内容判断它到底认没认领这条命令。
    if "未知命令" in out:
        return False
    if out:
        print(out, end="")
    return True


def _detect_media_intent(line):
    """检测用户是不是想选媒体。返回 'image' / 'file' / None。"""
    _ = line.lower()
    # 如果用户已经给了路径，不触发
    if re.search(r"[~/][\w/.\-]+\.[a-zA-Z0-9]{1,6}", line):
        return None
    # 图片关键词
    img_kw = [
        "看看这个图片", "看看这张图片", "看看这个图", "看看这张图",
        "看这个图片", "看这张图片", "看这个图", "看这张图",
        "分析这张图", "分析这个图", "分析这张图片",
        "这张图片", "这个图片", "这张图", "这个图",
        "看看照片", "看照片", "这个照片", "这张照片",
        "选个图片", "选张图片", "选个图", "选图片",
    ]
    for kw in img_kw:
        if kw in line:
            return "image"
    # 文件关键词
    file_kw = [
        "看看这个文件", "看看这个文档", "看看这个",
        "看这个文件", "看这个文档",
        "打开文件", "打开文档", "打开这个文件",
        "读这个文件", "读一下这个文件", "读这个文档",
        "分析这个文件", "选个文件", "选文件",
    ]
    for kw in file_kw:
        if kw in line:
            return "file"
    return None


def _init_readline():
    """启用 readline：上下键翻历史、左右键编辑、Ctrl+R 反向搜索。"""
# [P1 搬运] 原 global 声明已移除：这些名字归 repl 模块，统一走 _RPL() 访问
    if _RPL()._HIST_FILE is not None:
        return
    try:
        import readline
        import atexit
        from pathlib import Path
    except Exception as _e:
        # [2026-10-03 说明] Windows 没有标准库 readline，pyreadline3 也没装
        # （实测 python 3.14 上 import readline -> ModuleNotFoundError）。
        # 走到这里就 return，下面那句 enable-bracketed-paste 在 Windows 上
        # 属于死代码 —— 不是没写，是根本没有 readline 可绑。
        # 所以多行粘贴不靠 bracketed paste，改由 inputbox 的
        # _drain_win_console_paste 在主提示符 input() 返回后兜底合并。
        _RPL()._HIST_FILE = False
        _qnote(_e, "cli/slash_commands:_init_readline")
        return
    try:
        from ... import config as _cfg
        _hist_root = _cfg.ROOT_DIR
    except Exception:
        _hist_root = os.path.expanduser("~/.xlly_harness")
    _RPL()._HIST_FILE = Path(_hist_root, "cli_history.txt")
    try:
        if _RPL()._HIST_FILE.exists():
            readline.read_history_file(str(_RPL()._HIST_FILE))
        readline.set_history_length(500)
        # [2026-09-29 fix] 启用 bracketed paste：粘贴多行时终端用
        # \x1b[200~..\x1b[201~ 包裹，readline 把整段插入编辑缓冲，
        # 不再在第一个换行处立即提交（修「多行粘贴第一行就发出」）。
        try:
            readline.parse_and_bind("set enable-bracketed-paste on")
        except Exception as _e:
            _qnote(_e, "cli/repl:2003")
    except Exception as _e:
        _qnote(_e, "cli/repl:2005")

    # ── [2026-10-05 新增] Tab 补全 ──────────────────────────────
    # 之前全项目没有任何命令补全，而 HELP 里有 64 个斜杠命令，用户得背下来。
    # 这里把 cli/completion.py（纯函数、可单测）接到 readline 上。
    # 注意：Windows 没有标准库 readline，上面的 import 就 return 了，
    # 所以这段在 Windows 上不会执行 —— 那边用 fcli 的自绘输入层补全
    # （RawInput 已支持 Tab）。这不是遗漏，是平台事实。
    try:
        def _xlly_completer(text, state):
            """readline 补全回调：每次调用返回第 state 个候选，耗尽返回 None。

            readline 会反复以 state=0,1,2… 调用直到返回 None。
            """
            try:
                from .. import completion as _CP
                try:
                    line = readline.get_line_buffer()
                except Exception:
                    line = text or ""
                cands, _st, _en = _CP.complete(line, len(line))
            except Exception:
                return None
            if 0 <= state < len(cands):
                return cands[state].text
            return None

        readline.set_completer(_xlly_completer)
        # 分隔符要去掉 "/"，否则 readline 会把 "/cl" 当成空 token
        readline.set_completer_delims(" \t\n")
        readline.parse_and_bind("tab: complete")
    except Exception as _e:
        _qnote(_e, "cli/slash_commands:completer")

    atexit.register(_RPL()._save_history)
