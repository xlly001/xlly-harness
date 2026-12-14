# -*- coding: utf-8 -*-
r"""审批提问的人话版：**说清楚会改什么、改了会怎么样**。

[2026-10-11 新增] 起因（主人原话）：
    「这种问用户的要说清楚会改什么，改了会怎么样」
原来的提问长这样：
    [权限·全部权限] 允许执行 run_shell 吗？原因：…，参数：command=cd /d L:\… && python
    C:\Users\…\xlly_fix_danger.py && python C:\…（**被截断**）
三个毛病：① 参数被截到 120 字符，用户看不到这条命令到底干什么；② 不说会改哪些文件、
影响面多大；③ 不说"批准了会怎样、拒绝了会怎样"。

本模块只做一件事：把 (工具名, 参数) 翻译成**确定性的、可审的**影响说明（纯代码，不调模型）：
    describe(tool, args) -> {what, changes, scope, reversible, risks, unknown, command}
    question(tool, args, decision) -> 给人看的多行提问文本

口径（刻意保守，宁可说"看不出来"也不编）：
  · `cd X && python Y.py`：X 只算"工作目录"，不算是"改 X"；
  · `python <脚本>`：脚本内容不在命令里 -> 明说「看不出具体改什么，建议先看脚本」；
  · `2>/dev/null`、`>nul`、`2>&1` 是噪音，不算"写入"；真正的 `> file` 才算；
  · "能不能回滚"只认能查证的事实：文件在不在 git 里。查不到就说"不确定"。
"""

import os
import re
from ..quiet import note as _qnote

# ── 工具名 -> 人话 ──────────────────────────────────────────
TOOL_LABEL = {
    "run_shell": "跑一条本机命令",
    "run_shell_bg": "在后台跑一条本机命令",
    "write_file": "写一个文件",
    "append_file": "往文件末尾追加内容",
    "edit_file": "改文件里的某段内容",
    "delete_file": "删一个文件",
    "self_write_file": "改 agent 自己的源码",
    "plugin_create": "新建一个插件",
    "set_permission": "改权限档位（安全策略）",
    "set_auto_approve": "改自动审批规则（安全策略）",
    "set_config": "改配置（安全策略）",
}

DEV_TOOLS = {"self_write_file", "plugin_create", "set_permission",
             "set_auto_approve", "set_config"}

#: 类别 -> 命中词（在**去噪后的单个命令段**里找）
GROUPS = (
    ("删除", ("rm ", "rm\t", "del ", "erase ", "rd ", "rmdir", "remove-item",
              "unlink", "rmtree", "-delete")),
    ("移动/改名", ("mv ", "move ", "move-item", "rename ", "ren ", "ren\t")),
    ("装依赖", ("pip install", "pip3 install", "npm install", "npm i ", "pnpm add",
                "pnpm install", "yarn add", "apt install", "apt-get install",
                "dnf install", "pkg install", "choco install", "winget install")),
    ("联网/上传下载", ("curl", "wget", "git clone", "git fetch", "git pull",
                       "git push", "ssh ", "scp ", "adb ", "invoke-webrequest")),
    ("停/杀进程", ("kill ", "taskkill", "pkill", "stop-process", "systemctl",
                   "sc stop", "sc start", "net stop", "net start")),
    ("改权限/提权", ("chmod", "chown", "icacls", "takeown", "attrib", "sudo",
                     "runas", "verb runas")),
    ("数据库/迁移", ("sqlite3", "psql", "mysql ", "alembic", ".py migrate")),
    ("版本控制改动", ("git checkout", "git reset", "git clean", "git restore",
                      "git commit", "git add", "git stash", "git rm")),
    ("原地改文件", ("sed -i", "-i 's/", "-i \"s/", "tee ", "set-content",
                    "out-file", "add-content", "truncate", "touch ",
                    "copy ", "cp ", "xcopy", "robocopy")),
)

READ_FIRST = ("ls", "dir", "get-childitem", "cat ", "type ", "get-content", "head ",
              "tail ", "wc ", "grep", "select-string", "find ", "where ", "which ",
              "git status", "git log", "git diff", "git show", "git branch",
              "echo ", "python --version", "pip list", "pip show", "tasklist",
              "netstat", "ipconfig", "whoami", "pwd", "whoami", "free", "df ")

