"""自我升级相关的斜杠命令。"""
import os
import subprocess
from ..ui import C
from .. import config


BACKUP_DIR = os.path.join(config.ROOT_DIR, "backups")
def _project_dir() -> str:
    """[W3] 代码目录走适配层（便携盘 / XLLY_ROOT 场景不再写死 HOME）。"""
    try:
        from ..platforms import get_platform_adapter
        return get_platform_adapter().get_agent_dir()
    except Exception:
        return os.path.expanduser("~/xlly-harness")


PROJECT_DIR = _project_dir()
PLUGIN_DIR = config.PLUGIN_DIR


def show_upgrade():
    from .. import __version__
    print()
    print(f"{C.BOLD}自我升级{C.RESET}")
    print(f"  版本：{C.GREEN}{__version__}{C.RESET}")
    print(f"  项目：{PROJECT_DIR}")
    print(f"  备份：{BACKUP_DIR}")
    n = 0
    if os.path.isdir(BACKUP_DIR):
        n = len(os.listdir(BACKUP_DIR))
    print(f"  备份数：{n}")
    if os.path.isdir(os.path.join(PROJECT_DIR, ".git")):
        try:
            r = subprocess.run(["git", "status", "-sb"], cwd=PROJECT_DIR,
                               capture_output=True, text=True, timeout=5)
            first = (r.stdout or "").strip().split("\n")[0]
            print(f"  git  ：{first or '(clean)'}")
        except Exception:
            print("  git  ：未知")
    else:
        print("  git  ：不是 git 仓库")
    print()
    print("  命令：")
    print("    /backup [tag]       立即备份")
    print("    /backups            列出备份")
    print("    /rollback <name>    回滚到某个备份")
    print("    /check              自检所有模块 import")
    print("    /plugins            列出已加载插件")
    print()
    print(f"  {C.DIM}让 agent 自己升级，直接说：{C.RESET}")
    print(f"  {C.DIM}  '先备份，然后加个 xxx 功能，改完自检，不通过就回滚'{C.RESET}")


def do_backup(tag=""):
    from ..tools.self_upgrade import _backup
    name, dest = _backup(tag)
    if name is None:
        print(f"{C.RED}备份失败：{dest}{C.RESET}")
    else:
        print(f"{C.GREEN}已备份：{name}{C.RESET}")
        print(f"{C.DIM}  {dest}{C.RESET}")


def list_backups():
    if not os.path.isdir(BACKUP_DIR):
        print(f"{C.DIM}(无备份){C.RESET}")
        return
    items = sorted(os.listdir(BACKUP_DIR), reverse=True)
    if not items:
        print(f"{C.DIM}(无备份){C.RESET}")
        return
    for i, name in enumerate(items[:20], 1):
        print(f"  {i:>2}. {C.YELLOW}{name}{C.RESET}")


def do_rollback(name):
    if not name:
        print(f"{C.RED}用法：/rollback <备份名>{C.RESET}")
        return
    from ..tools.self_upgrade import _rollback
    ok, msg = _rollback(name)
    if ok:
        print(f"{C.GREEN}{msg}（{name}）{C.RESET}")
        print(f"{C.YELLOW}请重启 xlly 让改动生效{C.RESET}")
    else:
        print(f"{C.RED}回滚失败：{msg}{C.RESET}")


def do_check():
    from ..tools.self_upgrade import _sanity
    ok, msg = _sanity()
    color = C.GREEN if ok else C.RED
    print(f"{color}{'[通过]' if ok else '[失败]'}{C.RESET} {msg}")


def list_plugins():
    if not os.path.isdir(PLUGIN_DIR):
        print(f"{C.DIM}(无插件){C.RESET}")
        return
    items = [f for f in sorted(os.listdir(PLUGIN_DIR))
             if f.endswith(".py") and not f.startswith("_")]
    if not items:
        print(f"{C.DIM}(无插件){C.RESET}")
        return
    for n in items:
        print(f"  - {C.YELLOW}{n}{C.RESET}")
