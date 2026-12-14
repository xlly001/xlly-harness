import os
import re
import shutil
import subprocess
import time
from .registry import tool
from .. import config
from ..state import STATE
from .. import turn_context as _tctx
import sys
from ..quiet import note as _qnote


def abs_path(path):
    # [2026-10-02 跨平台] 路径归一收口到 os_compat（/tmp 在 Android/Windows
    # 都不可写，统一改到系统临时目录）。
    from ..utils import os_compat as osc
    p = osc.normalize_path(path)
    if not os.path.isabs(p):
        # [2026-10-25 回合隔离] 走回合上下文：并发回合各用各的 cwd，
        # 没有绑定时与旧行为完全一致（回落全局 STATE）。
        p = os.path.join(_tctx.get("cwd") or STATE["cwd"], p)
    return os.path.normpath(p)


def _cwd():
    """取当前工作目录，目录已失效（被改名/删除）时回退 HOME。

    否则 subprocess 会因为 chdir 失败而直接抛 FileNotFoundError。

    [2026-10-23 D4.2] 工作区边界：STATE["cwd"] 若落在工作区边界之外
    （禁区 / 配置 deny_roots / 解析失败），一律回退 HOME —— shell 的
    默认执行目录必须落在可允许的工作区内。
    [2026-10-25 回合隔离] 优先取**本回合**的 cwd（turn_context）；未绑定时同旧行为。
    """
    c = _tctx.get("cwd") or STATE.get("cwd")
    try:
        if c and os.path.isdir(c):
            from ..safety import workspace as _ws
            verdict, _reason = _ws.resolve(c, op="shell")
            if verdict == "allow":
                return c
    except Exception:
        _qnote(sys.exc_info()[1], "tools/shell:24")
        pass
    return os.path.expanduser("~")


# ── UNC 工作目录：Windows 的 CreateProcess 不接受 UNC 作为 cwd ──────────
# 实测 subprocess(cwd=r"\\tsclient\C") 直接抛 WinError 267「目录名称无效」。
# 工作区一旦设成网络路径，shell 只有两条路：静默退回 HOME（于是配置说在
# \\tsclient\C、实际却在启动目录里执行，就是「工作区路径不符」那个 bug），
# 或者把 UNC 映射成盘符再进去。这里选后者：先查已有映射，没有就在空闲
# 盘符上 net use，全程 /persistent:no —— 重启即失效，不污染用户环境。
_UNC_DRIVE_CACHE = {}
#: `net use` 输出里的盘符匹配（模块级编译，避免每次映射都重编译）。
_NET_DRIVE_RX = re.compile(r"\b([A-Za-z]):\s")


def _is_unc(p):
    """是否 Windows UNC 路径（\\\\host\\share 或 //host/share）。"""
    if not p:
        return False
    p = str(p)
    return p.startswith("\\\\") or p.startswith("//")


def _unc_drive(drive_unc):
    """把 \\\\host\\share 映射成盘符，返回 'X:'；失败返回 ''。"""
    key = str(drive_unc).lower()
    if key in _UNC_DRIVE_CACHE:
        return _UNC_DRIVE_CACHE[key]
    out = ""
    try:
        out = subprocess.run(["net", "use"], capture_output=True, text=True,
                             errors="ignore", timeout=10).stdout or ""
    except Exception:
        out = ""
    for line in out.splitlines():
        if key in line.lower():
            m = _NET_DRIVE_RX.search(line)
            if m:
                _UNC_DRIVE_CACHE[key] = m.group(1).upper() + ":"
                return _UNC_DRIVE_CACHE[key]
    for ch in "ZYXWVUTSRQPONMLKJIHGFED":
        d = ch + ":"
        try:
            if os.path.exists(d + os.sep):
                continue
            r = subprocess.run(["net", "use", d, drive_unc, "/persistent:no"],
                               capture_output=True, text=True, errors="ignore",
                               timeout=15)
            if r.returncode == 0 and os.path.exists(d + os.sep):
                _UNC_DRIVE_CACHE[key] = d
                return d
        except Exception:
            continue
    return ""


def _popen_cwd():
    """给 subprocess 用的 cwd：UNC 先映射成盘符，映射不了才退回 HOME。

    与 _cwd() 分工不同：_cwd() 是「agent 认定的工作目录」（拼相对路径、
    给提示词展示用，UNC 原样保留）；这里是「操作系统真的能 chdir 进去的
    目录」。两者混用就会出现「显示的路径对、执行的位置错」。
    """
    c = _cwd()
    if os.name != "nt" or not _is_unc(c):
        return c
    drive_unc, rest = os.path.splitdrive(str(c))
    d = _unc_drive(drive_unc)
    if not d:
        _qnote("UNC 工作目录映射盘符失败，shell 回退 HOME：%s" % c,
               "tools/shell:_popen_cwd")
        return os.path.expanduser("~")
    return os.path.normpath(d + (rest or os.sep))