_TEST_RE = re.compile(r"(pytest|unittest|_test\.py|run_tests|block_audit|compileall|"
                      r"python\s+-m\s+\w+\.\w+)", re.I)
_SCRIPT_RE = re.compile(r"^(?:python[0-9.]*|py|pythonw)\s+(?P<p>[^\s-]\S*\.py)\b", re.I)

_PKG_RE = re.compile(r"xlly[_-](?:agent|harness)", re.I)
_SPLIT_RE = re.compile(r"\s*(?:&&|\|\||;|\|)\s*")
_EXT = (".py", ".md", ".toml", ".json", ".txt", ".bat", ".sh", ".ps1", ".db",
        ".log", ".yaml", ".yml", ".js", ".ts", ".vue", ".css", ".html", ".exe",
        ".cfg", ".ini", ".sql", ".csv", ".zip")


def _s(v):
    return str(v if v is not None else "").strip()


def _cmd_of(args: dict) -> str:
    a = args or {}
    for k in ("command", "cmd", "script", "code"):
        if a.get(k):
            return _s(a[k])
    return ""


def _path_of(args: dict) -> str:
    a = args or {}
    for k in ("path", "file_path", "filepath", "target", "name"):
        if a.get(k):
            return _s(a[k])
    return ""


def _segments(cmd: str) -> list:
    return [p.strip() for p in _SPLIT_RE.split(_s(cmd)) if p.strip()]


def _strip_noise(seg: str) -> str:
    """删掉重定向噪音：`2>/dev/null`、`>nul`、`2>&1` 都不算"写入"。"""
    s = re.sub(r"\d?>\s*(?:/dev/null|nul)\b", " ", _s(seg), flags=re.I)
    s = re.sub(r"\d?>&\d+", " ", s)
    return s.strip()


def _is_cd(seg: str) -> bool:
    return bool(re.match(r"^(cd|chdir|pushd|set-location)\b", _s(seg), re.I))


def _path_tokens(seg: str) -> list:
    """段里的"像路径的参数"：整块取，不再从中间截半截。

    刻意滤掉三类噪音：命令行开关（`-x`、`cd /d` 的 `/d`）、
    sed 表达式（`s/a/b/`）、重定向符号。
    """
    out = []
    for tok in re.split(r"\s+", _s(seg)):
        t = tok.strip("\"'`").rstrip(",;")
        if not t or t.startswith("-") or t.startswith(">"):
            continue
        if re.match(r"^/[a-z]$", t):                # cd /d、dir /s 这类开关
            continue
        if re.match(r"^s[/|#]", t):                 # sed 's/a/b/'
            continue
        if re.match(r"^[<|&]", t) or t in ("/dev/null", "nul"):
            continue
        if ("/" in t or "\\" in t or t.startswith("~")) or t.lower().endswith(_EXT):
            if t not in out:
                out.append(t)
    return out


def _is_test_script(p: str) -> bool:
    """`python tests/x_test.py`、run_tests、block_audit 这类是"跑测试"，不是"未知脚本"。"""
    low = _s(p).replace("\\", "/").lower()
    return bool(re.search(r"(^|/)(tests?|test)/", low)
                or low.endswith("_test.py")
                or re.search(r"(run_tests|block_audit|_audit|selftest)", low))


def _is_cache_path(p: str) -> bool:
    """缓存/临时产物：删它不算"改自身代码"。"""
    low = _s(p).replace("\\", "/").lower()
    return bool(re.search(r"(__pycache__|\.pyc$|/tmp/|/temp/|/logs?/|\.log$|"
                          r"__cache__|\.cache)", low))


def paths_in(text: str) -> list:
    """命令里出现过的路径（含 cd 目标），去重保序。"""
    out = []
    for seg in _segments(text):
        for t in _path_tokens(_strip_noise(seg)):
            if t not in out:
                out.append(t)
    return out[:16]


def _is_self_path(p: str) -> bool:
    return bool(_PKG_RE.search(p)) or "xlly-harness" in _s(p).replace("\\", "/").lower()


