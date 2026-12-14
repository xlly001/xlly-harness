"""port 架构：跨平台 —— 先勘察宿主能力，再按平台分支规划，本机逐项验证，交付附平台矩阵。

[2026-10-11 新增] 架构层第七个成员。分歧轴：**平台可迁移性**。

    react/plan/reflexion/debate/union/probe  都在"怎么想"，但它们心里都默认
        「能在我这台机器上跑」= 「这事成立」。跨平台项目里这句话不成立。
    port 把**宿主能力面**当一等约束：先勘察（代码探测，不听模型自述），
        再要求做法带平台分支，再在本机逐项验证，交付时必须声明
        "哪些平台验证过、哪些没验证、迁移还缺什么"。

它治的失败模式：**单平台假设** —— 把"在我这儿能跑"当成"到处能跑"。
它自己的失败模式：**分支爆炸**（给每个平台都写一套、还都声称验证过）——
    压法：只在本机验证，其余平台一律标未验证，绝不假装全平台验证过。

本文件里"我们真踩过的坑"是**代码里的能力表**（KNOWN_LIMITS），不靠模型记忆：
    exFAT 无硬链接 / WSL 的 bash 可能是 stub / PowerShell 内联引号 /
    Termux heredoc 要 TMPDIR / /data/local/tmp 建不了子目录 / adb exec-out 混 stderr。

三处硬逻辑（不调模型）：
  1. build_profile()   宿主能力面（复用 platforms 适配层，不重造）
  2. classify_step()   逐步判定 native / branch / host_only / impossible
  3. port_gate()       交付闸：impossible 不许交付（先一轮改写，仍不行就 ok=False）；
                       host_only 必须在交付物里带「平台矩阵」段（模型漏写由代码补）
"""

import json
import os
import subprocess
import re
import sys

from .base import ArchBase, ArchContext, make_result
from ..quiet import note as _qnote

DEFAULT_TARGETS = ("win", "linux", "macos", "termux")
DEFAULT_MAX_STEPS = 3

#: 各平台"真踩过"的限制（代码里的能力表；模型不知道这些，也不该靠它记）
KNOWN_LIMITS = {
    "termux": [
        "/data/local/tmp 建不了子目录（run-as 身份），临时文件要放 $PREFIX/tmp",
        "sh 的 heredoc 需要 TMPDIR 可写，否则报 can't create temporary file",
        "没有 systemd；长驻要靠 keeper/守护脚本",
        "Termux:API（通知/剪贴板/唤醒）需要单独装 App 并授权",
        "文件系统可能是 sdcardfs/FUSE：硬链接、权限位、大小写敏感性都与 ext4 不同",
    ],
    "win": [
        "PowerShell 内联引号极易被吃（统一写脚本文件再执行）",
        "没有 bash 时 .sh 不能直接跑，要走平台适配器的 shell_argv",
        "exFAT 不支持硬链接 —— 写新文件的工具会直接失败",
        "路径反斜杠/UNC/长路径（260）与 POSIX 不同",
    ],
    "linux": [
        "WSL 里的 bash 可能只是 stub（没有发行版）—— 判存在不等于可用",
        "没有 systemd 时守护要靠自身 keeper",
        "发行版之间 /etc、包管理器差异大",
    ],
    "macos": [
        "TCC 权限（屏幕录制/辅助功能/文件）需单独授权，check_permissions 才能查",
        "没有 systemd，launchd 语义不同",
        "默认大小写不敏感文件系统（HFS+/APFS 默认）",
    ],
}

#: 能力标签 -> 标记词。**按能力判定**，不按平台名判定：
#:   「用 bash 跑脚本」需要的是 unix 能力，不是"linux 这个平台"；
#:   在 Windows 上它就该判 impossible，而不是因为它同时属于三族就算"有分支"。
TAG_PATTERNS = (
    ("win", r"powershell|\.ps1\b|winreg|注册表|\bwin(dows)?\b|taskkill|\.exe\b|exfat|批处理|\bbat\b|cmd\.exe"),
    ("unix", r"bash|\.sh\b|chmod|chown|stat -c|/etc/|/usr/|/var/|/tmp/|/proc|posix|\bunix\b|\blinux\b|sed -i|awk\b"),
    ("termux", r"termux|/data/data/com\.termux|run-as|termux-api|pkg install|sdcardfs"),
    ("systemd", r"systemd|systemctl|journalctl"),
    ("launchd", r"launchd|launchctl|\btcc\b|macos|darwin|homebrew"),
    ("apt", r"apt-get|apt install|\byum\b|\bdnf\b|pacman|apk add"),
)

#: 各宿主**实际具备**的能力标签（与 platforms 适配层的 key 对齐）
HOST_ABILITIES = {
    "win":    {"win", "powershell"},
    "linux":  {"unix", "bash", "systemd", "apt"},
    "macos":  {"unix", "bash", "launchd", "tcc"},
    "termux": {"unix", "bash", "termux", "run-as"},
}