# ── 复杂命令自动落地为脚本（2026-10-04 新增 · 长命令短板修复）────────
# 背景：Windows 下命令原样交给 cmd.exe /c，命令字符串一旦含嵌套引号、
# PowerShell 的 $变量 或换行，传递途中会被吃掉或改义。实测两个真实故障：
#   1) powershell -Command "$paths=@('C:\...')" 里的 $paths 整段消失
#   2) 嵌套引号的 cmd 调用直接报「不是内部或外部命令」
# 以前只能靠模型自己 write_file 再执行（绕一圈），现在由工具层自动兜住：
# 命中判据就改写成脚本文件执行，并给 .ps1 写 UTF-8 BOM
# （PowerShell 5.1 读无 BOM 的 UTF-8 会按 GBK 解析，中文直接语法错误）。
_SCRIPT_THRESHOLD = 200

#: 复杂命令判据的正则：模块级一次编译，避免每次 `run_shell` 都重新编译。
#: 语义与原先写在函数体内的 `re.search("...")` 逐字一致（只把编译提到模块级）。
_CMD_DOLLAR_RX = re.compile(r"\$[A-Za-z_]")
_CMD_PERCENT_RX = re.compile(r"%[A-Za-z_][A-Za-z0-9_]*%")
_CMD_PS_INVOKE_RX = re.compile(r"(?i)\b(powershell|pwsh)\b")

#: 当前平台是不是 Windows。
# [2026-10-12 修·真 bug] 这套"复杂命令落地成脚本"的判据与实现原本是**纯 Windows 口径**：
#   · 判据里 `\$VAR` / `%VAR%` / powershell 引号 全是 cmd.exe 的痛点；
#   · 落地后一律 `cmd /c xxx.bat`。
# 后果：**在 Linux（云主机/手机）上，任何含 `$变量`、多行、或超 200 字符的命令**
#   都会被误判、写成一个 .bat、再交给不存在的 `cmd` 去跑 —— 整条命令直接失败，
#   模型只能把命令拆成单条重试（云 agent 实测报「多条命令拼一串就跑不了」）。
# 现在：判据按平台取值；POSIX 上落地成 `.sh` 并用 `sh` 执行。
_IS_WIN = (os.name == "nt")

#: 探到的 POSIX shell 路径（只探一次；见 _posix_shell）
_POSIX_SHELL_CACHE = {}


def _needs_script(command: str) -> bool:
    """命令是否该走脚本文件。判据保守，避免误伤普通短命令。

    Windows：多行 / 超长 / `$变量` / `%变量%` / PowerShell 带引号 —— 都交给脚本文件，
             免得被 cmd.exe 的引号与转义规则吃掉。
    POSIX：只有**多行 / 超长**才落地（`$变量`、`$(...)`、管道都是 shell 的本职，
           交给 sh -c 最稳；误判只会平白多一层文件）。
    """
    if not command:
        return False
    text = command.strip()
    if "\n" in text or "\r" in text:
        return True
    if len(text) > _SCRIPT_THRESHOLD:
        return True
    if not _IS_WIN:
        return False
    if _CMD_DOLLAR_RX.search(text):
        return True
    if _CMD_PERCENT_RX.search(text):
        return True
    # PowerShell 调用带引号参数：cmd 传引号最容易出事，一律落地
    if _CMD_PS_INVOKE_RX.search(text) and '"' in text:
        return True
    return False


def _dir_writable(d: str) -> bool:
    """真写一次再删：只 `makedirs` 骗不过「目录存在但拒绝写入」的受限 Temp。"""
    try:
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, ".xlly_write_probe.%d" % os.getpid())
        with open(p, "w", encoding="utf-8") as f:
            f.write("x")
        try:
            os.remove(p)
        except OSError:
            pass
        return True
    except OSError:
        return False


def _temp_dir_for_script() -> str:
    """临时脚本目录：优先平台临时目录；**不可写时退到数据根 tmp**。

    [0.44.2 修·真机实测] 受限管理员会话 / 只读容器里，`%TEMP%` 目录存在但
    拒绝写入，原实现直接把 PermissionError 抛到 `run_shell` 调用栈上 ——
    工具崩了，而不是如实报「临时目录不可写」。便携应用的数据根跟着盘走，
    退到 `<数据根>/tmp` 既一定可写，也不把脚本丢到盘外。
    """
    cands = []
    try:
        from ..utils import os_compat as osc
        cands.append(osc.get_temp_dir())
    except ImportError:                                      # 早期启动时模块可能未就绪
        import tempfile
        cands.append(tempfile.gettempdir())
    try:
        from .. import config as _cfg
        cands.append(os.path.join(_cfg.ROOT_DIR, "tmp"))
    except ImportError:
        pass
    for d in cands:
        if d and _dir_writable(d):
            return d
    return cands[0]


#: `powershell ... -Command "脚本体"` 的抽取正则（模块级编译）。
_PS_COMMAND_WRAP_RX = re.compile(
    r'(?is)^\s*(?:powershell|pwsh)(?:\.exe)?\b'
    r'(?P<opts>[^\n]*?)-c(?:ommand)?\s+"(?P<body>.*)"\s*$')