# ── 能不能回滚：只认查得到的事实 ────────────────────────────
def _git_root(hint: str = "") -> str:
    """找一个**真的在 git 里**的根：先看目标文件所在目录，再看 cwd，
    最后才退回配置里的数据根（注意：本项目 config.ROOT_DIR 是**数据根**，
    不是仓库根 —— 之前直接拿它当仓库根，导致"能不能回滚"永远查不出来）。"""
    cands = []
    try:
        if hint and os.path.isabs(os.path.expanduser(hint)):
            p = os.path.expanduser(hint)
            cands.append(p if os.path.isdir(p) else os.path.dirname(p))
    except Exception as _e:                                            # noqa: BLE001
        _qnote(_e, "safety/impact.py:180")
    try:
        cands.append(os.getcwd())
    except Exception as _e:                                            # noqa: BLE001
        _qnote(_e, "safety/impact.py:184")
    try:
        from .. import config as C
        d = _s(getattr(C, "ROOT_DIR", "") or getattr(C, "WORKSPACE", ""))
        if d:
            cands += [d, os.path.dirname(d.rstrip("\\/")),
                      os.path.join(d, "xlly-harness")]
    except Exception as _e:                                            # noqa: BLE001
        _qnote(_e, "safety/impact.py:192")
    try:
        import subprocess
        for c in cands:
            if not c or not os.path.isdir(c):
                continue
            if subprocess.run(["git", "-C", c, "rev-parse", "--git-dir"],
                              capture_output=True, timeout=6).returncode == 0:
                return c
    except Exception as _e:                                            # noqa: BLE001
        _qnote(_e, "safety/impact.py:202")
    return ""


def git_facts(rel: str) -> dict:
    """目标文件的版本控制事实：{in_repo, tracked}。查不到就都是 False。"""
    out = {"in_repo": False, "tracked": False, "root": ""}
    p = _s(rel)
    if not p:
        return out
    root = _git_root(p)
    if not root:
        return out
    out["in_repo"], out["root"] = True, root
    try:
        import subprocess
        q = p
        if os.path.isabs(os.path.expanduser(p)):
            try:
                q = os.path.relpath(os.path.expanduser(p), root)
            except Exception:                                    # noqa: BLE001
                q = p
        out["tracked"] = subprocess.run(
            ["git", "-C", root, "ls-files", "--error-unmatch", q],
            capture_output=True, timeout=6).returncode == 0
    except Exception as _e:                                            # noqa: BLE001
        _qnote(_e, "safety/impact.py:228")
    return out


def rollback_note(rel: str = "") -> str:
    """一行"能不能回滚"。**只根据能查证的事实说话**。"""
    if rel:
        f = git_facts(rel)
        if f["tracked"]:
            return "是（在 git 里，可用 git 回滚）"
        if f["in_repo"]:
            return "否（这份文件还没进 git：改前请自己备份）"
        if os.path.isabs(rel) or rel.startswith("~"):
            return "不确定（工作区外，没有版本控制信息）"
        return "不确定（没查到版本控制信息）"
    return "不确定"


def describe(tool_name: str, args: dict = None) -> dict:
    """把一次工具调用翻译成影响说明。**任何异常都不往外抛**，最差 unknown=True。"""
    tool = _s(tool_name)
    args = args if isinstance(args, dict) else {}
    out = {"tool": tool, "label": TOOL_LABEL.get(tool, tool or "未知动作"),
           "what": "", "changes": [], "scope": "本机", "reversible": "不确定",
           "risks": [], "unknown": False, "command": "", "cwd": ""}
    try:
        if tool in ("run_shell", "run_shell_bg"):
            _describe_shell(out, _cmd_of(args))
        elif tool in ("write_file", "append_file", "edit_file", "delete_file",
                      "self_write_file"):
            _describe_file(out, tool, args)
        else:
            out["what"] = out["label"]
            out["changes"] = ["%s=%s" % (k, _s(v)[:80]) for k, v in list(args.items())[:4]]
            if tool in DEV_TOOLS:
                out["risks"].append("改的是 agent 自身/安全策略：影响后续所有回合")
            out["unknown"] = True
    except Exception as e:                                       # noqa: BLE001
        out["unknown"] = True
        out["what"] = "（影响说明生成失败：%s）" % type(e).__name__
    return out