#: 「本机专有」标签：用了它就说明迁移性未知（即使本机能跑）
HOST_SPECIFIC_TAGS = {"win", "powershell", "systemd", "launchd", "tcc", "termux",
                      "run-as", "apt"}


def tags_in(text: str) -> set:
    """这段做法需要哪些能力标签。"""
    s = str(text or "").lower()
    return {tag for tag, pat in TAG_PATTERNS if re.search(pat, s, re.I)}


def host_abilities(profile: dict) -> set:
    """本机具备的能力标签（认不出的平台给空集 -> 一律按 impossible 处理，宁严不宽）。"""
    return set(HOST_ABILITIES.get(str((profile or {}).get("platform") or ""), set()))


def _cfg(name, default=None):
    """读配置项（取不到就给默认值，不抛）。"""
    try:
        from .. import config as _c
        return getattr(_c, name, default)
    except Exception:                                            # noqa: BLE001
        return default


def _stripFence(text: str) -> str:
    s = str(text or "").strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", s, re.S)
    return (m.group(1) if m else s).strip()


def parse_json(text: str):
    """尽力解析 JSON，失败返回 None（调用方降级，不抛）。"""
    try:
        return json.loads(_stripFence(text))
    except Exception:                                            # noqa: BLE001
        return None


def _text(value) -> str:
    if isinstance(value, (list, tuple)):
        return " ".join(str(x) for x in value)
    return str(value or "")


# ── 硬逻辑 1：宿主能力面 ─────────────────────────────────────
def build_profile(key: str, adapter=None, extra: dict = None) -> dict:
    """按平台 key + 适配器组装能力面。**纯函数式**，便于注入测试。"""
    prof = {
        "platform": str(key or "unsupported"),
        "family": "win" if str(key) == "win" else "posix",
        "python": sys.version.split()[0],
        "os_name": os.name,
        "known_limits": list(KNOWN_LIMITS.get(str(key), [])),
    }
    if adapter is not None:
        for field, fn in (("has_bash", "has_bash"),
                          ("bash_path", "bash_path"),
                          ("python_exe", "get_python_exe"),
                          ("root", "get_root_path")):
            try:
                val = getattr(adapter, fn)()
                prof[field] = bool(val) if field == "has_bash" else str(val or "")
            except Exception:                                    # noqa: BLE001
                prof[field] = None
        try:
            ok, msg = adapter.check_permissions()
            prof["permissions"] = {"ok": bool(ok), "msg": str(msg or "")[:200]}
        except Exception:                                        # noqa: BLE001
            prof["permissions"] = None
    if extra:
        prof.update(extra)
    return prof


def host_profile() -> dict:
    """本机能力面：**只靠代码探测**（platforms 适配层 + os/sys），不调模型。"""
    key, adapter = "unsupported", None
    try:
        from ..platforms import current_platform_name, safe_get_platform_adapter
        key = current_platform_name()
        adapter = safe_get_platform_adapter()
    except Exception as _e:                                            # noqa: BLE001
        _qnote(_e, "arch/port.py:166")
    return build_profile(key, adapter)


def profile_lines(profile: dict) -> str:
    """把能力面渲染成给模型看的一段（它必须承认这些事实，不许自己猜）。"""
    p = profile or {}
    out = ["- 平台：%s（家族 %s）" % (p.get("platform"), p.get("family")),
           "- Python：%s ｜ 有 bash：%s ｜ python 解释器：%s"
           % (p.get("python"), p.get("has_bash"), p.get("python_exe") or "未知"),
           "- 本机具备的能力标签：%s" % ("/".join(sorted(host_abilities(p))) or "（未识别）")]
    if p.get("permissions"):
        out.append("- 权限自检：%s %s" % ("通过" if p["permissions"].get("ok") else "未通过",
                                        p["permissions"].get("msg") or ""))
    limits = p.get("known_limits") or []
    out.append("- 已知限制：" + ("；".join(limits) if limits else "（无记录）"))
    return "\n".join(out)


