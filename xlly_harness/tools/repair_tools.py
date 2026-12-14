import os, shutil, subprocess, platform

try:
    from xlly_harness.tools.registry import ToolResult, tool
except Exception:
    class ToolResult(str):
        def __new__(cls, text, **kw):
            return super().__new__(cls, text)

    def tool(f):
        return f

try:
    from .. import config as _cfg
    DATA_DIR = _cfg.ROOT_DIR
except Exception:
    DATA_DIR = os.path.expanduser("~/.xlly_harness")

FIX_MAP = {
    "tmux": "tmux kill-session -t xlly 2>/dev/null; tmux new-session -d -s xlly -c ~/xlly-harness; tmux send-keys -t xlly 'xlly-daemon' Enter",
    "daemon": "tmux kill-session -t xlly 2>/dev/null; tmux new-session -d -s xlly -c ~/xlly-harness; tmux send-keys -t xlly 'xlly-daemon' Enter",
    # [2026-10-16 修·写死的 ~ 路径] 这几条原来写死 `~/.xlly_harness/...`，而本盘的数据在
    # **数据根**（U 盘布局就是 <XLLY_DATA>）—— 于是 `/repair config` 会去 nano 一个
    # 不存在的文件、`/repair disk` 统计/清理的是**别人的目录**。
    # 讽刺的是本模块上面**已经算好了** `DATA_DIR`（第 10-13 行），却没用它。
    "secrets": "chmod 600 %s/secrets.toml" % DATA_DIR,
    "config": "cp %s/config.toml %s/config.toml.bak && nano %s/config.toml"
              % (DATA_DIR, DATA_DIR, DATA_DIR),
    "disk": ("du -sh %s/logs %s/backups %s/traces 2>/dev/null; "
             "rm -rf %s/traces/$(date -d '7 days ago' +%%Y-%%m-%%d) 2>/dev/null"
             % (DATA_DIR, DATA_DIR, DATA_DIR, DATA_DIR)),
    "pip": "pip install -U pip setuptools wheel",
    "boot": "ls -l ~/.termux/boot/; cat ~/.termux/boot/start-xlly.sh",
    "duraspeed": "settings put global setting.duraspeed.enabled 0",
    "notification": "termux-notification --title test --content test; termux-notification-list | head",
    "context": "grep -n 'compact\\|keep_recent' %s/config.toml" % DATA_DIR,
    "model": "grep -n 'model' %s/config.toml %s/secrets.toml 2>/dev/null"
             % (DATA_DIR, DATA_DIR),
}

SAFE_FIX_KEYS = {"tmux", "daemon", "secrets", "disk", "duraspeed"}


def _fix_map() -> dict:
    """[W2] 修复命令表平台化：Termux 专属键（tmux/boot/duraspeed/notification）
    在其他平台映射为本平台等价动作（适配层重启命令/明确提示），
    Windows/Linux/macOS 上不再产出 tmux 命令必败。"""
    m = dict(FIX_MAP)
    try:
        from ..platforms import get_platform_adapter
        ad = get_platform_adapter()
        name = ad.name
    except Exception:
        return m
    if name == "termux":
        return m
    try:
        rc = ad.get_restart_cmd()
    except Exception:
        rc = 'echo "[!!] 请手动重启 xlly-harness"'
    m["tmux"] = rc
    m["daemon"] = rc
    m["boot"] = ('echo "[!!] ~/.termux/boot 为 Termux 专属；本平台用 '
                 'daemon_keeper/计划任务管理自启"')
    if name != "termux":
        m["duraspeed"] = 'echo "[!!] duraspeed 为 Android 专属，本平台不适用"'
    return m


def _safe_cwd():
    """当前工作目录：优先 STATE["cwd"]（对话/工作区认定的目录），退化到进程 cwd。

    [2026-10-23 修复] 与 diagnostics._safe_cwd 同义：os.getcwd() 是进程启动
    目录，工作区设在别处时会和对话实际目录对不上。
    """
    try:
        from ..state import STATE
        c = STATE.get("cwd")
        if c:
            return os.path.abspath(c)
    except Exception:
        pass
    try:
        return os.getcwd()
    except Exception:
        return os.path.expanduser("~") + "  [!!] 进程 cwd 已失效，已回退到 HOME"


def _sh(cmd, timeout=15):
    try:
        from ..utils.os_compat import shell_popen
        argv, sh = shell_popen(cmd)
        r = subprocess.run(argv, shell=sh, capture_output=True, text=True, timeout=timeout,
                           cwd=os.path.expanduser("~"))
        return r.returncode, (r.stdout or "").strip(), (r.stderr or "").strip()
    except Exception as e:
        return -1, "", str(e)


@tool
def diagnose_system() -> str:
    """系统自检：tmux 会话、磁盘、配置可解析性、密钥权限、Python 版本"""
    out = []
    code, so, se = _sh("tmux ls 2>/dev/null | grep xlly")
    out.append("tmux_xlly: " + (so if so else "missing"))
    try:
        du = shutil.disk_usage(os.path.expanduser("~"))
        out.append("disk_free_gb: %.1f" % (du.free / 1024.0 / 1024 / 1024))
    except Exception as e:
        out.append("disk_free_gb: err " + str(e))
    cfg = os.path.join(DATA_DIR, "config.toml")
    if os.path.exists(cfg):
        try:
            import tomllib
            with open(cfg, "rb") as f:
                tomllib.load(f)
            out.append("config_toml: ok")
        except Exception as e:
            out.append("config_toml: broken " + str(e))
    else:
        out.append("config_toml: missing")
    sec = os.path.join(DATA_DIR, "secrets.toml")
    if os.path.exists(sec):
        mode = oct(os.stat(sec).st_mode & 0o777)
        out.append("secrets_perm: " + mode + ("" if mode == "0o600" else " (should be 0o600)"))
    else:
        out.append("secrets_perm: missing")
    out.append("python: " + platform.python_version())
    out.append("cwd: " + _safe_cwd())
    return "\n".join(out)


@tool
def suggest_fix(issue: str) -> str:
    """根据问题关键词给出修复命令。issue 例如 tmux、secrets、disk、config、model"""
    key = (issue or "").strip().lower()
    hits = []
    for k, cmd in _fix_map().items():
        if k in key or key in k:
            hits.append("[" + k + "] " + cmd)
    if not hits:
        return "没匹配到已知问题。可用关键词: " + ", ".join(sorted(_fix_map().keys()))
    return "\n".join(hits)


@tool
def run_fix(issue: str, confirm: bool = False) -> str:
    """执行修复命令。默认只预演，confirm=True 且属于安全白名单才真正执行"""
    key = (issue or "").strip().lower()
    cmd = None
    for k, c in _fix_map().items():
        if k in key or key in k:
            cmd = c
            matched = k
            break
    if not cmd:
        return "未匹配到修复项: " + key
    if not confirm:
        return "预演（未执行）: " + cmd + "\n确认执行请传 confirm=True"
    if matched not in SAFE_FIX_KEYS:
        return "该项不在安全白名单，需主人手动执行: " + cmd
    code, so, se = _sh(cmd)
    # [2026-11-07 修·判定失真] 旧实现只回纯文本 "exit=1\n..."，没有任何错误
    # 前缀，result_ok() 把它判成功。返回码是结构化事实，用 ToolResult 带出去。
    return ToolResult("exit=%d\nstdout=%s\nstderr=%s" % (code, so, se),
                      exit_code=code)