def _describe_shell(out: dict, cmd: str) -> None:
    out["command"] = cmd
    cwd, cats, tests, scripts, write_paths, del_paths = [], [], [], [], [], []
    readonly_only = True
    for seg in _segments(cmd):
        seg = _strip_noise(seg)
        if not seg:
            continue
        if _is_cd(seg):
            t = _path_tokens(seg)
            if t:
                cwd.append(t[0])
            continue
        low = " " + seg.lower() + " "
        hits = [name for name, words in GROUPS if any(w in low for w in words)]
        if re.search(r"(?<![0-9<>])>>?\s*[^\s>|&]", seg):        # 真·写文件重定向
            hits.append("写入/覆盖")
        p = _path_tokens(seg)
        if "删除" in hits:
            del_paths += p
        if any(h in hits for h in ("写入/覆盖", "原地改文件", "移动/改名")):
            write_paths += p
        if hits:
            readonly_only = False
            cats += hits
        m = _SCRIPT_RE.match(seg.strip())
        if m:
            p = m.group("p")
            if _is_test_script(p):
                tests.append(seg.strip()[:60])
            else:
                scripts.append(p)
            readonly_only = False
        elif _TEST_RE.search(seg):
            tests.append(seg.strip()[:60])
            readonly_only = False
        elif not hits and not seg.lower().startswith(READ_FIRST):
            readonly_only = False

    if cwd:
        out["cwd"] = cwd[0]
    uniq = []
    for c in cats:
        if c not in uniq:
            uniq.append(c)
    if uniq:
        out["what"] = "跑一条本机命令：" + "、".join(uniq)
    elif tests:
        out["what"] = "跑测试/校验命令（不改你的文件；测试自己可能写临时文件）"
    elif scripts:
        out["what"] = "跑一个脚本（**脚本内容不在这条命令里**，我看不到它具体会改什么）"
        out["unknown"] = True
    elif readonly_only:
        out["what"] = "跑一条**只读**命令（只是看，不改动）"
    else:
        out["what"] = "跑一条本机命令"
        out["unknown"] = True
    if cwd:
        out["what"] += "（先切到 %s）" % cwd[0]

    # 会改动什么
    selfp = [p for p in (del_paths + write_paths) if _is_self_path(p) and not _is_cache_path(p)]
    cachep = [p for p in (del_paths + write_paths) if _is_cache_path(p)]
    if selfp:
        out["changes"].append("改 agent 自己的代码：" + "、".join(dict.fromkeys(selfp))[:160])
        out["risks"].append("动的是它自身：改错了它可能起不来")
    if cachep:
        out["changes"].append("动的只是缓存/临时产物：" + "、".join(dict.fromkeys(cachep))[:160])
    others = [p for p in (del_paths + write_paths)
              if p not in selfp and p not in cachep]
    if others:
        out["changes"].append("涉及的路径：" + "、".join(dict.fromkeys(others))[:200])
    if scripts:
        out["changes"].append("要执行的脚本：" + "、".join(dict.fromkeys(scripts))[:200])
        out["risks"].append("脚本不在命令里 -> 想确认改动范围，请先看这个脚本的内容")
    if tests:
        out["changes"].append("要跑的测试：" + "、".join(dict.fromkeys(tests))[:160])
    if not out["changes"]:
        out["changes"].append("没有识别到会写入/删除的路径")

    # 影响面
    allp = del_paths + write_paths + scripts + cwd
    home = (os.path.expanduser("~") or "").lower()
    out_abs = [p for p in allp if re.match(r"^[A-Za-z]:\\", p) or p.startswith("/")]
    if any(home and p.lower().startswith(home) for p in out_abs):
        out["scope"] = "工作区外（用户目录/临时目录）"
    elif any(p for p in out_abs if not _is_self_path(p)):
        out["scope"] = "含工作区外的绝对路径"
    else:
        out["scope"] = "本机工作区"

    # 能不能回滚 / 有什么风险
    if del_paths:
        only_cache = all(_is_cache_path(p) for p in del_paths)
        if only_cache:
            out["reversible"] = "不可逆，但删的是缓存/临时产物（通常可重建）"
            out["risks"].append("含删除：删的是缓存，一般能重新生成")
        else:
            out["reversible"] = "**很可能是不可逆的**（有删除动作）"
            out["risks"].append("含删除：删掉的通常找不回来（除非有备份/git）")
    elif write_paths:
        out["reversible"] = rollback_note(write_paths[0])
        out["risks"].append("会写入/覆盖上面这些路径")
    elif scripts:
        out["reversible"] = rollback_note(scripts[0])
    elif tests:
        out["reversible"] = "无改动（跑测试本身）"
    elif readonly_only:
        out["reversible"] = "无改动"
    if "装依赖" in uniq:
        out["risks"].append("会改 Python/Node 环境（可能装到 U 盘或用户目录）")
    if "停/杀进程" in uniq:
        out["risks"].append("会停/杀进程：正在跑的任务会被打断")
    if "联网/上传下载" in uniq:
        out["risks"].append("会联网（可能上传/下载内容）")
    if "改权限/提权" in uniq:
        out["risks"].append("改的是权限/所有权")