def _maybe_rewrite(command: str):
    """命中复杂判据时，把命令落地成脚本文件。返回 (要执行的命令, 脚本路径)。

    不命中时原样返回 (command, "")，对普通短命令零影响。
    """
    if not _needs_script(command):
        return command, ""
    import uuid
    text = command.strip()
    tmp = _temp_dir_for_script()
    tag = uuid.uuid4().hex[:8]

    # [2026-10-12 修] POSIX：落地成 .sh，用 sh 执行。
    # 以前这里无条件走下面的 .bat + `cmd /c`，在 Linux 上等于让命令必然失败。
    if not _IS_WIN:
        path = os.path.join(tmp, "xlly_cmd_%s.sh" % tag)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write("#!/bin/sh\n" + text + "\n")
        try:
            os.chmod(path, 0o700)
        except Exception:                                        # noqa: BLE001
            pass
        return (["sh", path], path)

    # PowerShell 命令：抽出 -Command 后面的脚本体，写成带 BOM 的 .ps1
    m = _PS_COMMAND_WRAP_RX.match(text)
    if m:
        path = os.path.join(tmp, "xlly_cmd_%s.ps1" % tag)
        with open(path, "w", encoding="utf-8-sig", newline="\r\n") as f:
            f.write(m.group("body"))
        # [2026-10-04] 返回 argv 而不是命令串：走 cmd /c 的话，路径里的
        # 引号会被 list2cmdline 二次转义，实测直接报「路径中具有非法字符」。
        return (["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                 "-File", path], path)

    # 其余（多行 / cmd 变量 / 超长）：写成 .bat，GBK 编码（cmd 按系统代码页读）
    path = os.path.join(tmp, "xlly_cmd_%s.bat" % tag)
    try:
        with open(path, "w", encoding="gbk", errors="replace",
                  newline="\r\n") as f:
            f.write("@echo off\n" + text + "\n")
    except Exception:
        with open(path, "w", encoding="utf-8", errors="replace",
                  newline="\r\n") as f:
            f.write("@echo off\n" + text + "\n")
    return (["cmd", "/c", path], path)


# ── 命令方言识别与自动路由（2026-10-16 新增 · §72）────────────────────
# 为什么要有它（改动前的本机实测，见 HANDOFF §72）：
#     ls / ls -la / head -n 3 / grep -rn / Get-ChildItem -Name 全部回
#     「'ls' 不是内部或外部命令」——`_mark_exit` 只能给出「请确认它存在再重试」，
#     模型只好换个写法再来一回合（data/lessons.json 里同类失败反复出现）。
# 这一层把「换对解释器」交给工具：
#     · 方言是 PowerShell（动词-名词 cmdlet / $env: / ${} / $(...)）-> 写成带 BOM 的
#       .ps1，用 `powershell -File` 跑（**不碰 -Command 的引号地狱**）；
#     · 方言是 POSIX（ls/head/grep/find/...）-> 交给 Git Bash（**探得到真能用**才用）；
#     · 认不出方言 -> 原样走 cmd，成功路径与改动前**逐字节一致**。
#
# 两条安全边界（都不许放宽）：
#   ① **只在有证据表明命令根本没跑起来时才重跑**（`_not_executed_signature`）：
#      没跑过 = 没有副作用，重跑不会产生重复副作用（本项目最忌讳的事）；
#   ② **重跑只对单条简单命令生效**（含 `; & | < > 换行` 的一律不碰）——
#      复合命令完全可能前半段真的跑了、只有后半段报「不是内部或外部命令」。
_POSIX_ONLY = frozenset("""
ls cat head tail grep egrep fgrep sed awk rm cp mv chmod chown ln du df xargs uniq wc
which pwd ps kill env export sudo apt apt-get systemctl rsync gzip gunzip less man seq
basename dirname realpath cut tr tee patch make python3 pip3 touch wget zip unzip
""".split())

#: Windows 上**同名存在**的 POSIX 命令（cmd 里有 find/mkdir/rmdir/sort/more）：
#: 只有带 POSIX 风格选项（`-name` / `-p` / `-la`）时才敢认；否则先让 cmd 跑，
#: 失败了再在重跑路径上认（那时已经有「没跑起来」的证据）。
_POSIX_SHADOW = frozenset("find mkdir rmdir sort more".split())

_POSIX_SHORT_OPT = re.compile(r"(?:^|\s)-{1,2}[A-Za-z][A-Za-z0-9-]*(?=\s|$)")
_PS_VERB_NOUN = re.compile(r"^[A-Z][a-z]+-[A-Z][A-Za-z]+$")
_PS_STRONG = re.compile(r"\$env:|\$\{|\$\(|\$_[.\[]")
_QUOTED_SPAN = re.compile(r"'[^']*'|\"[^\"]*\"")
_SEG_SPLIT = re.compile(r"\|\||&&|[|;\n\r]")


def _dialect_enabled():
    """方言路由总开关（默认开）。

    默认开是有意的：它只在「命令在 cmd 下必然失败」或「命令根本没跑起来」时
    动作 —— 成功路径逐字节不变；要退回老行为把 agent.shell_dialect 关掉即可。
    """
    return bool(getattr(config, "SHELL_DIALECT", True))


def _segment_heads(command):
    """每条子命令的第一个词（先把引号里的内容抹掉，免得字符串里的名字被误认）。"""
    clean = _QUOTED_SPAN.sub(" ", command or "")
    heads = []
    for part in _SEG_SPLIT.split(clean):
        part = part.strip().strip("(){}").strip()
        if not part:
            continue
        heads.append(part.split()[0])
    return heads


def _head_kind(head):
    """词 -> "ps" / "posix" / "other"。"""
    base = re.split(r"[\\/]", head)[-1]
    if base.startswith("$") or _PS_VERB_NOUN.match(base):
        return "ps"
    low = base.lower()
    if low in _POSIX_ONLY or low in _POSIX_SHADOW:
        return "posix"
    return "other"


def _detect_dialect(command, allow_shadow=False):
    """返回 (方言, 证据, 是否高置信)。

    方言 ∈ "powershell" / "posix" / ""（= 不认，照旧走 cmd）。
    高置信 = 这条命令在 cmd 下**必然**失败（cmdlet / $变量 / cmd 里根本没有的命令）。
    """
    text = (command or "").strip()
    if not text:
        return "", "", False
    heads = _segment_heads(text)
    if not heads:
        return "", "", False
    first = re.split(r"[\\/]", heads[0])[-1].lower()
    if first in ("powershell", "pwsh", "cmd", "sh", "bash"):
        return "", "", False            # 已经显式指定解释器 —— 不插手
    kinds = [_head_kind(h) for h in heads]
    if "ps" in kinds and "posix" in kinds:
        return "", "", False            # 两种方言混用：不敢猜
    if "ps" in kinds:
        ev = "PowerShell 表达式"
        for h in heads:
            if _head_kind(h) != "ps":
                continue
            base = re.split(r"[\\/]", h)[-1]
            ev = ("cmdlet %s" % base) if _PS_VERB_NOUN.match(base) else ("表达式 %s" % h)
            break
        return "powershell", ev, True
    if _PS_STRONG.search(_QUOTED_SPAN.sub(" ", text)):
        return "powershell", "PowerShell 变量或子表达式（$env: / ${} / $(...)）", True
    if "posix" in kinds:
        low = [re.split(r"[\\/]", h)[-1].lower() for h in heads]
        strong = any(n in _POSIX_ONLY for n in low)
        if not strong and _POSIX_SHORT_OPT.search(text):
            strong = True             # 同名命令 + POSIX 风格选项（find -name / mkdir -p）
        if not strong and not allow_shadow:
            return "", "", False
        return "posix", "POSIX 命令 %s" % heads[0], strong
    return "", "", False


def _posix_shell():
    """找一个**真能用**的 POSIX shell（Git Bash）；结论缓存。

    为什么不能只信 `shutil.which("bash")`：Windows 10+ 自带一个
    WindowsApps\\bash.exe 的 WSL 启动器 —— which 找得到，但机器没装 WSL 发行版时
    它只会报错。所以这里**真跑一次** `command -v ls` 再认。
    """
    if os.name != "nt":
        return ""
    if "path" in _POSIX_SHELL_CACHE:
        return _POSIX_SHELL_CACHE["path"]
    cands = []
    w = shutil.which("bash")
    if w:
        cands.append(w)
    for p in (r"C:\Program Files\Git\bin\bash.exe",
              r"C:\Program Files (x86)\Git\bin\bash.exe",
              os.path.join(os.path.expanduser("~"),
                           r"scoop\apps\git\current\bin\bash.exe")):
        if os.path.isfile(p) and p not in cands:
            cands.append(p)
    found = ""
    for c in cands:
        try:
            r = subprocess.run([c, "-lc", "command -v ls"],
                               capture_output=True, timeout=25)
            if r.returncode == 0:
                found = c
                break
        except Exception:
            continue
    _POSIX_SHELL_CACHE["path"] = found
    return found


def _powershell_exe():
    w = shutil.which("powershell")
    if w:
        return w
    p = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                     r"System32\WindowsPowerShell\v1.0\powershell.exe")
    if os.path.isfile(p):
        return p
    return shutil.which("pwsh") or ""


def _ps1_argv(script):
    """把 PowerShell 代码写成带 BOM 的 .ps1，返回 (argv, 脚本路径)。

    用 `-File` 而不是 `-Command`：后者要穿过 list2cmdline 的二次转义，
    实测引号会飞（这正是 `_needs_script` 当初存在的理由）。写文件还顺带
    保证 PowerShell 5.1 按 UTF-8 读中文（无 BOM 会按 GBK 解析）。
    """
    import uuid
    path = os.path.join(_temp_dir_for_script(), "xlly_ps_%s.ps1" % uuid.uuid4().hex[:8])
    with open(path, "w", encoding="utf-8-sig", newline="\r\n") as f:
        f.write(script if script.endswith("\n") else script + "\n")
    return ([_powershell_exe() or "powershell", "-NoProfile",
             "-ExecutionPolicy", "Bypass", "-File", path], path)


_POSIX_EQUIV = [
    ("ls", "dir /b  ·  Get-ChildItem"),
    ("cat f", "type f  ·  Get-Content f"),
    ("head -n N f", "Get-Content f -TotalCount N"),
    ("tail -n N f", "Get-Content f -Tail N"),
    ("grep -rn P .", "findstr /s /n /i P *  ·  Select-String -Path * -Pattern P"),
    ("find . -name X", "dir /s /b X  ·  Get-ChildItem -Recurse -Filter X"),
    ("which X", "where X  ·  Get-Command X"),
    ("rm -rf d", "rmdir /s /q d  ·  Remove-Item -Recurse -Force d"),
    ("cp -r a b", "xcopy /e /i a b  ·  Copy-Item -Recurse a b"),
    ("mkdir -p d", "mkdir d  ·  New-Item -ItemType Directory -Force d"),
]


def _posix_hint(command):
    """没有可用的 POSIX shell 时给**能照做**的等价写法（只列命中的那条）。"""
    heads = [h.lower() for h in _segment_heads(command)]
    lines = ["[提示] 这是 POSIX 命令，Windows 的 cmd 里没有它，本机也没探到能用的 Git Bash。",
             "改用下面任一种写法（cmd / PowerShell 都行）："]
    for tok, how in _POSIX_EQUIV:
        if tok.split()[0] in heads:
            lines.append("  %-14s -> %s" % (tok, how))
    if len(lines) == 2:
        lines.append("  ls/cat/head/tail/grep/find/which/rm -rf/mkdir -p 等 -> dir/type/"
                     "Get-Content -TotalCount/Select-String/Get-ChildItem/where/"
                     "Remove-Item -Recurse -Force/New-Item -ItemType Directory")
    return "\n".join(lines)


def _dialect_argv(command, allow_shadow=False):
    """按方言给出执行 argv。返回 (argv 或 None, 要落地的脚本路径, 说明)。"""
    if not _IS_WIN:
        return None, "", ""
    dialect, ev, strong = _detect_dialect(command, allow_shadow=allow_shadow)
    if dialect == "powershell":
        argv, path = _ps1_argv(command)
        return argv, path, "PowerShell（%s）" % ev
    if dialect == "posix":
        sh_path = _posix_shell()
        if sh_path:
            return [sh_path, "-lc", command], "", "Git Bash（%s）" % ev
        return None, "", "POSIX 命令 %s，但本机没探到能用的 Git Bash" % ev
    return None, "", ""


_COMPOUND_CMD_RX = re.compile(r"[;&|<>]|\n|\r")


def _is_simple_command(command):
    """单条简单命令？含 `; & | < > 换行` 任意一个就**不是**（重跑的安全闸）。"""
    return not _COMPOUND_CMD_RX.search(command or "")


def _dialect_selfheal(command, rc, out):
    """命令**根本没跑起来**时换对解释器再跑一次。返回要追加的说明（没有则空串）。"""
    if not _IS_WIN or not isinstance(command, str):
        return ""
    if not _dialect_enabled():
        return ""
    if not _not_executed_signature(rc, out):
        return ""
    if not _is_simple_command(command):
        return ""
    argv, path, why = _dialect_argv(command, allow_shadow=True)
    if argv is None:
        return _posix_hint(command) if why else ""
    retry = _exec_auto(argv)
    return ("[方言自愈] 上一轮 cmd 报「命令未能执行」= 那条命令根本没跑起来，\n"
            "所以这次重跑**不会**造成重复副作用；现在改走 %s：\n%s" % (why, retry))


@tool("run_shell",
      "执行 shell 命令。短命令直接返回输出；超过时限会自动转入后台继续执行并"
      "返回 job_id（命令不会被中断，无需重跑）。复杂命令（多行 / 含 $ 变量 /"
      "嵌套引号 / 超长）会自动落地为临时脚本再执行，避免引号与转义被吃掉。"
      "Windows 上还会按方言自动换解释器：cmdlet / $env: 走 PowerShell，"
      "POSIX 命令（ls/grep/find/sed/…）走 Git Bash（探到真能用才走）——"
      "两种方言都能直接写，不必自己套 powershell -Command。",
      {"command": {"type": "string"}}, ["command"])
def _run_shell(command):
    # 全部权限档位下不再终端追问；其余档位沿用 confirm_shell 开关
    _skip_confirm = False
    try:
        from ..safety.permission import get_level
        _skip_confirm = get_level() == "full"
    except Exception:
        _skip_confirm = False
    if config.CONFIRM_SHELL and not _skip_confirm:
        from ..ui import C
        sys.stderr.write(f"{C.YELLOW}执行：{command}{C.RESET}\n")
        try:
            if input("允许？(y/N) ").strip().lower() != "y":
                return "[已取消]"
        except (EOFError, KeyboardInterrupt):
            return "[已取消]"
    # [2026-10-16 新增·§72] 先看方言：PowerShell 与 POSIX 命令在 cmd 下**必然失败**，
    # 直接换对解释器执行，省掉「先失败一回合、模型再换个写法」那一轮。
    # 认不出方言 -> 完全走老路（行为逐字节一致）。
    note = ""
    new_cmd, script_path = command, ""
    try:
        if _IS_WIN and isinstance(command, str) and _dialect_enabled():
            _argv, _path, _why = _dialect_argv(command)
            if _argv is not None:
                new_cmd, script_path, note = _argv, _path, _why
        if not note:
            # [2026-10-04] 复杂命令自动落地为脚本，避免引号 / $ / 多行在传递中丢失
            new_cmd, script_path = _maybe_rewrite(command)
    except OSError as _e:
        # [0.44.2 修] 临时目录都不可写时，工具要**如实报错**而不是把
        # PermissionError 抛到调用栈上（那会被兜成"[工具异常]"，用户无从照做）。
        return ("[脚本落盘失败] 临时目录不可写：%s\n"
                "可照做：把 TMPDIR 指到可写目录后重试，或改用不带重定向/多行的短命令。"
                % _e)
    out = _exec_auto(new_cmd)
    if note:
        out = ("[方言路由] 改走 %s%s\n"
               % (note, ("：" + script_path) if script_path else "")) + out
    elif script_path:
        out = ("[已自动落地为脚本执行：%s]\n" % script_path) + out
    return out


def _exec_auto(command):
    """同步执行；超时不杀进程，自动转入后台继续跑。

    这就是「长短命令自动匹配」：模型不必再猜这条命令会不会超时——
    短的当场返回输出，长的到点自动转后台，**命令本身不中断、已跑的时间不白费**。

    旧实现用 subprocess.run(timeout=...)，超时会直接 kill 掉进程，然后回一句
    「长任务请用 run_shell_bg」。模型只能重跑一遍：重复安装、重复下载、
    重复写文件都是真实副作用。
    """
    import uuid
    tmo = max(5, int(getattr(config, "SHELL_TIMEOUT", 30) or 30))
    logdir = getattr(config, "JOB_DIR", None) or os.path.join(
        os.path.expanduser("~"), ".xlly_harness", "jobs")
    path = None
    fh = None
    try:
        os.makedirs(logdir, exist_ok=True)
        path = os.path.join(logdir, "inline-%s.log" % uuid.uuid4().hex[:8])
        fh = open(path, "w", encoding="utf-8")
        proc = _spawn_inline(command, fh)
        timed_out, _streamed, _offset, _jobs = _poll_inline(proc, path, tmo)
        if timed_out:
            # 关键：这里**不 kill 进程**，交给后台任务系统接管输出与生命周期
            return _adopt_timeout(proc, command, fh, path, tmo, _jobs)
        _close_quiet(fh)
        fh = None
        out = _read_out(path)
        _remove_quiet(path)
        marked = _mark_exit(proc.returncode, out)
        # [2026-10-16 新增·§72] 命令**根本没跑起来**时，换对解释器再试一次。
        # 两道闸（在 _dialect_selfheal 里）：有「没跑起来」的证据 + 单条简单命令。
        healed = _dialect_selfheal(command, proc.returncode, out)
        if healed:
            return marked + "\n" + healed
        return marked
    except Exception as e:
        _close_quiet(fh)
        return f"[错误] {e}"


def _spawn_inline(command, fh):
    """按平台起前台子进程（stdout 直接写日志文件，UTF-8 强制）。"""
    # [2026-10-02 跨平台] shell 调用分平台：Windows 走 cmd.exe /c 结构化
    # 调用；后台进程参数分平台（POSIX start_new_session / Windows
    # CREATE_NEW_PROCESS_GROUP）；输出强制 utf-8 防中文乱码。
    from ..utils import os_compat as osc
    if isinstance(command, (list, tuple)):
        # [2026-10-04] 复杂命令已落地为脚本：直接给 argv，不经 cmd / shell
        # 解析——路径与参数里的引号不会被 list2cmdline 二次转义。
        _argv, _use_shell = list(command), False
    else:
        _argv, _use_shell = osc.shell_popen(command)
    _pkw = osc.popen_platform_kwargs()
    # [2026-10-02 编码根治] 强制子进程输出 UTF-8（Windows 下默认 cp936）。
    # [2026-10-08 流式] 同时关掉块缓冲，否则前台轮询只能读到空文件。
    _env = dict(os.environ)
    _env.setdefault("PYTHONIOENCODING", "utf-8")
    _env.setdefault("PYTHONUTF8", "1")
    _env.setdefault("PYTHONUNBUFFERED", "1")
    return subprocess.Popen(_argv, shell=_use_shell, stdout=fh,
                            stderr=subprocess.STDOUT, cwd=_popen_cwd(),
                            text=True, encoding="utf-8", errors="ignore",
                            env=_env,
                            **_pkw)


#: 前台轮询的起步/封顶间隔。实测短命令 10~30ms 就结束，固定 0.2s 会让每次
#: `run_shell` 白等接近 200ms；改成起步 10ms、每次 ×1.5 退避到 0.2s 封顶。
#: 封顶与改动前一致：长命令的 CPU 占用、超时判定边界都不变。
#: 起步取 5ms 的对照显示：短命令仅快 ~7ms，1s 长命令反而多付 ~75ms（退避到
#: 封顶更晚），净收益为负，故保持 10ms。
_POLL_MIN_S = 0.01
_POLL_MAX_S = 0.2
_POLL_GROW = 1.5


def _poll_inline(proc, path, tmo):
    """前台轮询 + 增量流式：先密后疏；到点只标记，不杀进程。

    返回 `(timed_out, streamed, offset, jobs)`：jobs 供超时分支 adopt 用。
    """
    try:
        from ..storage import jobs as _jobs
    except Exception:
        _jobs = None
    _tail_from = getattr(_jobs, "tail_from", None)
    _emit = getattr(_jobs, "emit_stream", None)
    # 前台任务还没登记 jid，用它自己的日志文件名当流标识（inline-xxxx）
    _fg_jid = os.path.splitext(os.path.basename(path))[0]
    _offset = 0
    _streamed = False
    _deadline = time.time() + tmo
    _timed_out = False
    _delay = _POLL_MIN_S
    while True:
        try:
            _rc = proc.poll()
        except Exception:
            _rc = None
        if _rc is not None:
            break
        if time.time() >= _deadline:
            _timed_out = True
            break
        if _tail_from is not None:
            try:
                _chunk, _offset = _tail_from(path, _offset)
            except Exception:
                _chunk = ""
            if _chunk and _emit is not None:
                _emit(_fg_jid, _chunk)
                _streamed = True
        time.sleep(_delay)
        # 退避到封顶为止：短命令只付几十 ms，长命令与原先的 0.2s 节奏一致。
        if _delay < _POLL_MAX_S:
            _delay = min(_POLL_MAX_S, _delay * _POLL_GROW)
    # 收尾再排空一次：最后一次轮询窗口里的输出不能漏给订阅者。
    # 只在「已经开始流」或「要转后台」时才推——纯短命令不该凭空产生
    # 一个已经结束的流任务。
    if _tail_from is not None and (_streamed or _timed_out):
        try:
            _chunk, _offset = _tail_from(path, _offset)
            if _chunk and _emit is not None:
                _emit(_fg_jid, _chunk)
        except Exception as _e:
            _qnote(_e, "tools/shell.py:238")
    return _timed_out, _streamed, _offset, _jobs


def _adopt_timeout(proc, command, fh, path, tmo, jobs) -> str:
    """超时分支：把在跑的进程交给后台接管；jobs 太旧就退化为终止并回传已有输出。"""
    adopt = getattr(jobs, "adopt", None)
    if adopt is None:
        # 长驻进程里 storage.jobs 可能还是旧版（热加载不覆盖它），
        # 此时不能把 AttributeError 抛给模型——那会把已经跑出来的
        # 输出全丢掉，模型只能重跑，产生重复副作用。
        # 退化为「终止 + 回传已有输出」，至少不白跑。
        try:
            proc.kill()
        except Exception as _e:
            _qnote(_e, "tools/shell.py:250")
        _close_quiet(fh)
        out = _read_out(path)
        return ("[超时] 命令超过 %ds 未返回，已终止"
                "（当前 jobs 模块不支持自动接管，重启 xlly 后恢复）。\n"
                "长任务请改用 run_shell_bg。\n" % tmo
                + ("\n--- 已产生的输出 ---\n" + out if out.strip() else ""))
    _cmddesc = (command if isinstance(command, str)
                else " ".join(str(x) for x in command))
    jid = adopt(proc, _cmddesc, fh=fh, out_path=path)
    if isinstance(jid, tuple):
        proc.kill()
        return f"[超时] 命令超过 {tmo}s，且转后台失败：{jid[1]}"
    return ("[已转后台] 命令超过 %ds 仍在运行，已交给后台继续执行，"
            "**没有中断**。\n"
            "job_id=%s\n"
            "用 job_status 查状态、job_tail 看输出、job_kill 终止。\n"
            "不要重新执行同一条命令（会重复副作用）。" % (tmo, jid))


def _close_quiet(fh) -> None:
    """关文件句柄；已关/None 都不抛。"""
    if not fh:
        return
    try:
        fh.close()
    except Exception as _e:
        _qnote(_e, "tools/shell.py:close")


def _remove_quiet(path) -> None:
    """删临时日志；不存在/被占用都不抛。"""
    try:
        os.remove(path)
    except Exception as _e:
        _qnote(_e, "tools/shell.py:281")


#: 已经自带结局标记的输出——不能再叠加，否则前缀判据与 UI 都会打架。
_MARKED_HEADS = ("[错误]", "[超时]", "[已取消]", "[已转后台]", "[失败]",
                 "[工具异常]", "[已自动落地为脚本执行：")

#: "命令没能执行"的证据（不是"命令跑了但失败"）。
#: 为什么用文本证据而不是只看返回码：实测 `run_shell("不存在的命令")` 在
#: Windows 上走到这里时 `proc.returncode` 是 **1** —— 因为命令被包成
#: `cmd /c "..."` 后，cmd 找不到命令时同样返回 1，与"命令真跑了但退出非零"
#: 完全同码。9009 只在**不带引号**的写法下出现，靠它做判据会漏掉真实路径，
#: 所以补充文本证据。
#:
#: [2026-10-10 修·去掉两条会误报的句式] 初版把 `系统找不到指定的路径` 和
#: `No such file or directory` 也当证据 —— **那是误报**。实测（手机上）：
#: `grep zzz 不存在的文件` 也会打印 "No such file or directory"（退出码 2），
#: 于是被标成"命令未能执行"。可 grep 明明跑起来了，只是没找到文件；
#: 谎报会骗模型去重复执行，正是本项目明令避免的"重复副作用"。
#: 现在只认**专指命令本身不存在**的句式，并按平台区分（避免用另一平台的
#: 输出文案误判本平台）。
_NOT_EXECUTED_WIN = (
    "不是内部或外部命令", "不是内部命令",
    "is not recognized as an internal or external command",
)
_NOT_EXECUTED_POSIX = (
    "command not found", "未找到命令", "找不到命令",
)
#: 只可能是"命令没能执行"的退出码（9009 = cmd 无引号时的约定码，127 = POSIX）
_NOT_EXECUTED_CODES = (9009, 127)


def _not_executed_signature(rc, text):
    """返回命中的证据描述；没有返回空串。"""
    if rc in _NOT_EXECUTED_CODES:
        return "退出码 %s" % rc
    low = text.lower()
    if os.name == "nt":
        for m in _NOT_EXECUTED_WIN:
            if m.lower() in low:
                return "Windows 报错文案"
        return ""
    for m in _NOT_EXECUTED_POSIX:
        if m.lower() in low:
            return "shell 报错文案"
    return ""


def _mark_exit(rc, out, command=""):
    """按子进程结局给输出加标记。

    [2026-10-10 新增] 为什么必须补这一层 —— 实测：`run_shell("不存在的命令")`
    返回的是 Windows 那句"不是内部或外部命令"，**没有任何错误前缀**，于是
    `registry.result_ok()` 把它判成**成功**。后果是四个消费者全部吃错信号：
      · agent/loop 的内核重试闸门（连环失败不再触发换路）
      · growth/learning_loop（失败不沉淀 → "记住教训"整条能力失效）
      · agent/loop 的 logger.turn(ok=...)
      · 给经验/技能发的奖励（假成功当干净回合）
    根因不在判据在上游：`proc.poll()` 明明拿到了返回码，`_exec_auto` 却把它丢了。

    为什么不给所有非零返回码都加标记：`grep` 没匹配到、`git diff` 有差异、
    测试命令按失败数返回——这些都是**正常语义**的非零码。加了会把它们谎报成
    "命令没能执行"，模型会重复跑，那正是本项目明令避免的"重复副作用"。
    所以只标**有证据表明命令根本没跑起来**的那一档；其余非零码保留输出原样，
    判据与改动前完全一致（仍按内容前缀）。
    """
    body = (out or "").strip()
    text = body or "(无输出)"
    head = text.lstrip()[:24]
    if any(head.startswith(p) for p in _MARKED_HEADS):
        return text
    sig = _not_executed_signature(rc, text)
    if sig:
        return ("[错误] 命令未能执行（%s）—— 命令名或路径可能拼错了，"
                "请先确认它存在再重试，不要原样重发。\n%s" % (sig, text))
    return text


def _smart_decode(raw):
    """智能解码命令输出：Windows 子进程可能写 GBK，Unix 写 UTF-8。

    [2026-10-02 编码修复] 原来固定按 UTF-8 读，而 Windows 上 cmd 里
    的 Python 子进程默认按 GBK（cp936）写字节——中文全变成 \"�?\"，
    用户看到的就是「无法解析的符号」。现在两种都试。

    另：超长输出会 seek 到文件中段，可能把多字节字符切断，所以
    解码失败时再从开头跳过 1~3 字节重试。
    """
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            for skip in (1, 2, 3):
                try:
                    return raw[skip:].decode(enc)
                except UnicodeDecodeError:
                    continue
            continue
    return raw.decode("utf-8", "replace")


def _read_out(path, limit=200000):
    """读命令输出。超长时只保留尾部——避免几百兆日志灌进上下文把预算烧光。"""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            if size > limit:
                f.seek(size - limit)
                raw = f.read()
                head = "[输出过长（%d 字节），只保留最后 %d 字节]\n" % (size, limit)
            else:
                raw = f.read()
                head = ""
        return head + _smart_decode(raw)
    except Exception as e:
        return "[读取输出失败] %s" % e