def classify_step(step: dict, profile: dict, targets=None) -> dict:
    """判定一步的可迁移性。**代码判定**：只看"这一步需要什么能力 vs 本机有什么"。

    返回 verdict ∈ native / branch / host_only / impossible，附原因。
      native       需要的能力本机都有，且不是本机专有 -> 写法通用
      host_only    需要的能力本机都有，但含本机专有标签（如 Windows 的 taskkill）—— 本机能做、迁移性未知
      branch       本机缺一部分，但同时写了本机具备的做法（有分支）
      impossible   本机缺，且只给了别的平台的做法 —— 本机跑不了
    """
    text = " ".join([_text(step.get("step")), _text(step.get("branch")),
                     _text(step.get("verify")), _text(step.get("platforms"))])
    need = tags_in(text)
    able = host_abilities(profile)
    own = str((profile or {}).get("platform") or "?")
    if not need:
        verdict, reason = "native", "没有平台专有依赖"
    elif need <= able:
        if need & HOST_SPECIFIC_TAGS:
            verdict = "host_only"
            reason = "只用到了本机（%s）专有能力：%s —— 迁移性未知" % (
                own, "/".join(sorted(need & HOST_SPECIFIC_TAGS)))
        else:
            verdict, reason = "native", "需要的能力本机都具备且不绑定平台"
    elif need & able:
        verdict = "branch"
        reason = "本机缺 %s，但已给出本机（%s）分支" % (
            "/".join(sorted(need - able)), own)
    else:
        verdict = "impossible"
        reason = "只给了 %s 的做法，本机（%s）没有对应能力" % (
            "/".join(sorted(need)), own)
    out = dict(step)
    out["needs"] = sorted(need)
    out["verdict"] = verdict
    out["verdict_reason"] = reason
    return out


def classify_steps(steps: list, profile: dict, targets=None) -> list:
    return [classify_step(s, profile, targets) for s in (steps or [])
            if isinstance(s, dict)]


def port_gate(classified: list, profile: dict) -> dict:
    """[硬逻辑 3] 交付闸的输入：哪些步骤本机做不到 / 哪些只在本机成立。"""
    blocked = [s for s in (classified or []) if s.get("verdict") == "impossible"]
    host_only = [s for s in (classified or []) if s.get("verdict") == "host_only"]
    branched = [s for s in (classified or []) if s.get("verdict") == "branch"]
    return {"blocked": blocked, "host_only": host_only, "branched": branched,
            "native": [s for s in (classified or []) if s.get("verdict") == "native"]}


def matrix_block(profile: dict, classified: list, verified: bool, extra_note: str = "") -> str:
    """代码生成的「平台矩阵」段（模型漏写时由它兜住）。"""
    p = profile or {}
    own = str(p.get("platform") or "?")
    lines = ["【平台矩阵（哪个平台验证过、哪些没验证）】",
             "- 本机（%s）：%s" % (own, "已在本机执行并核对" if verified else "未完成本机核对"),
             "- 其他平台（%s）：**未验证**，按下面的分支改写"
             % "、".join(x for x in DEFAULT_TARGETS if x != own)]
    for s in classified or []:
        # 被拦的（impossible）最该出现在平台矩阵里，别漏
        if s.get("verdict") in ("branch", "host_only", "impossible"):
            lines.append("  · [%s] %s —— %s"
                         % (s.get("verdict"), _text(s.get("step"))[:80],
                            s.get("verdict_reason") or ""))
    if extra_note:
        lines.append("- 备注：%s" % extra_note)
    return "\n".join(lines)


def has_matrix(text: str) -> bool:
    """交付物里有没有「平台矩阵」声明（代码判据，不认点名）。"""
    return bool(re.search(r"平台矩阵|已验证平台|未验证平台|平台兼容", str(text or "")))


# ── 提示词 ───────────────────────────────────────────────────
SURVEY_PROMPT = """你在做一个**多平台**项目。先接受下面这份本机能力面（由代码探测出来的事实，
不要怀疑、也不要凭印象替换）：

{profile}

目标：{goal}

要求：
- 给出分步骤做法，每一步都要说明它依赖哪个平台的能力；
- 只要各平台做法不同，就**把分支写出来**（termux / linux / macos / win，覆盖你涉及的）；
- 明确标出「这步只在本机成立」的部分，不要假装它通用；
- 不要把你没法在本机验证的东西说成已验证。

只输出 JSON，不要解释：
{{"steps":[{{"step":"做什么","platforms":["termux","linux"],
"branch":"termux: … ｜ linux: …","verify":"在本机怎么确认这步做成了"}}],
"portable_note":"一句话说明迁移性"}}
"""

REPAIR_PROMPT = """这些步骤在本机上**做不到**（本机没有对应能力）。请改写它们，
使方案能在本机落地，同时保留其他平台的分支。

本机能力面：
{profile}

做不到的步骤：
{blocked}

目标：{goal}

只输出 JSON，格式与之前一致（steps 数组）。
"""

ACT_PROMPT = """按这一步去做，只做这一步。

本机：{platform}
目标：{goal}
这一步：{step}
平台分支说明：{branch}
本机怎么确认做成了：{verify}

要求：动手前先确认本机具备这一步需要的能力；做完给出**本机可见的证据**
（命令输出、文件内容、状态变化），不要只说"已完成"。
"""