def _describe_file(out: dict, tool: str, args: dict) -> None:
    p = _path_of(args)
    exists = False
    try:
        exists = bool(p) and os.path.isfile(os.path.expanduser(p))
    except Exception:                                            # noqa: BLE001
        exists = False
    act = ("删掉" if tool == "delete_file" else
           ("新建" if not exists else ("追加" if tool == "append_file" else "覆盖/修改")))
    out["changes"] = ["%s：%s" % (act, p or "（没给路径）")]
    out["what"] = "%s%s" % (TOOL_LABEL.get(tool, tool),
                            "（改自身源码）" if (tool == "self_write_file"
                                                 or _is_self_path(p)) else "")
    n = len(_s((args or {}).get("content") or (args or {}).get("new_string")
               or (args or {}).get("text")))
    if n:
        out["changes"].append("写入长度：%d 字符" % n)
    out["scope"] = ("工作区外" if re.match(r"^[A-Za-z]:\\", p or "")
                    or (p or "").startswith(("~", "/")) else "本机工作区")
    if tool == "delete_file":
        out["reversible"] = "**不可逆**（删除）"
        out["risks"].append("删掉就没了（除非有备份/git）")
    else:
        out["reversible"] = rollback_note(p)


def _wrap(text: str, width: int, indent: str = "  ") -> list:
    """按显示宽度折行（中文按 2 列算）。"""
    import unicodedata

    lines, cur, curw = [], "", 0
    for ch in _s(text):
        cw = 2 if unicodedata.east_asian_width(ch) in "WF" else 1
        if cur and curw + cw > width:
            lines.append(indent + cur)
            cur, curw = "", 0
        cur += ch
        curw += cw
    if cur:
        lines.append(indent + cur)
    return lines


def question(tool_name: str, args: dict = None, decision: dict = None,
             width: int = 72, cmd_limit: int = 600) -> str:
    """给用户看的审批提问：会做什么 / 改什么 / 影响面 / 批准与拒绝各会怎样。"""
    d = describe(tool_name, args)
    dec = decision if isinstance(decision, dict) else {}
    level = _s(dec.get("level"))
    L = ["[权限%s] 允许执行 %s 吗？" % (("·" + level) if level else "", tool_name), ""]
    L.append("▸ 会做什么：%s" % (d["what"] or d["label"]))
    for i, c in enumerate(d["changes"][:4]):
        L.append("%s%s" % ("▸ 会改动：" if i == 0 else "          ", c))
    L.append("▸ 影响面：%s ｜ 能不能回滚：%s" % (d["scope"], d["reversible"]))
    for r in d["risks"][:3]:
        L.append("▸ 要留意：%s" % r)
    if d["unknown"]:
        L.append("▸ 批准后：**照原文执行**（这条我看不出具体会改什么，所以只能原样跑）")
    else:
        L.append("▸ 批准后：按上面说的执行")
    L.append("▸ 拒绝后：不执行这一条；我会换一种不改动你东西的做法，或等你别的指示")
    if dec.get("reason"):
        L += ["", "为什么问你：%s" % _s(dec.get("reason"))[:160]]
    cmd = d.get("command") or ""
    if cmd:
        shown = cmd if len(cmd) <= cmd_limit else (cmd[:cmd_limit]
                                                   + "…（还有 %d 字符没显示）"
                                                   % (len(cmd) - cmd_limit))
        L += ["", "命令原文："] + _wrap(shown, max(24, int(width) - 4), "  ")
    return "\n".join(L)


def summary(tool_name: str, args: dict = None) -> str:
    """一行版（给日志/审计用）。"""
    d = describe(tool_name, args)
    ch = ("；改动：" + "；".join(d["changes"][:2])) if d["changes"] else ""
    return "%s → %s%s ｜ 影响面 %s ｜ 回滚 %s" % (
        tool_name, d["what"] or d["label"], ch, d["scope"], d["reversible"])