VERIFY_PROMPT = """用本机的手段核实这次改动是否真的达成了目标。

本机：{platform}（有 bash：{has_bash}）
目标：{goal}
本次改动摘要：
{summary}

要求：走本机可用的校验路径（本机 bash 不可用就别写 bash），
逐条给出「核实了什么 → 看到什么」，最后一行给 VERIFIED: 或 UNKNOWN:。
"""

REPORT_PROMPT = """把这次跨平台改动交付出去。

目标：{goal}
本机：{platform}
本次做了什么：
{summary}

本机核对结果：
{verify}

已知的平台差异与限制：
{limits}

要求：
- 结论 + 依据；依据要分清「本机验证过」和「推断」；
- **必须**单列一段「平台矩阵」，写清：本机验证了什么、其他平台未验证、迁移到其他平台还缺哪些分支；
- 不要声称在没验证过的平台上已经可用。
"""


# ── 双机验证（[2026-10-11] 新增）──────────────────────────────
def normalize_output(text) -> str:
    """比对前的归一：CRLF->LF、逐行去尾空白、去首尾空行。"""
    t = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [ln.rstrip() for ln in t.split("\n")]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    return "\n".join(lines)


def run_local_check(argv, timeout=60) -> dict:
    """在本机跑一条检查（argv 列表，不走 shell）。"""
    out = {"rc": None, "stdout": "", "stderr": "", "error": ""}
    try:
        p = subprocess.run([str(a) for a in argv], capture_output=True, timeout=timeout)
        out["rc"] = int(p.returncode)
        out["stdout"] = (p.stdout or b"").decode("utf-8", "replace")
        out["stderr"] = (p.stderr or b"").decode("utf-8", "replace")
    except FileNotFoundError as e:
        out["error"] = "命令不存在：%s" % e
    except subprocess.TimeoutExpired:
        out["error"] = "超时"
    except Exception as e:                                       # noqa: BLE001
        out["error"] = "%s: %s" % (type(e).__name__, e)
    return out


def sh_quote_script(script: str) -> str:
    """把整段脚本包成"外层壳的一道参数"（内部单引号按 '\\'' 转义）。

    为什么需要：adb/ssh 会把 argv 拼成一条命令字符串、再交给对端壳解析一层 ——
    只给参数加引号不够（实测 `sh -c export ...` 被拆开，变成打印环境变量、命令 rc=127）。
    """
    return "'" + str(script or "").replace("'", "'\\''") + "'"


def build_remote_argv(template, argv, prelude: str = "") -> list:
    """把命令填进远端模板，得到可直接 subprocess 的 argv。

    占位符：
      {cmd}       —— 命令，**每个参数**按 POSIX 规则加引号（适合不经二次解析的对端）
      {cmd_shq}   —— 整段脚本再按外层壳转义一层（**adb / ssh 必须用这个**：
                     它们会把 argv 拼成一条命令、再解析一遍）
    prelude 拼在命令前、一并放进被引用的脚本里（放前置环境，如
    `export HOME=...; export PATH=...;`）。

    示例：
      ["adb","shell","run-as","com.termux","sh","-c","{cmd_shq}"]   # 跨设备推荐
      "ssh phone {cmd_shq}"                                         # 字符串：替换后拆词
    """
    import shlex as _shlex
    cmd_str = " ".join(_shlex.quote(str(a)) for a in argv)
    script = cmd_str
    if str(prelude or "").strip():
        script = "%s %s" % (str(prelude).strip(), cmd_str)
    t = str(template or "").strip()
    repl = {"{cmd_shq}": sh_quote_script(script), "{cmd}": script}

    def _fill(text: str) -> str:
        out = str(text)
        for k, v in repl.items():            # {cmd_shq} 必须先换
            out = out.replace(k, v)
        return out

    if t.startswith("["):
        try:
            parts = json.loads(t)
            if isinstance(parts, list):
                return [_fill(x) for x in parts]
        except Exception as _e:                                        # noqa: BLE001
            _qnote(_e, "arch/port.py:410")
    import shlex
    # [2026-10-26 审计] 原来直接 `os.name != "nt"` 选 posix 模式，违反
    # 「平台差异集中在 platforms/」。平台事实由适配器给出；适配器不可用
    # （极早期启动）时按远端 POSIX 处理，失败再走下面的 dispatch 兜底。
    try:
        from ..platforms import get_platform_adapter
        _posix = bool(get_platform_adapter().posix_shell)
    except Exception as _e:                                        # noqa: BLE001
        _qnote(_e, "arch/port.py:posix_shell")
        _posix = True
    try:
        return shlex.split(_fill(t), posix=_posix)
    except Exception:                                            # noqa: BLE001
        return _fill(t).split()


def remote_runner(ctx=None, timeout=60):
    """取远端执行器。返回 (runner, why)：runner(argv)->dict；取不到时 (None, 原因)。

    来源优先级：ctx.data["remote_runner"]（测试/调用方注入）> 配置模板
    ARCH_PORT_REMOTE_CMD。模板里 {cmd} 换成"这条命令的字符串形式"，其余按 shlex 拆词。
    """
    injected = None
    try:
        injected = (ctx.data or {}).get("remote_runner") if ctx is not None else None
    except Exception:                                            # noqa: BLE001
        injected = None
    if callable(injected):
        def _via_inject(argv):
            r = injected(list(argv)) or {}
            return {"rc": r.get("rc"), "stdout": str(r.get("stdout") or ""),
                    "stderr": str(r.get("stderr") or ""), "error": str(r.get("error") or "")}
        return _via_inject, "注入的 remote_runner"
    tmpl = str(_cfg("ARCH_PORT_REMOTE_CMD", "") or "").strip()
    prelude = str(_cfg("ARCH_PORT_REMOTE_PRELUDE", "") or "").strip()
    if not tmpl:
        return None, "没有远端执行器（ctx.data['remote_runner'] 未注入，ARCH_PORT_REMOTE_CMD 也未配置）"

    def _via_template(argv):
        try:
            parts = build_remote_argv(tmpl, argv, prelude=prelude)
            p = subprocess.run(parts, capture_output=True, timeout=timeout)
            return {"rc": int(p.returncode),
                    "stdout": (p.stdout or b"").decode("utf-8", "replace"),
                    "stderr": (p.stderr or b"").decode("utf-8", "replace"), "error": ""}
        except Exception as e:                                   # noqa: BLE001
            return {"rc": None, "stdout": "", "stderr": "",
                    "error": "%s: %s" % (type(e).__name__, e)}
    return _via_template, "配置模板 ARCH_PORT_REMOTE_CMD"


def compare_check(argv, local: dict, remote: dict) -> dict:
    """比一条检查：same / diff / error。差异给出"第一处不同"的可读定位。"""
    row = {"check": " ".join(str(a) for a in argv), "status": "", "detail": ""}
    if (local or {}).get("error") or (remote or {}).get("error"):
        row["status"] = "error"
        row["detail"] = "本机：%s ｜ 远端：%s" % ((local or {}).get("error") or "-",
                                                (remote or {}).get("error") or "-")
        return row
    l_rc, r_rc = (local or {}).get("rc"), (remote or {}).get("rc")
    l_out = normalize_output((local or {}).get("stdout"))
    r_out = normalize_output((remote or {}).get("stdout"))
    if l_rc == r_rc and l_out == r_out:
        row["status"] = "same"
        row["detail"] = "rc=%s 输出一致" % l_rc
        return row
    row["status"] = "diff"
    bits = []
    if l_rc != r_rc:
        bits.append("退出码 本机=%s 远端=%s" % (l_rc, r_rc))
    if l_out != r_out:
        ll, rl = l_out.split("\n"), r_out.split("\n")
        for i in range(max(len(ll), len(rl))):
            a = ll[i] if i < len(ll) else "(缺行)"
            b = rl[i] if i < len(rl) else "(缺行)"
            if a != b:
                bits.append("第 %d 行：本机 %r ｜ 远端 %r" % (i + 1, a[:60], b[:60]))
                break
    row["detail"] = "；".join(bits) or "有差异"
    return row


def run_multi_checks(checks, runner, timeout=60) -> dict:
    """跑双机检查并汇总。checks = [[argv...], ...]；runner=None 时只报原因。"""
    res = {"enabled": False, "reason": "", "checks": 0, "same": 0, "diff": 0,
           "errors": 0, "rows": [], "remote": ""}
    rows_in = [list(c) for c in (checks or []) if isinstance(c, (list, tuple)) and c]
    if not rows_in:
        res["reason"] = "没配双机检查（ctx.data['checks'] 或 ARCH_PORT_CHECKS 为空）"
        return res
    if runner is None:
        res["reason"] = "没有远端执行器，无法比对"
        return res
    res["checks"] = len(rows_in)
    for argv in rows_in:
        loc = run_local_check(argv, timeout=timeout)
        rem = runner(argv) or {}
        row = compare_check(argv, loc, rem)
        res["rows"].append(row)
        res["same" if row["status"] == "same" else
            ("errors" if row["status"] == "error" else "diff")] += 1
    res["enabled"] = True
    res["reason"] = ("%d 项一致 / %d 项有差异 / %d 项出错"
                     % (res["same"], res["diff"], res["errors"]))
    return res


def multi_block(res: dict) -> str:
    """代码生成的双机比对段（模型漏写就由它兜住）。"""
    r = res or {}
    lines = ["【双机比对（同一组只读检查，两端各跑一遍）】"]
    if not r.get("enabled"):
        lines.append("- 未执行：%s" % (r.get("reason") or "无数据"))
        return "\n".join(lines)
    lines.append("- %s" % r.get("reason"))
    for row in (r.get("rows") or [])[:8]:
        mark = {"same": "一致", "diff": "有差异", "error": "出错"}.get(row.get("status"), "?")
        lines.append("  · [%s] %s —— %s" % (mark, row.get("check"), row.get("detail")))
    return "\n".join(lines)


class PortArch(ArchBase):
    name = "port"
    desc = ("跨平台：勘察宿主能力 -> 按平台分支规划 -> 本机逐项验证 -> 交付附平台矩阵"
            "（治『在我这儿能跑=到处能跑』）")
    priority = 55
    needs = ("runner", "loop")

    def run(self, goal: str, ctx: ArchContext, on_step=None) -> dict:
        from ..agents.team_engine import Budget

        profile, targets, max_steps = self._setup(ctx)

        budget = Budget(max_tokens=int(ctx.max_tokens or 0) or 150000, max_seconds=420)
        steps, asks, acts, repairs = [], 0, 0, 0
        own = str(profile.get("platform") or "?")

        ctx.emit("arch_start", {"text": (
            "架构 port：本机=%s ｜ 先勘察能力面 -> 规划（带平台分支）-> 本机验证 -> 平台矩阵"
            % own)})

        # ── SURVEY + PLAN（代码勘察能力面 -> 模型出带分支的步骤）──
        plines, planned, degraded, _asks = self._survey_plan(
            goal, ctx, profile, budget, steps)
        asks += _asks

        # ── GATE（代码）：impossible 先改写一轮 ──────────────
        planned, classified, gate, repairs, _asks = self._classify_gate(
            ctx, goal, profile, targets, planned, plines, budget, steps)
        asks += _asks

        if gate["blocked"]:
            # 本机做不到 —— 不许含糊交付（这是唯一会 ok=False 的架构）
            final, reason = self._blocked_report(own, profile, classified, gate)
            steps.append({"title": "REPORT 交付", "status": "failed", "result": final[:300]})
            return make_result(self.name, False, final, steps=steps, rounds=1,
                               tokens=ctx.tokens(), usage_source=ctx.usage_source(),
                               reason=reason, elapsed=ctx.elapsed(),
                               evidence=self._evidence(profile, planned, gate, asks, acts,
                                                       repairs, degraded, False, False,
                                                       targets))

        # ── ACT（本机执行，只跑本机做得到的步骤）─────────────
        ran, _acts = self._act_phase(ctx, goal, own, gate, max_steps, budget, steps)
        acts += _acts

        # ── VERIFY（本机手段核实）────────────────────────────
        summary, verify_text, verified, _acts = self._verify_phase(
            ctx, goal, own, profile, ran, budget, steps)
        acts += _acts

        # ── MULTI 双机比对（代码；没配就明确 skipped，不假装）──
        multi = self._multi_phase(ctx, steps)

        # ── REPORT（交付 + 平台矩阵，漏写就补）──────────────
        final, matrix_appended, _asks = self._report_phase(
            ctx, goal, own, profile, summary, verify_text, classified, verified,
            multi, budget, steps)
        asks += _asks

        reason = ""
        if gate["host_only"]:
            reason = ("只在本机（%s）验证；其他平台未验证：" % own
                      + "；".join(_text(s.get("step"))[:60] for s in gate["host_only"][:3]))
        return make_result(self.name, True, final, steps=steps, rounds=1,
                           tokens=ctx.tokens(), usage_source=ctx.usage_source(),
                           reason=reason, elapsed=ctx.elapsed(),
                           evidence=self._evidence(profile, planned, gate, asks, acts,
                                                   repairs, degraded, verified,
                                                   matrix_appended, targets, multi))

    # ── 分阶段（run 只做编排；每段 ≤120 行）───────────────
    @staticmethod
    def _setup(ctx) -> tuple:
        """读入能力面 / 目标平台 / 执行步数上限（配置缺失一律回落默认值）。"""
        profile = ctx.data.get("profile") or host_profile()
        targets = tuple(ctx.data.get("targets") or DEFAULT_TARGETS)
        try:
            from .. import config as _c
            max_steps = int(getattr(_c, "ARCH_PORT_MAX_STEPS", DEFAULT_MAX_STEPS)
                            or DEFAULT_MAX_STEPS)
        except Exception:                                        # noqa: BLE001
            max_steps = DEFAULT_MAX_STEPS
        return profile, targets, max(1, int(ctx.data.get("max_steps") or max_steps))

    def _survey_plan(self, goal, ctx, profile, budget, steps) -> tuple:
        """SURVEY（代码勘察能力面）+ PLAN（模型出带平台分支的步骤）。

        计划解析失败不报错：退化为单步，让后面的 GATE/ACT 照常走。
        """
        own = str(profile.get("platform") or "?")
        plines = profile_lines(profile)
        ctx.note("survey", plines[:300])
        steps.append({"title": "SURVEY 勘察宿主", "status": "done",
                      "result": "%s（bash=%s）" % (own, profile.get("has_bash"))})
        before = ctx.tokens()
        plan_text = ctx.ask("planner", SURVEY_PROMPT.format(profile=plines, goal=goal))
        budget.tokens += max(0, ctx.tokens() - before)
        planned = self._parse_steps(plan_text)
        degraded = False
        if not planned:
            degraded = True
            planned = [{"step": str(goal or "")[:200], "platforms": [own],
                        "branch": "", "verify": "在本机重复一次并看证据"}]
            ctx.note("plan", "计划解析失败 -> 退化为单步（不报错）")
        steps.append({"title": "PLAN 平台分支规划", "status": "done",
                      "result": "%d 步" % len(planned)})
        return plines, planned, degraded, 1

    def _classify_gate(self, ctx, goal, profile, targets, planned, plines,
                       budget, steps) -> tuple:
        """GATE：逐步判定可迁移性；impossible 先改写一轮（仍不行就交给交付闸）。"""
        classified = classify_steps(planned, profile, targets)
        gate = port_gate(classified, profile)
        repairs, asks = 0, 0
        if gate["blocked"]:
            repairs = 1
            blocked_txt = "\n".join("- %s（%s）" % (_text(s.get("step"))[:120],
                                                   s.get("verdict_reason"))
                                    for s in gate["blocked"])
            ctx.emit("arch_note", {"text": "有 %d 步本机做不到，先改写一轮"
                                           % len(gate["blocked"])})
            before = ctx.tokens()
            fixed_text = ctx.ask("planner", REPAIR_PROMPT.format(
                profile=plines, blocked=blocked_txt, goal=goal))
            asks = 1
            budget.tokens += max(0, ctx.tokens() - before)
            fixed = self._parse_steps(fixed_text)
            if fixed:
                planned = fixed
                classified = classify_steps(planned, profile, targets)
                gate = port_gate(classified, profile)
        steps.append({"title": "GATE 可迁移性判定", "status": "done",
                      "result": "native %d / branch %d / host_only %d / impossible %d"
                                % (len(gate["native"]), len(gate["branched"]),
                                   len(gate["host_only"]), len(gate["blocked"]))})
        return planned, classified, gate, repairs, asks

    @staticmethod
    def _blocked_report(own, profile, classified, gate) -> tuple:
        """交付闸拦下时的产出与原因（本机做不到，不假装能做）。"""
        reason = "本机（%s）做不到：" % own + "；".join(
            _text(s.get("step"))[:80] for s in gate["blocked"][:3])
        final = ("【未执行】以下步骤在本机（%s）不可行，方案需要改：\n" % own
                 + "\n".join("- %s —— %s" % (_text(s.get("step"))[:120],
                                             s.get("verdict_reason"))
                             for s in gate["blocked"])
                 + "\n\n" + matrix_block(profile, classified, verified=False,
                                         extra_note="阻塞未解除，本机未执行"))
        return final, reason

    def _act_phase(self, ctx, goal, own, gate, max_steps, budget, steps) -> tuple:
        """ACT：只跑本机做得到的步骤（上限 max_steps）。"""
        runnable = gate["native"] + gate["branched"] + gate["host_only"]
        ran = []
        for s in runnable[:max_steps]:
            ctx.emit("arch_step", {"text": "执行：%s" % _text(s.get("step"))[:60]})
            before = ctx.tokens()
            out = ctx.run_loop(ACT_PROMPT.format(
                platform=own, goal=goal, step=_text(s.get("step"))[:400],
                branch=_text(s.get("branch"))[:300] or "（无分支说明）",
                verify=_text(s.get("verify"))[:200] or "看本机实际状态"))
            budget.tokens += max(0, ctx.tokens() - before)
            s["act_result"] = str(out or "")[:600]
            ran.append(s)
            ctx.note("act/%d" % len(ran), "%s -> %s" % (_text(s.get("step"))[:60],
                                                        str(out or "")[:120]))
        steps.append({"title": "ACT 本机执行", "status": "done",
                      "result": "执行 %d 步（上限 %d）" % (len(ran), max_steps)})
        return ran, len(ran)

    def _verify_phase(self, ctx, goal, own, profile, ran, budget, steps) -> tuple:
        """VERIFY：用本机手段核实（本机 bash 不可用就别写 bash）。"""
        summary = "\n".join("- %s：%s" % (_text(s.get("step"))[:80],
                                         str(s.get("act_result") or "")[:200])
                            for s in ran) or "（没有执行任何步骤）"
        before = ctx.tokens()
        verify_text = ctx.run_loop(VERIFY_PROMPT.format(
            platform=own, has_bash=profile.get("has_bash"),
            goal=goal, summary=summary[:2000]))
        budget.tokens += max(0, ctx.tokens() - before)
        verified = "VERIFIED" in str(verify_text or "").upper()
        steps.append({"title": "VERIFY 本机核对", "status": "done",
                      "result": ("VERIFIED" if verified else "未给出明确结论")})
        return summary, verify_text, verified, 1

    @staticmethod
    def _checks_from(ctx) -> list:
        """双机检查清单：ctx 注入优先，其次配置 ARCH_PORT_CHECKS（解析失败按空）。"""
        checks = ctx.data.get("checks")
        if isinstance(checks, list):
            return checks
        try:
            raw = str(_cfg("ARCH_PORT_CHECKS", "") or "").strip()
            return json.loads(raw) if raw else []
        except Exception:                                        # noqa: BLE001
            return []

    def _multi_phase(self, ctx, steps) -> dict:
        """MULTI：同一组只读检查两端各跑一遍；没配就明确 skipped，不假装。"""
        checks = self._checks_from(ctx)
        runner, why_runner = remote_runner(ctx)
        multi = run_multi_checks(checks, runner)
        multi["remote"] = why_runner
        if multi.get("enabled"):
            steps.append({"title": "MULTI 双机比对", "status": "done",
                          "result": multi["reason"]})
            return multi
        if not checks:
            multi["reason"] = multi.get("reason") or "没配检查"
        elif runner is None:
            multi["reason"] = "%s（%s）" % (multi.get("reason"), why_runner)
        steps.append({"title": "MULTI 双机比对", "status": "skipped",
                      "result": multi.get("reason")})
        return multi

    def _report_phase(self, ctx, goal, own, profile, summary, verify_text,
                      classified, verified, multi, budget, steps) -> tuple:
        """REPORT：模型交付 + 平台矩阵/双机比对段（漏写由代码补）。"""
        before = ctx.tokens()
        final = ctx.ask("summarizer", REPORT_PROMPT.format(
            goal=goal, platform=own, summary=summary[:2000],
            verify=str(verify_text or "")[:1200],
            limits="；".join(profile.get("known_limits") or []) or "（无记录）"))
        budget.tokens += max(0, ctx.tokens() - before)
        matrix_appended = False
        if not str(final or "").strip() or str(final)[:6].startswith("[失败]"):
            final = self._fallback(goal, summary, verify_text, profile, classified, verified)
            matrix_appended = True
        elif not has_matrix(final):
            final = (str(final).rstrip() + "\n\n"
                     + matrix_block(profile, classified, verified=verified))
            matrix_appended = True
        # 双机比对段由**代码**补进产出（模型不写也在，与平台矩阵同一手法）
        final = str(final).rstrip() + "\n\n" + multi_block(multi)
        steps.append({"title": "REPORT 交付", "status": "done", "result": str(final)[:400]})
        return final, matrix_appended, 1

    # ── 辅助 ─────────────────────────────────────────────
    @staticmethod
    def _parse_steps(text: str) -> list:
        data = parse_json(text)
        raw = data.get("steps") if isinstance(data, dict) else None
        if not isinstance(raw, list):
            return []
        out = []
        for i, item in enumerate(raw):
            if not isinstance(item, dict):
                continue
            step = _text(item.get("step")).strip()
            if not step:
                continue
            out.append({"step": step,
                        "platforms": [str(x) for x in (item.get("platforms") or [])],
                        "branch": _text(item.get("branch")),
                        "verify": _text(item.get("verify")),
                        "idx": i + 1})
        return out

    @staticmethod
    def _evidence(profile, planned, gate, asks, acts, repairs, degraded, verified,
                  matrix_appended, targets, multi=None) -> dict:
        return {
            "platform": profile.get("platform"),
            "family": profile.get("family"),
            "has_bash": profile.get("has_bash"),
            "targets": list(targets),
            "steps": len(planned),
            "native": len(gate["native"]),
            "branch": len(gate["branched"]),
            "host_only": len(gate["host_only"]),
            "impossible": len(gate["blocked"]),
            "repair_rounds": repairs,
            "asks": asks,
            "loop_calls": acts,
            "verified_on_host": bool(verified),
            "matrix_appended": matrix_appended,
            "degraded_plan": degraded,
            "known_limits": len(profile.get("known_limits") or []),
            "multi_check": multi or {},
            "code_gates": ["build_profile", "classify_step", "port_gate",
                           "run_multi_checks"],
        }

    @staticmethod
    def _fallback(goal, summary, verify_text, profile, classified, verified) -> str:
        return ("【任务结论】\n在本机（%s）执行了 %d 步；本机核对：%s\n\n"
                "【本机可见证据】\n%s\n\n%s"
                % (profile.get("platform"), len(classified), str(verify_text or "")[:400],
                   summary[:1200], matrix_block(profile, classified, verified=verified)))